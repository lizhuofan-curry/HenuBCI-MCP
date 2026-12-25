"""Extract bounded, attributed text locally. Never follow links or execute office content."""
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring

MAX_CHARS = 2_000_000
WINDOW = 12_000
MAX_PARTS = 2048


def ocr_engine():
    native = Path(__file__).resolve().parents[2] / ".cache/vision-ocr"
    if sys.platform == "darwin" and native.is_file() and os.access(native, os.X_OK):
        return "vision", [str(native)]
    binary = shutil.which("tesseract")
    if binary:
        return "tesseract", [binary, "stdin", "stdout", "-l", "chi_sim+eng"]
    return None, []


def recognize(image):
    engine, command = ocr_engine()
    if not engine:
        return "", "ocr_unavailable"
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    try:
        proc = subprocess.run(command, input=buf.getvalue(), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=20, check=True)
        text = proc.stdout.decode("utf8").strip()
        return text, engine if text else "ocr_empty"
    except subprocess.TimeoutExpired:
        return "", "ocr_timeout"
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return "", "ocr_failed"


def xml_parts(content, ext):
    """Read XML parts only, in the document's declared order. No filesystem extraction."""
    with ZipFile(io.BytesIO(content)) as z:
        if (len(z.infolist()) > MAX_PARTS or len(set(z.namelist())) != len(z.infolist())
                or sum(i.file_size for i in z.infolist()) > 32*1024*1024):
            raise ValueError
        def xml(name):
            if z.getinfo(name).file_size > 8*1024*1024:
                raise ValueError
            return fromstring(z.read(name), forbid_dtd=True)

        def strings(node):
            return "".join(t.text or "" for t in node.iter() if t.tag.endswith("}t"))

        def paras(node):
            return "\n".join(strings(p) for p in node.iter() if p.tag.endswith("}p"))

        def ordered(folder, main, node):
            refs = xml(folder + "/_rels/" + main + ".rels")
            mapping = {r.get("Id"):r.get("Target") for r in refs if r.get("TargetMode") != "External"}
            for el in xml(folder+"/"+main).iter():
                if el.tag.endswith("}"+node):
                    key = next(v for k,v in el.attrib.items() if k.endswith("}id"))
                    target = mapping[key]
                    name = target[1:] if target.startswith("/") else folder+"/"+target
                    if not name.startswith(folder+"/") or ".." in name.split("/"):
                        raise ValueError
                    yield el.get("name"), xml(name)

        if ext == "docx":
            body = xml("word/document.xml").find("{*}body")
            lines = []
            for part in body:
                if part.tag.endswith("}tbl"):
                    for row in part.findall("{*}tr"):
                        lines.append("\t".join(paras(cell) for cell in row.findall("{*}tc")))
                else:
                    lines.append(paras(part))
            yield "正文", "\n".join(lines)
        elif ext == "pptx":
            for i, (_, slide) in enumerate(ordered("ppt","presentation.xml","sldId"),1):
                yield f"幻灯片 {i}", paras(slide)
        else:
            table = []
            if "xl/sharedStrings.xml" in z.namelist():
                table = [strings(s) for s in xml("xl/sharedStrings.xml").findall("{*}si")]
            for label, sheet in ordered("xl","workbook.xml","sheet"):
                lines = []
                length = 0
                for row in sheet.iterfind(".//{*}sheetData/{*}row"):
                    cells = []
                    for cell in row.findall("{*}c"):
                        v = cell.findtext("{*}v","")
                        if cell.get("t") == "s":
                            v = table[int(v)]
                        elif cell.get("t") == "inlineStr":
                            v = strings(cell)
                        elif cell.find("{*}f") is not None and not v:
                            v = "[公式无缓存值]"
                        length += len(v) + 20
                        if length > MAX_CHARS:
                            raise ValueError
                        cells.append(cell.get("r","")+"="+v)
                    lines.append("\t".join(cells))
                yield label, "\n".join(lines)


