"""Private storage for one authenticated operator. No caller-supplied paths."""
from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile
import time

MAX_BYTES = 10 * 1024 * 1024
TTL = 30 * 60
PREVIEW = {"pdf", "png", "jpg", "jpeg", "txt", "md", "markdown"}
ALLOWED = PREVIEW | {"csv", "doc", "docx", "xls", "xlsx", "ppt", "pptx"}

class Problem(Exception):
    pass


class LocalFiles:
    def __init__(self, root, origin, member):
        self.root = Path(root).absolute()
        self.account = sha256(f"{origin}\n{member}".encode()).hexdigest()[:24]
        self.next_check = 0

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

    def cleanup(self, *, logout=False):
        now = time.time()
        if not logout and now < self.next_check:
            return
        self.next_check = now + 30
        folder = self._folder(True, False)
        if folder:
            for path in folder.glob("preview-*"):
                if not path.is_symlink() and path.is_file() and (logout or path.stat().st_mtime <= now - TTL):
                    path.unlink(missing_ok=True)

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
        prefix = ("preview-" if temporary else "") + stem + "-"
        fd, filename = tempfile.mkstemp(prefix=prefix, suffix="."+ext, dir=folder)
        path = Path(filename)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return {"localPath":str(path), "uri":path.as_uri(), "temporary":temporary,
                "ttlSeconds":TTL if temporary else None, "size":len(data),
                "sha256":sha256(data).hexdigest()}
