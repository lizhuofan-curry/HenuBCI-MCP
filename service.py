"""Bounded queries facade. Only the interactive helper holds an authenticated client."""
import re
from typing import Annotated

import httpx
from pydantic import Field

from henubci_mcp.attachments.document_reader import ocr_engine
from henubci_mcp.attachments.local_files import (
    ALLOWED,
    MAX_BYTES,
    PREVIEW,
    AccessProblem,
    LocalFiles,
    Problem,
)
from henubci_mcp.queries.library import LIBRARY, LibraryMixin
from henubci_mcp.queries import (
    AttachmentRef,
    AttachmentsMixin,
    BriefingMixin,
    Clock,
    DetailMode,
    DocLimit,
    DocOffset,
    FileId,
    ID,
    OCR,
    ScheduleMixin,
    TOOLS,
    TaskBatch,
    TasksMixin,
    TextQuery,
    fields,
    today,
    tool,
)
from henubci_mcp.tasks.operations import TASK_TOOLS, dispatch_action

VERSION = "0.14.0-rc.2"
EXPECTED_MCP_CONTRACT_VERSION = "1.0"
EXPECTED_MCP_CONTRACT_MAJOR = int(EXPECTED_MCP_CONTRACT_VERSION.split(".", 1)[0])
_CONTRACT_VERSION_RE = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?", re.ASCII)


def validate_contract_version(server_version) -> str | None:
    """校验服务端 MCP 契约主版本；未提供或主版本匹配返回 None，否则返回中文升级建议。"""
    if server_version is None:
        return None
    if not isinstance(server_version, str):
        return (
            f"服务端返回的 MCP 契约版本格式异常（{server_version!r}），"
            f"当前客户端期望主版本 v{EXPECTED_MCP_CONTRACT_MAJOR}.x（{EXPECTED_MCP_CONTRACT_VERSION}），"
            "请升级 HenuBCI-MCP 或核对站点版本。"
        )
    cleaned = server_version.strip()
    match = _CONTRACT_VERSION_RE.fullmatch(cleaned)
    if not match:
        return (
            f"服务端返回的 MCP 契约版本格式异常（{server_version!r}），"
            f"当前客户端期望主版本 v{EXPECTED_MCP_CONTRACT_MAJOR}.x（{EXPECTED_MCP_CONTRACT_VERSION}），"
            "请升级 HenuBCI-MCP 或核对站点版本。"
        )
    # A malformed server reply must not crash diagnostics at Python's int digit limit.
    if match.group(1) != str(EXPECTED_MCP_CONTRACT_MAJOR):
        return (
            f"服务端 MCP 契约版本为 {cleaned}，与当前客户端期望主版本 "
            f"v{EXPECTED_MCP_CONTRACT_MAJOR}.x（{EXPECTED_MCP_CONTRACT_VERSION}）不兼容，"
            "请升级 HenuBCI-MCP 或核对站点版本。"
        )
    return None


def connection(state, message):
    return {
        "version": VERSION,
        "state": state,
        "connected": state == "connected",
        "message": message,
    }


