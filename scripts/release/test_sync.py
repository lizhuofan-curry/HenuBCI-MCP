"""No credentials, network or live publication."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase, mock
import zipfile

import build
from common import client_document, GUIDES, PROMPT_ARGS, NAME, PLUGIN, URL, asset_url, lobe_manifest, match_record, sha, stable, stem, version
import lobe_sync
import publish


def release(ver="0.8.0", **kw):
    return dict(tag_name="v" + ver, draft=False, prerelease=False, assets=[]) | kw


def fixture():
    tools = [{"name": n} for n in ("get_daily_briefing", "diagnose_connection")]
    prompts = [{"name": name, "description": name,
                "arguments": [{"name": arg, "required": False} for arg in args]}
               for name, args in PROMPT_ARGS.items()]
    resources = [{"name": k + "_guide", "uri": "henubci://guide/" + k, "mimeType": "text/markdown"}
                 for k in GUIDES]
    manifest = lobe_manifest("0.8.0", tools, prompts, resources, "b" * 64)
    data = json.dumps(manifest).encode()
    item = {"name": "lhm.plugin.json", "digest": "sha256:" + sha(data), "state": "uploaded",
            "browser_download_url": asset_url("0.8.0", "lhm.plugin.json")}
    name = stem("0.8.0") + ".zip"
    source = dict(name=name, digest="sha256:" + "b" * 64, state="uploaded",
                  browser_download_url=asset_url("0.8.0", name))
    return release(assets=[item, source]), data


class Rules(TestCase):
    def test_client_archive_source_only_links(self):
        for filename in ("README.md", "docs/README.md", "docs/architecture/REMOTE-AUTH.md"):
            prefix = "../" * filename.count("/")
            for resource in ("mobile/README.md", "mobile/CLAUDE.md", "adapters/dsh/", "skills/henubci/"):
                src = f"[link]({prefix}{resource})".encode()
                view = "tree" if resource.endswith("/") else "blob"
                expected = f"[link]({URL}/{view}/main/{resource})".encode()
                self.assertEqual(client_document(filename, src), expected)
                self.assertEqual(client_document(filename, expected), expected)
        unchanged = b"[docs](docs/README.md) [other](https://example.org/mobile/) (mobile/)"
        self.assertEqual(client_document("README.md", unchanged), unchanged)
        self.assertEqual(client_document("server.py", b"[x](mobile/)"), b"[x](mobile/)")

    def test_refuse_non_stable(self):
        for item in [release(draft=True), release(prerelease=True), release("0.9.0-rc.1"),
                     release("1.0.1\n"), release(tag_name="main"), release("1.03.0")]:
            with self.assertRaises(ValueError):
                stable(item)
        self.assertGreater(version("0.10.1"), version("0.9.9"))

    def test_older_event_does_nothing(self):
        with mock.patch.object(publish, "latest", return_value=release()), \
             mock.patch.object(publish, "registry") as registry:
            publish.plan("v0.7.1", False)
            registry.assert_not_called()

    def test_registry_conflict(self):
        package = {"registryType": "mcpb", "identifier": asset_url("0.8.0", stem("0.8.0") + ".mcpb"),
                   "transport": {"type": "stdio"}, "fileSha256": "a" * 64}
        record = {"server": {"name": NAME, "version": "0.8.0", "packages": [package]},
                  "_meta": {"io.modelcontextprotocol.registry/official": {"status": "active"}}}
        match_record(record, "0.8.0", "a" * 64)
        with self.assertRaises(ValueError):
            match_record(record, "0.8.0", "b" * 64)

    def test_archive_deterministic_and_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.zip", Path(tmp) / "b.zip"
            files = {"HenuBCI-MCP-v0.8.0/x.command": b"test", "HenuBCI-MCP-v0.8.0/x.py": b"pass"}
            self.assertEqual(build.archive(a, files), build.archive(b, dict(reversed(files.items()))))
            publish.check_zip(a, b, "0.8.0")
            with zipfile.ZipFile(a, "a") as z:
                z.writestr("../unsafe", b"")
            with self.assertRaises(ValueError):
                publish.check_zip(a, b, "0.8.0")

    def test_no_clobber(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            f = d / "lhm.plugin.json"
            f.write_text("{}")
            with mock.patch.object(publish, "validated_files", return_value=[d/"source", f]), \
                 mock.patch.object(publish, "latest", return_value=release(assets=[{"name": f.name, "digest":"different"}])), \
                 mock.patch.object(publish, "check_tag"), mock.patch("subprocess.run") as cli:
                (d/"source").write_text("data")
                with self.assertRaises(ValueError):
                    publish.upload(d, "0.8.0")
                cli.assert_not_called()

    def test_manifest_tamper(self):
        rel, data = fixture()
        with mock.patch.object(lobe_sync, "get", return_value=data + b" "):
            with self.assertRaises(ValueError):
                lobe_sync.payload(rel)
        for key, val in [("identifier", "other"), ("cloudEndpoint", "https://example.org"),
                         ("deploymentOptions", []), ("author", "someone")]:
            changed = json.dumps(json.loads(data) | {key: val}).encode()
            rel["assets"][0]["digest"] = "sha256:" + sha(changed)
            with mock.patch.object(lobe_sync, "get", return_value=changed):
                with self.assertRaises(ValueError):
                    lobe_sync.payload(rel)

    def test_archive_and_capabilities_must_match(self):
        rel, data = fixture()
        for change in ("url", "digest", "prompt", "resource", "connection"):
            rel, data = fixture()
            value = json.loads(data)
            if change == "url":
                rel["assets"][1]["browser_download_url"] = "https://example.org/other.zip"
            elif change == "digest":
                rel["assets"][1]["digest"] = "sha256:" + "c" * 64
            elif change == "prompt":
                value["prompts"][0]["arguments"].append({"name": "secret"})
            elif change == "resource":
                value["resources"][0]["uri"] = "file:///tmp/private"
            else:
                value["deploymentOptions"][0]["connection"]["args"][-1] = "--tasks"
            changed = json.dumps(value).encode()
            rel["assets"][0]["digest"] = "sha256:" + sha(changed)
            with mock.patch.object(lobe_sync, "get", return_value=changed), self.assertRaises(ValueError):
                lobe_sync.payload(rel)

    def test_legacy_has_no_uvx_or_guides(self):
        tools = json.loads(fixture()[1])["tools"]
        legacy = lobe_manifest("0.7.1", tools)
        self.assertEqual(len(legacy["deploymentOptions"]), 2)
        self.assertFalse(legacy["prompts"] or legacy["resources"])
        with self.assertRaises(ValueError):
            lobe_manifest("0.8.0", tools)

    def test_unclaimed_or_disabled(self):
        for claimed, status in [(False, "published"), (True, "unpublished")]:
            entry = dict(identifier=PLUGIN, repositoryUrl=URL, isClaimed=claimed, status=status)
            with mock.patch.object(lobe_sync, "run_cli", return_value=json.dumps({"data":[entry]})):
                with self.assertRaises(ValueError):
                    lobe_sync.current()

    def test_next_release_and_retry(self):
        rel, data = fixture()
        manifest = json.loads(data)
        public = manifest | dict(isClaimed=True, isValidated=True, connectionType="local",
                                 versions=[dict(version="0.8.0",isLatest=True)], toolsCount=2, promptsCount=5, resourcesCount=4)
        def fake_get(url):
            if url == lobe_sync.GITHUB:
                return json.dumps(rel).encode()
            if url == lobe_sync.PUBLIC + "0.8.0":
                return json.dumps(public).encode()
            self.assertEqual(url, rel["assets"][0]["browser_download_url"])
            return data
        with mock.patch.object(lobe_sync, "get", side_effect=fake_get), \
             mock.patch.object(lobe_sync, "current", side_effect=["0.7.1","0.7.1","0.8.0","0.8.0","1.0.0"]), \
             mock.patch.object(lobe_sync, "run_cli") as cli:
            self.assertEqual(lobe_sync.sync(force_check=True)["action"], "updated")
            self.assertEqual(lobe_sync.sync(force_check=True)["action"], "already current")
            with self.assertRaises(ValueError):
                lobe_sync.sync(force_check=True)
            self.assertEqual(cli.call_count, 1)
            self.assertEqual(cli.call_args.args[:3], ("plugin", "update", "--dir"))

    def test_registry_first_publish_and_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "bundle"
            bundle.write_bytes(b"mcpb")
            rel = release(assets=[{"name":"bundle","digest":"sha256:"+sha(b"mcpb")}])
            with mock.patch.object(publish, "validated_files", return_value=[None,None,bundle,Path("server.json"),None]), \
                 mock.patch.object(publish, "latest",return_value=rel), \
                 mock.patch.object(publish, "check_tag"), mock.patch.object(publish,"match_record"), \
                 mock.patch.object(publish, "registry",side_effect=[None,None,{"ok":True},{"ok":True}]), \
                 mock.patch("subprocess.run") as cli:
                publish.verify(Path(tmp), "0.8.0", True)
                publish.verify(Path(tmp), "0.8.0", True)
                self.assertEqual(cli.call_count, 2)
                self.assertEqual(cli.call_args_list[0].args[0][1:],["login","github-oidc"])
                self.assertIn("--skip-existing",cli.call_args.args[0])
