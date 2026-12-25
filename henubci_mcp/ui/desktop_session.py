"""Serial desktop RPC. Personal requests always go through the local bridge."""

from contextlib import ExitStack
import httpx
from connect import exclusive_login, login, bridge, trusted_origin
from service import Problem, dispatch, VERSION, TOOLS, diagnostics
from server import call_local
from control_center import usage


def sign_out(client):
    try:
        if client.cookies:
            client.post("/api/auth/sign-out", json={}).raise_for_status()
    except httpx.HTTPError:
        raise Problem("本机连接已关闭，服务端退出尚未确认。")
    finally:
        client.cookies.clear()


class DesktopSession:
    def __init__(self, demo=False):
        self.demo = demo
        self.stack = None
        self.mock = None
        if demo:
            from examples.demo import fixture

            self.mock = fixture()
            self.call("watch_task", task_id=7, confirm=True)

    def close(self):
        if self.stack:
            stack, self.stack = self.stack, None
            stack.close()
        if self.mock:
            self.mock.files.cleanup(logout=True)
            self.mock.client.close()
            self.mock = None

    def start(self, origin, user, password, chat=False):
        if self.demo or self.stack:
            raise Problem("请先退出当前会话。")
        origin = trusted_origin(origin)
        user = user.strip()
        if not user.isalnum() or not password:
            raise Problem("请填写本人学号和密码。")
        with ExitStack() as stack:
            stack.enter_context(exclusive_login())
            client = stack.enter_context(
                httpx.Client(
                    base_url=origin,
                    headers={"Origin": origin},
                    timeout=10,
                    follow_redirects=False,
                    trust_env=False,
                )
            )
            stack.callback(sign_out, client)
            queries = login(client, user, password, chat=chat)
            queries.task_proposals = True
            stack.enter_context(bridge(queries))
            self.stack = stack.pop_all()

    def call(self, name, **args):
        if self.demo:
            if not self.mock:
                raise Problem("演示已结束。")
            result = dispatch(self.mock, name, args)
        else:
            result = call_local(name, args)
        if "error" in result:
            raise Problem(result["error"])
        return result["data"]

    def run(self, command, args):
        if not self.demo and command not in ("home", "settings", "login", "logout") and not self.stack:
            status = self.call("get_connection_status")
            if not status["connected"] or status["version"] != VERSION:
                raise Problem("其他窗口会话未开启或版本不同，请刷新连接。")
        if command == "login":
            try:
                self.start(**args)
            finally:
                args.clear()
            return self.run("home", {})
        if command == "logout":
            if not self.stack:
                raise Problem("只能退出本窗口建立的连接。")
            self.close()
            return {"state": "disconnected"}
        if command == "home":
            status = self.call("get_connection_status")
            if not status["connected"]:
                return {"state": status["state"], "message": "" if status["state"] == "disconnected" else status.get("message")}
            if status["version"] != VERSION:
                raise Problem("登录程序版本不同，请先在原窗口退出旧版登录。")
            data = self.call("get_personal_briefing")
            return dict(state="connected", data=data)
        if command == "settings":
            status = self.call("get_connection_status")
            return dict(
                status=status,
                tools=len(TOOLS),
                engine=diagnostics(status)["ocrEngine"],
                stats=[] if self.demo else usage(),
                cache=self.call("get_cache_status") if status["connected"] else {},
            )
        if command == "detail":
            detail = self.call("get_task_full_context", **args)
            detail["watched"] = args["task_id"] in self.call("list_watched_tasks")["taskIds"]
            return detail
        if command == "search":
            params = dict(args)
            matches = []
            issues = []
            sections = 0
            for _ in range(4):
                page = self.call("search_all_attachments", **params)
                matches.extend(page["matches"])
                issues.extend(page["issues"])
                sections += page["sectionsRead"]
                if not page["next"] or len(matches) >= 60:
                    break
                params.update(page["next"])
            return dict(matches=matches, issues=issues, sections=sections, next=page["next"])
        if command == "locate":
            args = dict(args)
            pos = args.pop("position")
            key = args.pop("keyword")
            data = self.call("read_attachment_text", **args, offset=max(0, pos - 320), limit=1)
            if not data["sections"]:
                raise Problem("未获得该段文字，请重新搜索。")
            text = data["sections"][0]["text"]
            at = min(pos, 320)
            if text[at : at + len(key)].casefold() != key.casefold():
                raise Problem("原文或位置已改变，请重新搜索。")
            return dict(text=text, start=at, length=len(key))
        return self.call(command, **args)