class Queries(LibraryMixin, ScheduleMixin, TasksMixin, AttachmentsMixin, BriefingMixin):
    def __init__(self, client, me, name=None, root=None):
        self.client, self.me, self.name = client, int(me), name
        self.work_seen = {}
        self.files = LocalFiles(root, client.base_url, me) if root else None
        self.server_contract_version = None

    def _authorize(self, response):
        if response.status_code in (401, 403):
            self.work_seen.clear()
            if self.files:
                self.files.cleanup(logout=True)
            if response.status_code == 401:
                raise AccessProblem(
                    "expired",
                    "登录已过期，请关闭旧登录窗口并重新运行 launchers/登录.command。",
                )
            raise AccessProblem("forbidden", "当前身份无权访问，请核对成员身份和访问权限。")

    def _read(self, path, body=None, **params):
        if body is not None and path not in ("availability/query", "notifications/search"):
            raise Problem("禁止调用")
        r = self.client.request(
            "GET" if body is None else "POST",
            "/api/" + path,
            params=params,
            json=body,
        )
        self._authorize(r)
        if (
            r.status_code == 404
            and path.endswith("/snapshot")
            and "application/json" in r.headers.get("content-type", "")
        ):
            if r.json().get("code") in ("TASK_NOT_FOUND", "ROUND_NOT_FOUND"):
                raise Problem("任务或轮次不存在，请核对编号。")
        if r.status_code == 404 and path.startswith("my/work/"):
            self.work_seen.pop(int(path.rsplit("/", 1)[1]), None)
            raise Problem("工作记录已删除或站点未提供详情接口。")
        if r.status_code in (404, 405):
            raise Problem("当前后端未提供此只读接口，未调用旧接口。")
        if r.status_code != 200:
            raise Problem(f"查询失败 HTTP {r.status_code}，请检查参数或稍后重试。")
        data = r.json()["data"]
        if isinstance(data, dict) and "mcpContractVersion" in data:
            self.server_contract_version = data["mcpContractVersion"]
        return data

    @tool
    def get_connection_status(self) -> dict:
        """检查登录进程及服务端会话。未连接或过期时引导本人在终端登录。"""
        try:
            self.get_my_dashboard()
        except AccessProblem as exc:
            return connection(exc.state, str(exc))
        except httpx.HTTPError:
            return connection("offline", "服务连接失败，请检查网络后重试。")
        except (Problem, KeyError, ValueError, TypeError):
            return connection("unavailable", "暂时无法验证会话，请核对服务版本或稍后重试。")
        enabled = bool(getattr(self, "task_proposals", False))
        message = (
            "已连接，可查询和提交草稿。执行须本人独立确认。"
            if enabled
            else "已连接，可查询本人信息。"
        )
        from henubci_mcp.tasks.operations import chat_active

        delegated = enabled and chat_active(self)
        if delegated:
            message = "已登录。本机 chat 配置可在授权期内直接发布本连接新建的任务和公告。"
        result = {
            **connection("connected", message),
            "taskProposals": enabled,
            "chatDelegated": delegated,
        }
        server_contract = getattr(self, "server_contract_version", None)
        if server_contract is not None:
            result["mcpContractVersion"] = server_contract
        return result

    @tool
    def get_current_user(self) -> dict:
        """核验当前连接，返回本人内部编号与登录时确认的姓名，不返回学号或凭据。"""
        self.list_work_records()
        return {"memberId": self.me, "name": self.name}

    @tool
    def diagnose_connection(
        self,
        client_tool_count: Annotated[int, Field(ge=0, le=1000)] | None = None,
    ) -> dict:
        """诊断登录会话、工具版本、OCR 引擎。可传入客户实际列出的 HenuBCI 工具数。"""
        return diagnostics(self.get_connection_status(), client_tool_count)


def diagnostics(status, count=None, proposals=False, profile=None, contract_version=None):
    from henubci_mcp.runtime.catalog import selected

    visible = selected(profile, proposals)
    from henubci_mcp.tasks.interactive import INTERACTIVE

    total = len(TOOLS) + (len(TASK_TOOLS) + len(INTERACTIVE) if proposals else 0)
    if visible is not None:
        total = len(visible)
    tips = []
    if status.get("version") and status["version"] != VERSION:
        tips.append("登录进程版本与 MCP 不一致，请先正常退出再重启登录程序。")
    if proposals and status.get("connected") and not status.get("taskProposals"):
        tips.append("当前登录桥未启用任务摘要，请本人退出旧登录并用统一登录重新连接。")
    if count is not None and count != total:
        tips.append("客户端工具数与本机不同，请重连 HenuBCI MCP 或刷新工具列表。")
    if not status.get("connected"):
        tips.append(status.get("message", "请检查个人登录窗口。"))
    server_contract = (
        contract_version if contract_version is not None else status.get("mcpContractVersion")
    )
    contract_tip = validate_contract_version(server_contract)
    if contract_tip:
        tips.append(contract_tip)
    return {
        "profile": profile or ("tasks" if proposals else "basic"),
        "serverVersion": VERSION,
        "expectedContractVersion": EXPECTED_MCP_CONTRACT_VERSION,
        "serverContractVersion": server_contract,
        "bridge": status,
        "registeredTools": total,
        "clientToolCount": count,
        "ocrEngine": ocr_engine()[0],
        "advice": tips,
    }


def dispatch(queries, name, args):
    try:
        if name in LIBRARY and isinstance(args, dict):
            return {"data": LIBRARY[name](queries, **args)}
        if getattr(queries, "library_read", False) is True:
            raise Problem("本次登录仅允许查询知识库。")
        if name in TASK_TOOLS and isinstance(args, dict):
            return dispatch_action(queries, name, args)
        if name not in TOOLS or not isinstance(args, dict):
            raise Problem("不支持的工具或参数")
        return {"data": TOOLS[name](queries, **args)}
    except Problem as exc:
        return {"error": str(exc)}
    except httpx.HTTPError:
        return {"error": "网络请求失败，请检查连接。"}
    except OSError:
        return {"error": "本地文件操作失败，请检查目录权限与可用空间。"}
    except Exception:
        return {"error": "参数或返回格式异常，查询未完成。"}
