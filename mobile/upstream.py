"""Cookie-scoped website requests and the original connector's task projections."""
import json
import re
from datetime import UTC, datetime
from uuid import uuid4

import httpx

from .app import project
from .claude_auth import digest


async def courses(site, cookie, offset):
    data = (await site.request(cookie, "/api/my/workbench",
                               params={"section": "courses", "offset": offset}))["data"]
    total, rows = data["courses"], data["rows"]
    if (type(total) is not int or total < 0 or not isinstance(rows, list)
            or len(rows) != min(20, max(0, total - offset))):
        raise ValueError()
    items = [{k: r[k] for k in ("title", "location", "start", "finish")} for r in rows]
    end = offset + len(items)
    return {"day": data["day"], "timezone": "Asia/Shanghai", "courses": items,
            "nextOffset": end if end < total else None}


class SignedOut(Exception):
    pass


class Site:
    def __init__(self, origin, transport):
        self.origin = origin
        self.transport = transport

    async def request(self, cookie, path, *, params=None, command=None):
        # No inbound headers, bearer tokens, user-provided origins or shared cookie jar.
        headers = {"cookie": cookie, "origin": self.origin, "accept": "application/json"}
        async with httpx.AsyncClient(
            base_url="http://app:3000",
            transport=self.transport,
            headers=headers,
            trust_env=False,
            follow_redirects=False,
            timeout=6,
        ) as client:
            if command is None:
                result = await client.get(path, params=params)
            else:
                result = await client.post("/api/mcp/tasks", json=command)
        if result.status_code == 401:
            raise SignedOut()
        if result.status_code != 200 or len(result.content) > 256000:
            raise ValueError("站点拒绝或暂时无法处理请求")
        return result.json()

    async def check(self, cookie):
        result = await self.request(cookie, "/api/my/workbench", params={"section": "summary"})
        if type(result["data"]["todo"]) is not int:
            raise ValueError()

        return result["data"].get("memberId")

    async def active(self, cookie):
        try:
            await self.check(cookie)
            return True
        except SignedOut:
            return False

    async def identity(self, cookie):
        try:
            await self.check(cookie)
            result = await self.request(cookie, "/api/auth/get-session")
            if not result:
                return None
            user = result["user"]
            if not all(isinstance(user.get(k), str) and user[k] for k in ("id", "name")):
                raise ValueError()
            return user["id"], user["name"]
        except SignedOut:
            return None

    async def members(self, grant, name):
        if (
            not re.fullmatch(r"[^\W\d_][^\W\d_ ·.-]{0,39}(?:[ ·.-][^\W\d_]+)*", name)
            or not 2 <= len(name) <= 40
        ):
            raise ValueError("请提供完整姓名")
        rows = (await self.request(grant.cookie, "/api/students", params={"q": name}))["data"]
        return [
            {"id": m["id"], "name": name}
            for m in rows
            if m["name"] == name and type(m["id"]) is int and m["id"] > 0
        ][:10]

    async def draft(self, grant, title, description, names, deadline, still_valid):
        if not title.strip() or not description.strip() or len(names) != len(set(names)):
            raise ValueError()
        if deadline is not None:
            from henubci_mcp.tasks.language import deadline_at
            try:
                when = datetime.fromisoformat(deadline_at(deadline))
            except ValueError:
                return {"error":"请给出准确的北京时间，如下周五下午五点，或带时区 ISO 时间。"}
            if not when.tzinfo or when <= datetime.now(UTC):
                return {"error": "截止时间须在未来，并明确时区，如北京时间 +08:00。"}
            deadline = when.astimezone(UTC).isoformat()
        ids = []
        for name in names:
            matches = await self.members(grant, name)
            if len(matches) != 1:
                return {"state":"needs_input", "field":"member", "executed":False, "name":name,
                        "reason":"ambiguous" if matches else "not_found", "candidates":matches,
                        "error":"未找到唯一匹配的执行人，请核实姓名或在网站处理重名。"}
            ids.append(matches[0]["id"])
        if not still_valid():
            raise SignedOut()
        task = {
            "title": title.strip(),
            "description": description.strip(),
            "deadline": deadline,
            "kind": "assigned",
            "delivery": "individual",
            "directIds": sorted(ids),
            "groupIds": [],
            "fileIds": [],
            "capacity": None,
        }
        fingerprint = digest(json.dumps(task, sort_keys=True))
        if fingerprint not in grant.drafts:
            if len(grant.drafts) >= 40:
                return {"error": "本次授权的预览数量已达上限。"}
            grant.drafts[fingerprint] = str(uuid4())
        key = grant.drafts[fingerprint]
        result = await self.operation(grant, key, {"action": "create", "task": task})
        if result["state"] in ("expired", "declined"):
            grant.drafts.pop(fingerprint, None)
        return result

    async def operation(self, grant, key, proposal=None):
        if key not in grant.drafts.values():
            return {"error": "仅可查询本次授权生成的预览。"}
        command = {"method": "status", "id": key}
        if proposal:
            command.update(method="prepare", input=proposal)
        data = (await self.request(grant.cookie, "/api/mcp/tasks", command=command))["data"]
        state = data["state"]
        if (
            data["operationId"] != key
            or data["action"] != "create"
            or state not in ("pending", "done", "declined", "expired")
        ):
            raise ValueError()
        out = {"operationId": key, "state": state, "published": state == "done"}
        if state == "pending":
            out.update(
                expiresAt=data["expiresAt"],
                confirmUrl=self.origin + "/mcp/confirm/" + key,
                notice="尚未发布。请本人复制链接到无痕窗口，独立登录同一账号，返回链接核对确认。AI 不得打开链接或确认。",
            )
        elif state == "done":
            out.update(taskId=data["result"]["taskId"], confirmedAt=data["result"]["confirmedAt"])
        return out


    async def execute(self, grant, member_id, valid, action, args, *, general, previews):
        if general and action == "business":
            from .business import run
            return await run(self, grant, member_id, valid, *args)
        if general and action == "courses":
            return await courses(self, grant.cookie, *args)
        if action == "summary":
            (page,) = args
            data = await self.request(grant.cookie, "/api/my/workbench", params=page.model_dump())
            return project(data["data"], page)
        if not previews:
            raise ValueError("未授权任务草稿")
        if action == "members":
            return {"matches": await self.members(grant, *args)}
        if action == "draft":
            return await self.draft(grant, *args, still_valid=valid)
        if action == "operation":
            return await self.operation(grant, *args)
        raise ValueError()
