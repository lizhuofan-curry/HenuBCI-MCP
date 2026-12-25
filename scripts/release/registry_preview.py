"""Render a local candidate from wheel metadata. Never changes the stable Registry manifest."""
from email.parser import BytesParser
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from common import NAME, URL, REMOTE, python_package, require


def preview(wheel):
    with ZipFile(wheel) as archive:
        [meta] = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        data = archive.read(meta)
    package = BytesParser().parsebytes(data)
    require(package["Name"] == "henubci-mcp" and ("mcp-name: " + NAME).encode() in data,
            "Wrong package or missing ownership marker")
    record = json.loads((Path(__file__).resolve().parents[2] / "server.json").read_text())
    require(record["name"] == NAME and record["repository"]["url"] == URL, "Wrong registry namespace")
    require(record.get("remotes") == [{"type":"streamable-http","url":REMOTE}], "Remote address mismatch")
    record.update(version=package["Version"], websiteUrl=URL, packages=[python_package(package["Version"])])
    return record


if __name__ == "__main__":
    print(json.dumps(preview(sys.argv[1]), ensure_ascii=False, indent=2))
