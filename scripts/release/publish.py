"""Release gate, additive uploads and Registry checks. Never execute a release asset."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time
import zipfile

from common import (channels, NAME, REPO, SEMVER, URL, asset_url, lobe_manifest, match_record, registry,
                    require, sha, stable, stem, version)


def github(path):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}"]))


def latest():
    data = github("releases/latest")
    stable(data)
    return data


def target(release, ver):
    require(stable(release) == ver, "Not the current stable release")
    return {a["name"]: a["digest"] for a in release["assets"]}


def check_tag(tag):
    actual = subprocess.check_output(["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"],
                                     text=True).strip()
    require(github("commits/" + tag)["sha"] == actual, "Release tag moved")
    subprocess.run(["git", "merge-base", "--is-ancestor", actual, "origin/main"], check=True)


def output(key, value):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"{key}={value}", file=out)


def plan(event_tag, dry):
    push = not event_tag and os.getenv("GITHUB_EVENT_NAME") == "push"
    if push:
        tag = os.environ["GITHUB_REF_NAME"]
        # Ignore all non-stable spellings, including Python's normalized rc1.
        if not re.fullmatch("v" + SEMVER, tag, re.ASCII):
            return
    release = latest()
    ver = stable(release)
    if push:
        if version(tag[1:]) > version(ver) and version(tag[1:]) >= (0, 13, 0):
            check_tag(tag)
            require(not registry(tag[1:]), "Registry version already exists")
            output("version", tag[1:])
            output("python", "true")
            output("create", "true")
            return
        event_tag = tag
    if event_tag and event_tag != release["tag_name"]:
        print("Ignoring superseded release")
        return
    assets = target(release, ver)
    prefix = stem(ver)
    existing = registry(ver)
    if existing:
        digest = assets[prefix + ".mcpb"]
        require(digest.startswith("sha256:"), "Missing digest")
        match_record(existing, ver, digest[7:])
        if not dry:
            require(ver == "0.7.1" or "lhm.plugin.json" in assets, "Missing LobeHub asset")
            print(f"v{ver} already published. No changes.")
            return
    require(dry or not release.get("immutable"), "Release assets are locked")
    check_tag("v" + ver)
    output("version", ver)
    if version(ver) >= (0, 13, 0):
        output("python", "true")
    print(f"Selected v{ver}, dry run: {dry}")


def validated_files(directory, ver):
    prefix = stem(ver)
    files = [directory / (prefix + suffix) for suffix in
             [".zip", ".zip.sha256", ".mcpb", ".mcpb.sha256"]]
    server, plugin = directory / "server.json", directory / "lhm.plugin.json"
    for blob, checksum in [files[:2], files[2:]]:
        require(checksum.read_text().split() == [sha(blob.read_bytes()), blob.name],
                "Generated checksum mismatch")
    expected = json.loads(Path("server.json").read_text())
    require(expected["name"] == NAME and expected["repository"]["url"] == URL, "Namespace mismatch")
    expected.update(version=ver, websiteUrl=f"{URL}/releases/tag/v{ver}")
    expected["packages"] = [{"registryType": "mcpb", "identifier": asset_url(ver, files[2].name),
                             "fileSha256": sha(files[2].read_bytes()), "transport": {"type": "stdio"}}]
    require(json.loads(server.read_text()) == channels(expected, ver), "Unexpected server metadata")
    data = json.loads(plugin.read_text())
    require(data == lobe_manifest(ver, data["tools"], data["prompts"], data["resources"],
                                  sha(files[0].read_bytes())), "Unexpected LobeHub metadata")
    return [*files, server, plugin]


def check_zip(existing, built, ver):
    # A maintainer can supply the source ZIP with the Release. Timestamps and docs can differ.
    with zipfile.ZipFile(existing) as old, zipfile.ZipFile(built) as new:
        require(len(old.namelist()) == len(set(old.namelist())) <= 200 and
                sum(i.file_size for i in old.infolist()) <= 16 * 1024**2, "Invalid existing ZIP")
        for f in old.infolist():
            require(f.filename.startswith(stem(ver) + "/") and ".." not in f.filename.split("/")
                    and "\\" not in f.filename and (f.external_attr >> 28) != 10, "Unsafe ZIP")
        for f in new.namelist():
            if f.endswith((".py", ".command", ".toml", ".lock", ".swift")) and "/tests/" not in f:
                require(old.read(f) == new.read(f), f"Source ZIP differs from tag: {f}")


def upload(directory, ver):
    files = validated_files(directory, ver)
    if os.getenv("CREATE_RELEASE") == "true":
        check_tag("v" + ver)
        prior = stable(latest())
        if version(prior) < version(ver):
            subprocess.run(["gh","release","create","v"+ver,"-R",REPO,"--verify-tag","--generate-notes",
                            "--title","HenuBCI MCP v"+ver,"--latest"],check=True)
    current = target(latest(), ver)
    tag = "v" + ver
    check_tag(tag)
    # Preserve hand-built ZIP archives after verifying their runtime against the actual tag.
    if files[0].name in current and current[files[0].name] != "sha256:" + sha(files[0].read_bytes()):
        require(version(ver) < (0, 8, 0), "Release ZIP conflicts with pinned uvx source")
        supplied = directory / "existing.zip"
        subprocess.run(["gh", "release", "download", tag, "-R", REPO, "--pattern", files[0].name,
                        "--output", str(supplied)], check=True)
        check_zip(supplied, files[0], ver)
        supplied.replace(files[0])
        files[1].write_text(f"{sha(files[0].read_bytes())}  {files[0].name}\n")
    expected = {f.name: "sha256:" + sha(f.read_bytes()) for f in files}
    for name, digest in expected.items():
        require(current.get(name, digest) == digest, "Conflicting published file: " + name)
    # Commit the LobeHub handoff last. Never use --clobber.
    for path in files:
        if path.name not in current:
            subprocess.run(["gh", "release", "upload", tag, "-R", REPO, str(path)], check=True)
    require(expected.items() <= target(latest(), ver).items(), "Uploaded assets did not verify")
    print("Release assets verified")


def verify(directory, ver, publish):
    files = validated_files(directory, ver)
    if not publish:
        subprocess.run(["./mcp-publisher", "validate", str(files[-2])], check=True)
        return
    digest = sha(files[2].read_bytes())
    assets = target(latest(), ver)
    require(assets.get(files[2].name) == "sha256:" + digest, "GitHub MCPB digest mismatch")
    check_tag("v" + ver)
    existing = registry(ver)
    if existing:
        match_record(existing, ver, digest)
        print("Identical Registry package already active")
        return
    previous = registry("latest")
    if previous:
        require(version(previous["server"]["version"]) < version(ver), "Refusing Registry rollback")
    subprocess.run(["./mcp-publisher", "login", "github-oidc"], check=True)
    subprocess.run(["./mcp-publisher", "publish", "--skip-existing", str(files[-2])], check=True)
    for delay in [0, 3, 10, 20, 40]:
        time.sleep(delay)
        result = registry(ver)
        if result:
            match_record(result, ver, digest)
            print("Registry active and verified", ver)
            return
    raise RuntimeError("Registry readback not yet available")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["plan", "upload", "validate", "registry"])
    args = parser.parse_args()
    if args.step == "plan":
        plan(os.getenv("EVENT_TAG"), os.getenv("DRY_RUN") == "true")
    elif args.step == "upload":
        upload(Path("dist"), os.environ["VERSION"])
    else:
        verify(Path("dist"), os.environ["VERSION"], args.step == "registry")
