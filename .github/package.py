"""Build offline archives from the Git index. No network or release operations."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import tomllib
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from henubci_mcp.runtime.updates import allowed, version, verify_sources
from scripts.release.common import client_document


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def split_index():
    runtime, skill, dsh = {}, {}, {}
    skill_files = {"SKILL.md", "agents/openai.yaml", "references/evidence.md", "references/delivery.md"}
    # Explicit sources only. Generated, site-specific plugin ZIPs stay outside
    # the release bundle and the legacy client updater.
    adapter_files = {
        "index.mjs", "package.json", "package-lock.json", "test.mjs",
        "export-remote.mjs", "sync-remote.mjs", "test-remote.mjs",
        "market.mjs", "test-market.mjs",
        "remote/skill.mjs", "remote/henubci-remote/SKILL.md",
    }
    if git("diff", "--name-only"):
        raise SystemExit("有未暂存修改，请先核对暂存区。")
    for record in git("ls-files", "--stage", "-z").split(b"\0"):
        if not record:
            continue
        meta, raw = record.split(b"\t", 1)
        mode, blob, stage = meta.decode().split()
        path = raw.decode()
        if stage != "0" or mode not in {"100644", "100755"}:
            raise SystemExit(f"异常文件 {path}")
        if path in ("LICENSE", "NOTICE"):
            # Legacy installers reject extensionless files. Ship identical text in docs.
            target_name = "docs/" + path + ".md"
            if target_name in runtime:
                raise SystemExit("重复许可文件")
            runtime[target_name] = git("cat-file", "blob", blob)
            continue
        if path.startswith((".github/", "scripts/release/", "packaging/mcpb/", "mobile/")) or path == "server.json":
            continue
        if path.startswith("skills/henubci/") and path.removeprefix("skills/henubci/") in skill_files:
            target = skill
            path = path.removeprefix("skills/henubci/")
        elif path.startswith("adapters/dsh/") and path.removeprefix("adapters/dsh/") in adapter_files:
            path = path.removeprefix("adapters/dsh/")
            target = dsh
        elif allowed(path, legacy=True):
            target = runtime
        else:
            raise SystemExit(f"请先检查旧更新器兼容性和分发范围 {path}")
        if path in target:
            raise SystemExit("重复分发路径")
        target[path] = git("cat-file", "blob", blob)
    required = {"server.py", "connect.py", "uv.lock", "pyproject.toml", "service.py",
                "henubci.py", "launchers/henubci.command", "launchers/安装.command"}
    if not required <= runtime.keys() or skill.keys() != skill_files or dsh.keys() != adapter_files:
        raise SystemExit("缺少客户端或 Skill 文件")
    for name in ("LICENSE", "NOTICE"):
        data = runtime["docs/" + name + ".md"]
        skill[name] = dsh[name] = data
        runtime["README.md"] = runtime["README.md"].replace(
            ("(" + name + ")").encode(), ("(docs/" + name + ".md)").encode())
    for path, data in runtime.items():
        runtime[path] = client_document(path, data)
    return runtime, skill, dsh


def build(prefix, files):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for path, body in sorted(files.items()):
            entry = ZipInfo(f"{prefix}/{path}")
            entry.create_system = 3
            entry.external_attr = (0o100700 if path.endswith(".command") else 0o100600) << 16
            archive.writestr(entry, body, compress_type=ZIP_DEFLATED, compresslevel=9)
    if len(files) > 200 or sum(map(len, files.values())) > 16 * 1024**2 or data.tell() > 5 * 1024**2:
        raise SystemExit("超过升级包限制")
    return data.getvalue()


def main(out):
    runtime, skill, dsh = split_index()
    project = tomllib.loads(runtime["pyproject.toml"].decode())["project"]
    v = project["version"]
    version(v)
    tag = "v" + v
    verify_sources(runtime, tag)
    if os.getenv("GITHUB_REF_TYPE") == "tag" and os.getenv("GITHUB_REF_NAME") != tag:
        raise SystemExit("标签与项目版本不一致")
    stem = "HenuBCI-MCP-" + tag
    archives = {
        stem: build(stem, runtime),
        "HenuBCI-Skill-" + tag: build("henubci", skill),
        "HenuBCI-DSH-" + tag: build("henubci-dsh", dsh),
    }
    out.mkdir(exist_ok=True, parents=True)
    for name, data in archives.items():
        path = out / (name + ".zip")
        path.write_bytes(data)
        check = f"{sha256(data).hexdigest()}  {path.name}\n"
        path.with_suffix(".zip.sha256").write_text(check, encoding="utf-8")
        print(check, end="")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
