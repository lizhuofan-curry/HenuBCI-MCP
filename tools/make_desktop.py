"""Generate relocatable macOS launchers next to this source tree. No installation."""

from pathlib import Path
import plistlib
import sys
import tomllib


def create(root, demo):
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"].split("-", 1)[0].split(".", 3)
    major, minor, patch = map(int, version[:3])
    name = "HenuBCI 离线演示" if demo else "HenuBCI 控制中心"
    key = "demo" if demo else "desktop"
    app = root / (name + ".app")
    if app.exists() and not (app / "Contents/.henubci-generated").is_file():
        raise RuntimeError("请先移开原有同名应用。")
    mac = app / "Contents/MacOS"
    mac.mkdir(mode=0o700, parents=True, exist_ok=True)
    (mac.parent / ".henubci-generated").touch()
    (mac.parent / "Info.plist").write_bytes(
        plistlib.dumps(
            dict(
                CFBundleName=name,
                CFBundlePackageType="APPL",
                CFBundleExecutable="HenuBCI",
                CFBundleIdentifier="org.henubci.mcp." + key,
                CFBundleVersion=f"{max(1, major * 1000 + minor * 10)}.{patch}.1",
                CFBundleShortVersionString=f"{major}.{minor}.{patch}",
                LSUIElement=True,
                NSHighResolutionCapable=True,
                LSMultipleInstancesProhibited=True,
            )
        )
    )
    launcher = mac / "HenuBCI"
    launcher.write_text(
        """#!/bin/zsh
umask 077
cd "${0:A:h:h:h:h}" || exit 1
if ! .venv/bin/python -B -c 'import PySide6.QtWidgets, mcp' >/dev/null 2>&1; then
    /usr/bin/osascript -e 'display alert "请先双击 launchers/图形控制中心.command 安装本机依赖"'
    exit 1
fi
exec .venv/bin/python -B tools/desktop.py"""
        + (" --demo" if demo else "")
        + "\n"
    )
    launcher.chmod(0o700)
    print(app.name)


if __name__ == "__main__":
    if sys.platform != "darwin":
        sys.exit("仅用于 macOS。")
    for mode in (True, False):
        create(Path(__file__).resolve().parents[1], mode)
