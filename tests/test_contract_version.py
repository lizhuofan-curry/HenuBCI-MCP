"""Unit tests for backwards-compatible MCP contract version validation."""
from unittest import TestCase
import httpx

from examples.demo import fixture, respond
from service import (
    EXPECTED_MCP_CONTRACT_VERSION,
    Queries,
    TOOLS,
    VERSION,
    diagnostics,
    validate_contract_version,
)


class ContractVersionTests(TestCase):
    def setUp(self):
        self.q = fixture()
        self.addCleanup(self.q.client.close)

    def _make_queries(self, handler):
        client = self.enterContext(
            httpx.Client(
                base_url="https://fixture.invalid",
                transport=httpx.MockTransport(handler),
            )
        )
        return Queries(client, 1, root=self.q.files.root)

    def test_expected_constant(self):
        self.assertEqual(EXPECTED_MCP_CONTRACT_VERSION, "1.0")

    def test_missing_contract_version_is_backwards_compatible(self):
        self.assertIsNone(validate_contract_version(None))
        status = {"version": VERSION, "connected": True}
        info = diagnostics(status, len(TOOLS))
        self.assertEqual(info["expectedContractVersion"], "1.0")
        self.assertIsNone(info["serverContractVersion"])
        self.assertEqual(info["advice"], [])

    def test_compatible_contract_versions_produce_no_warning(self):
        for ver in ("1.0", "1.2", "1.2.3", " 1.0 "):
            self.assertIsNone(validate_contract_version(ver))
            status = {
                "version": VERSION,
                "connected": True,
                "mcpContractVersion": ver,
            }
            info = diagnostics(status, len(TOOLS))
            self.assertEqual(info["serverContractVersion"], ver)
            self.assertEqual(info["advice"], [])

    def test_incompatible_major_version_gives_chinese_upgrade_advice(self):
        for ver in ("2.0", "0.9", "3.1.0"):
            tip = validate_contract_version(ver)
            self.assertIsNotNone(tip)
            self.assertIn(ver, tip)
            self.assertIn("升级", tip)
            status = {
                "version": VERSION,
                "connected": True,
                "mcpContractVersion": ver,
            }
            info = diagnostics(status, len(TOOLS))
            self.assertEqual(info["serverContractVersion"], ver)
            self.assertEqual(len(info["advice"]), 1)
            self.assertIn("升级", info["advice"][0])
            self.assertIn(ver, info["advice"][0])

    def test_malformed_contract_version_gives_chinese_upgrade_advice(self):
        for bad in ("", "   ", "abc", "v1.0", "1", "1.x", "1.2３", 123, ["1.0"]):
            tip = validate_contract_version(bad)
            self.assertIsNotNone(tip, f"Expected warning for malformed version {bad!r}")
            self.assertIn("升级", tip)
            info = diagnostics(
                {"version": VERSION, "connected": True, "mcpContractVersion": bad},
                len(TOOLS),
            )
            self.assertEqual(len(info["advice"]), 1)
            self.assertIn("升级", info["advice"][0])

    def test_long_major_warns_without_an_integer_conversion_error(self):
        tip = validate_contract_version("9" * 5000 + ".0")
        self.assertIn("不兼容", tip)

    def test_explicit_contract_version_parameter_overrides_status(self):
        status = {"version": VERSION, "connected": True, "mcpContractVersion": "1.0"}
        info = diagnostics(status, len(TOOLS), contract_version="2.0")
        self.assertEqual(info["serverContractVersion"], "2.0")
        self.assertEqual(len(info["advice"]), 1)
        self.assertIn("升级", info["advice"][0])

    def test_permissions_propagates_contract_version_to_diagnose_connection(self):
        def make_handler(contract_version):
            def handler(req):
                if req.url.path == "/api/mcp/tasks":
                    payload = {"canCreateTask": True}
                    if contract_version is not None:
                        payload["mcpContractVersion"] = contract_version
                    return httpx.Response(200, json={"data": payload})
                return respond(req)

            return handler

        from henubci_mcp.tasks.operations import dispatch_action

        # Legacy server omitting mcpContractVersion
        q_legacy = self._make_queries(make_handler(None))
        q_legacy.task_proposals = True
        perms_legacy = dispatch_action(q_legacy, "get_my_permissions", {})["data"]
        self.assertNotIn("mcpContractVersion", perms_legacy)
        diag_legacy = q_legacy.diagnose_connection(len(TOOLS))
        self.assertIsNone(diag_legacy["serverContractVersion"])
        self.assertEqual(diag_legacy["advice"], [])

        # Compatible server returning "1.0"
        q_ok = self._make_queries(make_handler("1.0"))
        q_ok.task_proposals = True
        perms_ok = dispatch_action(q_ok, "get_my_permissions", {})["data"]
        self.assertEqual(perms_ok["mcpContractVersion"], "1.0")
        diag_ok = q_ok.diagnose_connection(len(TOOLS))
        self.assertEqual(diag_ok["serverContractVersion"], "1.0")
        self.assertEqual(diag_ok["advice"], [])

        # Incompatible server returning "2.0"
        q_bad = self._make_queries(make_handler("2.0"))
        q_bad.task_proposals = True
        perms_bad = dispatch_action(q_bad, "get_my_permissions", {})["data"]
        self.assertEqual(perms_bad["mcpContractVersion"], "2.0")
        diag_bad = q_bad.diagnose_connection(len(TOOLS))
        self.assertEqual(diag_bad["serverContractVersion"], "2.0")
        self.assertEqual(len(diag_bad["advice"]), 1)
        self.assertIn("升级", diag_bad["advice"][0])
        self.assertIn("2.0", diag_bad["advice"][0])

    def test_workbench_response_propagates_contract_version_to_diagnose_connection(self):
        def handler(req):
            resp = respond(req)
            if req.url.path == "/api/my/workbench":
                body = resp.json()
                body["data"]["mcpContractVersion"] = "2.0"
                return httpx.Response(200, json=body)
            return resp

        q = self._make_queries(handler)
        diag = q.diagnose_connection(len(TOOLS))
        self.assertEqual(diag["serverContractVersion"], "2.0")
        self.assertEqual(len(diag["advice"]), 1)
        self.assertIn("升级", diag["advice"][0])
