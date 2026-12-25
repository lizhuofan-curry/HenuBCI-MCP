"""Private storage for one authenticated operator. No caller-supplied paths."""
from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile
import time

MAX_BYTES = 10 * 1024 * 1024
CACHE_LIMIT = 50*1024*1024
TTL = 30 * 60
PREVIEW = {"pdf", "png", "jpg", "jpeg", "txt", "md", "markdown"}
ALLOWED = PREVIEW | {"csv", "doc", "docx", "xls", "xlsx", "ppt", "pptx"}

class Problem(Exception):
    pass


class AccessProblem(Problem):
    def __init__(self, state, message):
        self.state = state
        super().__init__(message)


class LocalFiles:
    def __init__(self, root, origin, member):
        self.root = Path(root).absolute()
        self.account = sha256(f"{origin}\n{member}".encode()).hexdigest()[:24]
        self.next_check = 0
        self._memory = {}
        self._paths = {}
        self._index = None

    def search_index(self):
        if self._index is None:
            from henubci_mcp.attachments.attachment_index import SessionIndex
            self._index = SessionIndex()
        return self._index

    def _folder(self, temporary, create):
        path = self.root
        for component in ("", "previews" if temporary else "downloads", self.account):
            path = path / component
            if create:
                path.mkdir(mode=0o700, exist_ok=True)
            if path.is_symlink():
                raise Problem("附件目录不能是符号链接。")
            if not path.exists():
                return None
            if not path.is_dir() or path.stat().st_mode & 0o077:
                raise Problem("附件目录需要仅限本人访问，请检查权限。")
        return path

    def _previews(self):
        folder = self._folder(True, False)
        if not folder:
            return []
        return [p for p in folder.glob("preview-*") if not p.is_symlink() and p.is_file()]

    def status(self):
        temp = self._previews()
        index = self._index.status() if self._index else dict(indexSections=0,indexTextBytes=0,indexEngine="idle")
        return {**index,"previewCount":len(temp), "previewBytes":sum(p.stat().st_size for p in temp),
                "previewLimit":CACHE_LIMIT,"ttlSeconds":TTL,"memoryEntries":len(self._memory),
                "memoryBytes":sum(len(entry[1]) for entry in self._memory.values()),
                "memoryLimit":CACHE_LIMIT}

    def cleanup(self, *, logout=False):
        now = time.time()
        if not logout and now < self.next_check:
            return
        self.next_check = now + 30
        if self._index:
            if logout:
                self._index.close()
                self._index = None
            else:
                self._index.prune()
        for key,(at,_) in list(self._memory.items()):
            if logout or at+TTL <= now:
                del self._memory[key]
        for path in self._previews():
            if logout or path.stat().st_mtime <= now-TTL:
                path.unlink(missing_ok=True)
        self._paths = {k:p for k,p in self._paths.items() if not logout and p.exists()}

    def cached(self, key):
        entry = self._memory.get(key)
        if not entry:
            return None
        if entry[0]+TTL <= time.time():
            del self._memory[key]
            return None
        return entry[1]

    def remember(self, key, data):
        self._memory[key] = (time.time(),bytes(data))
        while len(self._memory)>64 or sum(len(v[1]) for v in self._memory.values())>CACHE_LIMIT:
            del self._memory[next(iter(self._memory))]

    def _reuse(self, digest, ext, size, folder):
        path = self._paths.get((digest,ext))
        if path and path.parent == folder and not path.is_symlink() and path.is_file():
            info = path.stat()
            remaining = int(info.st_mtime+TTL-time.time())
            if (0 < remaining <= TTL and info.st_size == size and not info.st_mode & 0o077
                    and sha256(path.read_bytes()).hexdigest() == digest):
                return {"localPath":str(path),"uri":path.as_uri(),"temporary":True,
                        "ttlSeconds":remaining, "size":size,"sha256":digest,"reused":True}
        paths = sorted(self._previews(),key=lambda p:p.stat().st_mtime)
        used = sum(p.stat().st_size for p in paths)
        while paths and (used+size > CACHE_LIMIT or len(paths)>=64):
            oldest = paths.pop(0)
            used -= oldest.stat().st_size
            oldest.unlink(missing_ok=True)
        return None

    def write(self, name, data, temporary):
        stem, _, ext = name.rpartition(".")
        ext = ext.lower()
        if ext not in ALLOWED or not 0 < len(data) <= MAX_BYTES:
            raise Problem("附件类型或大小不支持。")
        signature = {"pdf": b"%PDF-", "png": b"\x89PNG\r\n\x1a\n",
                     "jpg": b"\xff\xd8\xff", "jpeg": b"\xff\xd8\xff"}.get(ext)
        if signature and not data.startswith(signature):
            raise Problem("文件内容与扩展名不符。")
        stem = re.sub(r"[^\w-]+", "_", stem)[:45] or "file"
        folder = self._folder(temporary, True)
        digest = sha256(data).hexdigest()
        if temporary:
            cached = self._reuse(digest, ext, len(data), folder)
            if cached:
                return cached
        prefix = ("preview-" if temporary else "") + stem + "-"
        fd, filename = tempfile.mkstemp(prefix=prefix, suffix="."+ext, dir=folder)
        path = Path(filename)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        if temporary:
            self._paths[digest,ext] = path
        return {"localPath":str(path), "uri":path.as_uri(), "temporary":temporary, "reused":False,
                "ttlSeconds":TTL if temporary else None, "size":len(data),
                "sha256":digest}
