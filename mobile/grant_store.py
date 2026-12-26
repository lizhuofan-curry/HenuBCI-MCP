"""Optional single-worker storage for explicitly remembered, read-only OAuth grants.

The website still checks its own session on every request and refresh. The store
is private to one gateway and resource. Never restore it from a backup.
"""

import json
import os
import re
import sqlite3
import stat
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .claude_auth import Grant

REMEMBER_TTL = 30 * 86400
_READ_ONLY = {"personal:read", "personal:read workspace:read"}
_ERRORS = (OSError, sqlite3.Error, InvalidTag, KeyError, TypeError, ValueError, OverflowError)


def _private_database(path):
    if os.name != "posix" or not path.is_absolute():
        raise ValueError
    path.parent.mkdir(mode=0o700, exist_ok=True)
    directory = path.parent.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
            or directory.st_mode & 0o077):
        raise ValueError
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        file = path.lstat()
        if (not stat.S_ISREG(file.st_mode) or file.st_uid != os.geteuid()
                or file.st_nlink != 1 or file.st_mode & 0o077):
            raise ValueError
        return False
    os.close(fd)
    return True


def _eligible(provider, grant):
    return (grant.remember and grant.scope in _READ_ONLY and grant.scope in provider.choices.values()
            and not grant.client.startswith("pat:") and grant.until > time.time()
            and len(grant.access) == len(grant.refresh) == 32)


def _record(provider, grant):
    # Explicit allowlist. Never serialize Grant itself, task tickets or OAuth flows.
    return dict(member=grant.member, client=grant.client, device=grant.device, cookie=grant.cookie,
                until=grant.until, scope=grant.scope, expires=grant.expires,
                access=grant.access.hex(), refresh=grant.refresh.hex(),
                dynamic=grant.client in provider.temporary, redirect=provider.clients[grant.client])


class GrantStore:
    @classmethod
    def open(cls, provider):
        path = os.getenv("MCP_OAUTH_STORE")
        key = os.getenv("MCP_OAUTH_STORE_KEY")
        if not path and not key:
            return None
        if (not path or not re.fullmatch(r"[a-fA-F0-9]{64}", key or "")
                or key.lower() in {os.getenv(name, "").lower() for name in
                                   ("MCP_REMOTE_CHAT_SECRET", "BETTER_AUTH_SECRET")}):
            raise ValueError("请为只读授权配置专用存储路径与独立的 32 字节随机密钥")
        store = cls()
        try:
            store.cipher = AESGCM(bytes.fromhex(key))
            store.context = b"HenuBCI/read-only/v1/" + provider.resource.encode()
            store.rows = {}
            fresh = _private_database(Path(path))
            # Construction and the ASGI event loop may use different threads.
            # All writes run synchronously on the one gateway loop.
            db = store.db = sqlite3.connect(path, timeout=0, check_same_thread=False)
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                db.execute("BEGIN EXCLUSIVE")
                if fresh:
                    db.execute("CREATE TABLE header (check_key BLOB NOT NULL, dirty INTEGER NOT NULL)")
                    db.execute("CREATE TABLE grants (id INTEGER PRIMARY KEY, sealed BLOB NOT NULL)")
                    db.execute("INSERT INTO header VALUES (?, 0)", (store._seal(b"ready"),))
                header = db.execute("SELECT * FROM header").fetchone()
                if not header or header[1] or store._unseal(header[0]) != b"ready":
                    raise ValueError
                store._load(provider)
            return store
        except _ERRORS:
            store.close()
            raise ValueError("只读授权存储不可用，请检查权限、密钥、文件完整性或其他工作进程") from None

    def close(self):
        if getattr(self, "db", None) is not None:
            self.db.close()
            self.db = None

    def _seal(self, plain):
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, plain, self.context)

    def _unseal(self, blob):
        return self.cipher.decrypt(blob[:12], blob[12:], self.context)

    def _load(self, provider):
        clients, grants, temporary = {}, {}, {}
        for index, (row, blob) in enumerate(self.db.execute("SELECT id, sealed FROM grants LIMIT 257")):
            if index >= 256 or len(blob) > 600_000:
                raise ValueError
            data = json.loads(self._unseal(blob))
            target, dynamic = data.pop("redirect"), data.pop("dynamic")
            spent = bytes.fromhex(data.pop("spent"))
            if len(spent) % 32 or len(spent) > 8192 * 32:
                raise ValueError
            for token in ("access", "refresh"):
                data[token] = bytes.fromhex(data[token])
            grant = Grant(**data, remember=True, spent={spent[i:i+32] for i in range(0, len(spent), 32)})
            cid = grant.client
            # Native registrations survive only while a remembered grant needs them.
            # A removed/changed static callback or a changed public allowlist revokes access.
            valid = (cid not in provider.clients and re.fullmatch(r"native-[A-Za-z0-9_-]{43}", cid)
                     and provider.valid_redirect(target)) if dynamic else provider.clients.get(cid) == target
            if not valid or not _eligible(provider, grant):
                self.db.execute("DELETE FROM grants WHERE id=?", (row,))
                continue
            key = provider.grant_key(grant.member, cid)
            if (key in grants or grant.until > time.time() + REMEMBER_TTL
                    or grant.expires > grant.until or grant.refresh in grant.spent):
                raise ValueError
            if dynamic:
                if clients.setdefault(cid, target) != target:
                    raise ValueError
                temporary[cid] = max(temporary.get(cid, 0), grant.until + 120)
            grants[key] = grant
            self.rows[key] = row, None

        # Apply only after authenticating and validating every row.
        provider.clients.update(clients)
        provider.temporary.update(temporary)
        provider.grants.update(grants)
        for key, grant in grants.items():
            self.rows[key] = self.rows[key][0], _record(provider, grant)

    def save(self, provider):
        """Durably record rotations and removals before returning HTTP success."""
        try:
            if self.db is None:
                raise ValueError
            current = {k: _record(provider, g) for k, g in provider.grants.items()
                       if _eligible(provider, g)}
            # Each spent-set change rotates the refresh digest, so unchanged
            # grants need no serialization, encryption, or database writes.
            changed = {k for k in current if k not in self.rows or self.rows[k][1] != current[k]}
            removed = self.rows.keys() - current.keys()
            if not changed and not removed:
                return
            # If interrupted after intent is durable, never revive the former tokens.
            with self.db:
                self.db.execute("UPDATE header SET dirty=1")
            with self.db:
                for key in removed | (changed & self.rows.keys()):
                    self.db.execute("DELETE FROM grants WHERE id=?", (self.rows.pop(key)[0],))
                for key in changed:
                    spent = b"".join(provider.grants[key].spent).hex()
                    blob = self._seal(json.dumps(dict(current[key], spent=spent)).encode())
                    row = self.db.execute("INSERT INTO grants(sealed) VALUES (?)", (blob,)).lastrowid
                    self.rows[key] = row, current[key]
                self.db.execute("UPDATE header SET dirty=0")
        except _ERRORS:
            self.close()
            provider.grants.clear()
            provider.codes.clear()
            raise ValueError("无法安全保存授权，网关已停止接受授权") from None
