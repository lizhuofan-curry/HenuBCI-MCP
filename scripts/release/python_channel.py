"""Check the two immutable distributions before and after trusted publishing."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import urllib.error
from email.parser import BytesParser
from common import NAME, REMOTE, get, require, sha, version
from registry_preview import preview


def verify_files(folder, ver):
    version(ver)
    stem = "henubci_mcp-" + ver
    wheel, source = folder / (stem+"-py3-none-any.whl"), folder / (stem+".tar.gz")
    require(set(folder.iterdir()) - {folder / ".gitignore"} == {wheel,source}, "Unexpected distribution contents")
    require(preview(wheel)["version"] == ver, "Wheel/tag mismatch")
    with tarfile.open(source,"r:gz") as tar:
        data = tar.extractfile(stem+"/PKG-INFO").read()
        metadata = BytesParser().parsebytes(data)
        require(metadata["Name"] == "henubci-mcp" and metadata["Version"] == ver
                and ("mcp-name: "+NAME).encode() in data, "Source/tag mismatch")
    return {p.name:sha(p.read_bytes()) for p in [wheel,source]}


def published(ver):
    try:
        data = json.loads(get("https://pypi.org/pypi/henubci-mcp/"+ver+"/json"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}
        raise
    require(data["info"]["version"] == ver and all(not f["yanked"] for f in data["urls"]),
            "PyPI version mismatch or withdrawn")
    return {f["filename"]:f["digests"]["sha256"] for f in data["urls"]}


def upload(folder, ver):
    expected = verify_files(folder, ver)
    # Don't advertise a site that hasn't enabled this release's OAuth gateway.
    origin = REMOTE.removesuffix("/connect/mcp")
    meta = json.loads(get(origin+"/.well-known/oauth-protected-resource/connect/mcp"))
    require(meta.get("resource") == REMOTE and meta.get("authorization_servers") == [origin+"/connect/oauth"],
            "Remote OAuth discovery unavailable")
    found = published(ver)
    require(found.items() <= expected.items(), "PyPI digest mismatch")
    if found != expected:
        subprocess.run(["uv","publish","--trusted-publishing","always","--check-url","https://pypi.org/simple/",
                        *[str(folder/n) for n in expected if n not in found]],check=True)
    for delay in (0,3,10,20,40):
        time.sleep(delay)
        if published(ver) == expected:
            print("PyPI SHA-256 verified",ver)
            return
    raise RuntimeError("PyPI files did not verify")


if __name__ == "__main__":
    path = Path("dist/python")
    ver = os.environ["VERSION"]
    if sys.argv[1:] == ["publish"]:
        from publish import check_tag, latest, stable
        check_tag("v"+ver)
        require(version(stable(latest())) <= version(ver), "Refusing PyPI rollback")
        upload(path,ver)
    elif sys.argv[1:] == ["validate"]:
        print(verify_files(path,ver))
    else:
        raise SystemExit("Expected validate or publish")
