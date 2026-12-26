import os
from pathlib import Path
from unittest import TestCase, mock

import common
import publish
import python_channel as channel


class Channels(TestCase):
    def test_manifest(self):
        ver = "0.13.0"
        digest = "a"*64
        item = dict(registryType="mcpb", transport={"type":"stdio"}, fileSha256=digest,
                    identifier=common.asset_url(ver,common.stem(ver)+".mcpb"))
        result = common.channels(dict(name=common.NAME,version=ver,packages=[item]),ver)
        record = {"server":result, "_meta":{"io.modelcontextprotocol.registry/official":{"status":"active"}}}
        common.match_record(record,ver,digest)
        result["remotes"][0]["url"] += "/invalid"
        with self.assertRaises(ValueError):
            common.match_record(record,ver,digest)
        old = common.channels(dict(packages=[item],remotes=[]),"0.11.0")
        self.assertNotIn("remotes",old)
        self.assertEqual(len(old["packages"]),1)

    def test_dispatch(self):
        with mock.patch.dict(os.environ,GITHUB_EVENT_NAME="push",GITHUB_REF_NAME="v0.13.0"), \
                mock.patch.object(publish,"latest",return_value=dict(tag_name="v0.11.0",draft=False,prerelease=False)), \
                mock.patch.object(publish,"check_tag"), mock.patch.object(publish,"registry",return_value=None), \
                mock.patch.object(publish,"output") as emit:
            publish.plan(None,False)
            self.assertEqual([x.args for x in emit.call_args_list],[("version","0.13.0"),("python","true"),("create","true")])
            emit.reset_mock()
            for tag in ["v0.13.0.dev4","v0.13.0-rc.1","v0.10.0","v0.14.0.dev1","v0.14.0.dev2","v0.14.0.dev3","v0.14.0-rc.1","v0.14.0rc1", "v0.14.0-rc.2", "v0.14.0rc2"]:
                os.environ["GITHUB_REF_NAME"]=tag
                publish.plan(None,False)
            emit.assert_not_called()

    def test_development_versions_cannot_produce_stable_distributions(self):
        for ver in ("0.14.0.dev1", "0.14.0.dev2", "0.14.0-dev.2", "0.14.0.dev3", "0.14.0-dev.3", "0.14.0-rc.1", "0.14.0rc1", "0.14.0-rc.2", "0.14.0rc2"):
            with self.subTest(ver=ver):
                with self.assertRaisesRegex(ValueError, "stable"):
                    common.stable(dict(tag_name="v" + ver, draft=False, prerelease=False))
                with self.assertRaisesRegex(ValueError, "stable"):
                    channel.verify_files(Path("dist"), ver)

    def test_publish_retries(self):
        expected={"wheel":"a","sdist":"b"}
        with mock.patch.object(channel,"verify_files",return_value=expected), \
                mock.patch.object(channel,"get",return_value=b'{"resource":"https://schedule.henubci.cn/connect/mcp","authorization_servers":["https://schedule.henubci.cn/connect/oauth"]}'), \
                mock.patch.object(channel,"published",side_effect=[{"wheel":"wrong"},{"wheel":"a"},expected,expected,expected]), \
                mock.patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                channel.upload(Path("dist"),"0.13.0")
            run.assert_not_called()
            channel.upload(Path("dist"),"0.13.0")
            channel.upload(Path("dist"),"0.13.0")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1],"dist/sdist")
