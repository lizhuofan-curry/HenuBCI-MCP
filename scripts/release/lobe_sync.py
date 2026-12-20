"""macOS publisher. Only read public JSON, never execute a downloaded release."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from common import PLUGIN, REPO, URL, asset_url, get, lobe_manifest, require, save_json, sha, stable, stem, version

ROOT = Path(__file__).resolve().parent
LHM = ROOT / "node_modules/.bin/lhm"
GITHUB = f"https://api.github.com/repos/{REPO}/releases/latest"
PUBLIC = f"https://market.lobehub.com/api/v1/plugins/{PLUGIN}?locale=zh-CN&version="
STATE = ROOT / "status.json"


def run_cli(*args):
    result = subprocess.run([str(LHM), *args], cwd=ROOT, capture_output=True, text=True,
                            timeout=120, stdin=subprocess.DEVNULL)
    if result.returncode:
        error = (result.stderr + result.stdout).lower()
        if any(s in error for s in ("not logged", "expired", "login", "unauthorized")):
            raise RuntimeError("Run lhm login to renew your LobeHub session")
        raise RuntimeError("LobeHub CLI failed: " + args[1])
    return result.stdout


def current():
    data = json.loads(run_cli("plugin", "list", "--output", "json"))
    matches = [p for p in data["data"] if p["identifier"] == PLUGIN]
    require(len(matches) == 1, "Listing not in current publisher account")
    item = matches[0]
    require(item["isClaimed"] and item["status"] == "published" and item["repositoryUrl"] == URL,
            "Ownership or status changed")
    return item["latestVersion"]


def payload(release):
    ver = stable(release)
    asset, = [a for a in release["assets"] if a["name"] == "lhm.plugin.json"]
    url = asset_url(ver, "lhm.plugin.json")
    require(asset["browser_download_url"] == url and asset["state"] == "uploaded", "Wrong manifest URL")
    data = get(url)
    require(asset["digest"] == "sha256:" + sha(data), "Manifest checksum mismatch")
    value = json.loads(data)
    # Bind the publisher account, package URL, mode and arguments to locally trusted rules.
    # Only the declarative tool schemas may vary with the release.
    digest = None
    if version(ver) >= (0, 8, 0):
        name = stem(ver) + ".zip"
        source, = [a for a in release["assets"] if a["name"] == name]
        require(source["state"] == "uploaded" and source["browser_download_url"] == asset_url(ver, name)
                and source["digest"].startswith("sha256:"), "Unexpected automatic installation source")
        digest = source["digest"][7:]
    expected = lobe_manifest(ver, value["tools"], value["prompts"], value["resources"], digest)
    require(expected == value, "Unexpected LobeHub settings")
    return expected


def verify(ver, manifest):
    public = json.loads(get(PUBLIC + ver))
    require(public["identifier"] == PLUGIN and public["version"] == ver and public["isClaimed"]
            and public["connectionType"] == "local" and not public.get("haveCloudEndpoint")
            and any(v["version"] == ver and v["isLatest"] for v in public["versions"]),
            "LobeHub public version pending")
    if manifest:
        require(public["tools"] == manifest["tools"], "Public tool mismatch")
        require([d["connection"] for d in public["deploymentOptions"]] ==
                [d["connection"] for d in manifest["deploymentOptions"]], "Installation mismatch")
        if version(ver) >= (0, 8, 0):
            for field, key in (("prompts", "name"), ("resources", "uri")):
                require(public[field + "Count"] == len(manifest[field])
                        and {x[key] for x in public[field]} == {x[key] for x in manifest[field]},
                        "Public " + field + " mismatch")
            require(any(x["installationMethod"] == "python" and x["connection"]["command"] == "uvx"
                        for x in public["deploymentOptions"]), "Missing uvx installation")
            require(public["isValidated"], "LobeHub validation pending")
    return {"version": ver, "tools": public["toolsCount"], "validated": public["isValidated"],
            "prompts": public.get("promptsCount", 0), "resources": public.get("resourcesCount", 0)}


def sync(dry=False, force_check=False):
    release = json.loads(get(GITHUB))
    ver = stable(release)
    if STATE.exists() and not force_check:
        old = json.loads(STATE.read_text())
        if old.get("version") == ver and old.get("status") == "verified":
            return {**old, "action": "already verified"}
    remote = current()
    require(version(remote) <= version(ver), "Refusing LobeHub rollback")
    if ver == "0.7.1" and remote == ver:
        manifest = None  # Registered before the first generated handoff.
    else:
        require(any(a["name"] == "lhm.plugin.json" for a in release["assets"]),
                "Awaiting GitHub workflow artifact lhm.plugin.json")
        manifest = payload(release)
    if remote != ver:
        if dry:
            return {"action": "would update", "version": ver}
        require(stable(json.loads(get(GITHUB))) == ver and current() == remote, "Release changed")
        with tempfile.TemporaryDirectory() as tmp:
            save_json(Path(tmp) / "lhm.plugin.json", manifest)
            run_cli("plugin", "update", "--dir", tmp)
        require(current() == ver, "Publisher readback pending")
    return {**verify(ver, manifest), "status": "verified",
            "action": "updated" if remote != ver else "already current"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true", help="Bypass local cache")
    args = parser.parse_args()
    os.umask(0o077)
    with (ROOT / "sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = sync(args.dry_run, args.check or args.dry_run)
        except Exception as exc:
            # Do not persist OAuth output, account details, request URLs or response bodies.
            reason = str(exc) if type(exc) in (ValueError, RuntimeError) else type(exc).__name__
            result = {"status": "retry", "reason": reason[:150]}
        result["checkedAt"] = datetime.now(timezone.utc).isoformat()
        if not args.dry_run:
            save_json(STATE.with_suffix(".tmp"), result)
            STATE.with_suffix(".tmp").replace(STATE)
        print(json.dumps(result))
        return int(result.get("status") == "retry")


if __name__ == "__main__":
    sys.exit(main())
