import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from examples.app_demo import Demo, make_app, URI, MIME


class AppTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_buttons_and_unsupported_client(self):
        server = make_app()
        tools = {t.name:t for t in await server.list_tools()}
        self.assertEqual(tools["demo_app_response"].meta["ui"]["visibility"],["app"])
        self.assertEqual(tools["demo_app_card"].meta["ui"]["resourceUri"],URI)
        self.assertEqual((await server.list_resources())[0].mimeType, MIME)
        caps = NS()
        ctx = NS(session=NS(client_params=NS(capabilities=caps)))
        async def call():
            return await server._tool_manager.call_tool("demo_app_card",{},context=ctx)
        self.assertFalse((await call()).meta['demoRows'])
        caps.extensions = {"io.modelcontextprotocol/ui":{}}
        result = await call()
        self.assertEqual(len(result.meta['demoRows']),4)
        self.assertFalse((await call()).meta['demoRows'])
        text = result.model_dump_json(exclude={'meta'})
        for row in result.meta['demoRows']:
            for _,ticket in row['options']:
                self.assertNotIn(ticket,text)

    def test_replay_timeout_and_separate_connections(self):
        demo = Demo()
        with patch('examples.app_demo.time.monotonic',return_value=0):
            rows = demo.start()
            first = demo.result()['receipts']
            def ticket(i,j):
                label,value=rows[i]['options'][j]
                return value,rows[i]['key'],label
            self.assertIn('不匹配',demo.respond(ticket(0,2)[0],rows[0]['key'],'拒绝'))
            self.assertIn('不匹配',demo.respond(ticket(0,2)[0],rows[1]['key'],'确认创建'))
            self.assertIn('无效', Demo().respond(*ticket(0,1)))
            self.assertIn('无效', demo.respond('yes','no','ok'))
            self.assertIn('declined', demo.respond(*ticket(0,1)))
            self.assertIn('无效', demo.respond(*ticket(0,2)))
            self.assertIn('form_cancelled',demo.respond(*ticket(1,0)))
            self.assertIn('无效', demo.respond(*ticket(1,2)))
        with patch('examples.app_demo.time.monotonic',return_value=45):
            self.assertIn('无效',demo.respond(*ticket(2,2)))
            self.assertIn('done',demo.respond(*ticket(3,2)))
            result=demo.result()
        self.assertNotIn('ticket',json.dumps(result))
        self.assertEqual([result[k] for k in ('created','declined','pending')],[1,1,2])
        self.assertEqual([r['operationId'] for r in result['receipts']], [r['operationId'] for r in first])
        self.assertEqual([r['reason'] for r in result['receipts']], [None,'form_cancelled','form_timeout',None])

    def test_negative_mode_never_issues_a_create_option(self):
        demo=Demo(negative_only=True)
        rows=demo.start()
        self.assertEqual(len(rows),3)
        for row in rows:
            self.assertEqual([label for label,_ in row["options"]],["取消保留","拒绝"])
            for label,ticket in row["options"]:
                self.assertIn("不匹配",demo.respond(ticket,row["key"],"确认创建"))
        self.assertEqual(demo.result()["created"],0)

    async def test_negative_app_has_no_creation_button(self):
        server = make_app(negative_only=True)
        tools = {t.name:t for t in await server.list_tools()}
        caps = NS(extensions={"io.modelcontextprotocol/ui":{}})
        result = await server._tool_manager.call_tool(
            "demo_app_card", {}, context=NS(session=NS(client_params=NS(capabilities=caps))))
        self.assertEqual(len(result.meta["demoRows"]),3)
        self.assertTrue(all([label for label,_ in row["options"]] == ["取消保留","拒绝"]
                            for row in result.meta["demoRows"]))
