"""Install the approved per-user launchd job. No elevated user privileges needed."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

LABEL = "cn.henubci.mcp.lobehub"
HOME = Path.home()
DEST = HOME / "Library/Application Support" / LABEL
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
HERE = Path(__file__).resolve().parent


def install():
    os.umask(0o077)
    assert sys.version_info >= (3, 11) and sys.platform == "darwin" and os.getuid() != 0
    node = Path(shutil.which("node")).resolve()
    DEST.mkdir(parents=True, exist_ok=True, mode=0o700)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    for file in ("lobe_sync.py", "common.py", "package-lock.json", "package.json"):
        shutil.copyfile(HERE / file, DEST / file)
    subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=DEST, check=True)
    spec = {
        "Label": LABEL, "WorkingDirectory": str(DEST),
        "ProgramArguments": [str(Path(sys.executable).absolute()), "-B", str(DEST / "lobe_sync.py")],
        "EnvironmentVariables": {"HOME": str(HOME), "PATH": f"{node.parent}:/usr/bin:/bin"},
        "StartInterval": 900, "RunAtLoad": True, "ProcessType": "Background",
    }
    domain = f"gui/{os.getuid()}"
    if PLIST.exists():
        if plistlib.loads(PLIST.read_bytes()).get("Label") != LABEL:
            raise RuntimeError("Unrelated plist already exists")
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False)
    PLIST.write_bytes(plistlib.dumps(spec))
    subprocess.run(["plutil", "-lint", str(PLIST)], check=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print("Status:", DEST / "status.json")


if __name__ == "__main__":
    install()