def sections(raw, ext, start, limit, ocr):
    if ext == "pdf":
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(raw)
        try:
            total = len(doc)
            for index in range(start-1, min(start-1+limit,total)):
                p = doc[index]
                try:
                    textpage = p.get_textpage()
                    try:
                        if textpage.count_chars() > MAX_CHARS:
                            raise ValueError
                        text = textpage.get_text_bounded().replace("\r\n","\n")
                    finally:
                        textpage.close()
                    method = "text" if text.strip() else "no_text"
                    if ocr == "force" or (ocr == "auto" and not text.strip()):
                        side = max(p.get_size())
                        if not math.isfinite(side) or side <= 0:
                            raise ValueError
                        bitmap = p.render(scale=min(4, 2000/side))
                        try:
                            result, method = recognize(bitmap.to_pil())
                        finally:
                            bitmap.close()
                        if result:
                            text = result
                    yield index+1,total,f"第 {index+1} 页",text,method
                finally:
                    p.close()
        finally:
            doc.close()
        return
    if ext in ("jpg","jpeg","png"):
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as img:
            if img.width * img.height > 20000000:
                raise ValueError
            img.thumbnail((2000,2000))
            text, method = recognize(img) if ocr!="off" else ("","no_text")
        if start == 1:
            yield 1,1,"图片",text,method
        return
    if ext in ("txt","csv","md","markdown"):
        parts = [("正文",raw.decode("utf-8-sig"))]
    else:
        parts = []
        length = 0
        for label,text in xml_parts(raw,ext):
            length += len(text)
            if length > MAX_CHARS:
                raise ValueError
            parts.append((label,text))
    for i in range(start-1,min(len(parts),start-1+limit)):
        label,text = parts[i]
        yield i+1,len(parts),label,text,"text" if text.strip() else "no_text"


def extract(raw, ext, start, offset, limit, ocr, keyword):
    initial = start==1 and offset==0
    result = {"sections":[], "next":None, "issues":[], "complete":False}
    if keyword:
        result["matches"] = []
        pattern = re.compile(re.escape(keyword), re.I)
    left = WINDOW
    for num,total,label,text,method in sections(raw,ext,start,limit,ocr):
        if offset > len(text):
            raise ValueError
        result["totalSections"] = total
        location = dict(section=num,label=label,method=method)
        if ext == "pdf":
            location["page"] = num
        if method.startswith("ocr_") or method=="no_text":
            result["issues"].append(location)
        if keyword:
            result["sections"].append(location)
            for hit in pattern.finditer(text,offset):
                if len(result["matches"]) == 30:
                    result["next"] = dict(start=num,offset=hit.start())
                    return result
                snippet = text[max(0,hit.start()-75):hit.end()+75]
                result["matches"].append(dict(location,offset=hit.start(),snippet=snippet))
        else:
            part = text[offset:offset+left]
            result["sections"].append(dict(location,offset=offset,text=part))
            left -= len(part)
            if offset + len(part) < len(text):
                result["next"] = dict(start=num,offset=offset+len(part))
                break
        result["next"] = dict(start=num+1,offset=0) if num < total else None
        if left == 0 or method in ("vision","tesseract","ocr_failed","ocr_empty","ocr_timeout"):
            break
        offset = 0
    if not result["sections"]:
        raise ValueError
    result["complete"] = result["next"] is None and not result["issues"] and initial
    return result


def read_document(raw, ext, start, offset, limit, ocr, keyword=None):
    from henubci_mcp.attachments.local_files import Problem
    if ext in {"xls","doc","ppt"}:
        raise Problem("旧版 Office 文件请先转换为 DOCX、XLSX 或 PPTX。")
    if keyword is not None and not keyword.strip():
        raise Problem("请输入需要查找的文字。")
    if ext not in {"txt","csv","markdown","md","pdf","png","jpg","jpeg","docx","xlsx","pptx"}:
        raise Problem("文档格式暂不支持。")
    # Limit CPU time and isolate native parsers from the session and its open sockets.
    opts = [ext,start,offset,limit,ocr,keyword]
    try:
        proc = subprocess.run([sys.executable,"-I",str(Path(__file__).resolve())],
                              input=json.dumps(opts).encode()+b"\n"+raw,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=25,check=True)
        return json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        raise Problem("解析超时，请缩小页数或关闭 OCR 后再试。")
    except (ValueError, subprocess.SubprocessError, OSError):
        raise Problem("文档无法解析，请核对格式、加密状态、页码和偏移量。")


if __name__ == "__main__":
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU,(12,13))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS,(1024**3,1024**3))
    args = json.loads(sys.stdin.buffer.readline(4096))
    out = extract(sys.stdin.buffer.read(),*args)
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
