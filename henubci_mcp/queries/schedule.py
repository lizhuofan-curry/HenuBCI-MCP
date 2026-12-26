"""Schedule, availability, calendar and slot-planning query methods."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from henubci_mcp.attachments.local_files import Problem
from henubci_mcp.queries._common import Clock, ID, TaskBatch, fields, today, tool
from henubci_mcp.schedule import planning
from henubci_mcp.tasks.language import Day, Names, attendees, candidates


class ScheduleMixin:
    def _week(self, day):
        cal = self._read("availability/query", {"weekday": 1, "studentIds": [self.me]})
        term = cal["semester"]
        week = (day - date.fromisoformat(term["startDate"])).days // 7 + 1
        if not 1 <= week <= term["weekCount"] or day > date.fromisoformat(term["endDate"]):
            raise Problem("日期超出当前教学学期，不能据此推断有空。")
        return cal, week

    @tool
    def search_members(
        self,
        name: Annotated[
            str,
            Field(min_length=1, max_length=30, description="成员姓名关键词（不可输入学号或通配符）"),
        ],
    ) -> dict:
        """按姓名查共同空闲所需成员编号。重名时先请用户选择，禁止枚举。"""
        name = name.strip()
        if not name or any(c in name for c in "%_\\") or any(c.isdigit() for c in name):
            raise Problem("请提供姓名，不要输入学号或通配符。")
        return {"members": candidates(self, "member", name)[:10]}

    @tool
    def get_my_schedule(
        self,
        day: Annotated[
            Day | None,
            Field(description="单日日期（支持 YYYY-MM-DD、明天、下周五）；省略则查今天。查整周请改用 get_week_schedule"),
        ] = None,
    ) -> dict:
        """按北京时间查询本人单日课程。支持 YYYY-MM-DD、明天、下周五，省略查今天。查整周课表请用 get_week_schedule。"""
        day = day or today()
        cal, week = self._week(day)
        rows = self._read(
            f"students/{self.me}/schedule",
            semester=int(cal["semester"]["id"]),
            week=week,
        )
        times = {p["periodNo"]: p for p in cal["periods"]}
        courses = []
        for c in rows["courses"]:
            if c["weekday"] == day.isoweekday() and week in c["weeks"]:
                courses.append(
                    dict(
                        fields(c, "name location startPeriod endPeriod"),
                        start=times.get(c["startPeriod"], {}).get("startTime"),
                        end=times.get(c["endPeriod"], {}).get("endTime"),
                    )
                )
        return {"day": day.isoformat(), "week": week, "courses": courses}

    @tool
    def get_week_schedule(
        self,
        week: Annotated[
            int,
            Field(ge=1, le=30, description="教学周次（1–30），与 day 二选一；均省略则查本周"),
        ]
        | None = None,
        day: Annotated[
            Day | None,
            Field(description="任意日期（如 2026-04-20、下周一），自动定位所属教学周；与 week 二选一"),
        ] = None,
    ) -> dict:
        """查本人当前学期指定教学周的每日课表、节次、地点。week 与日期 day 二选一，均省略查本周。只看单日可用 get_my_schedule。"""
        return planning.schedule(self, week, day)

    @tool
    def find_common_free_time(
        self,
        day: Annotated[
            Day,
            Field(description="要查共同空闲的具体单日（支持 YYYY-MM-DD、明天、下周五）；跨多日推荐组会请用 find_meeting_slots"),
        ],
        member_ids: Annotated[
            list[ID],
            Field(min_length=1, max_length=15, description="成员 ID 列表（自动包含本人），可与 member_names/group_names 配合"),
        ]
        | None = None,
        minimum_minutes: Annotated[
            int,
            Field(ge=0, le=720, description="最短连续空闲分钟数（0–720）"),
        ] = 0,
        basis: Annotated[
            Literal["periods", "net"],
            Field(description="统计口径：'periods' 沿用课表节次跨度；'net' 排除长课间按净空闲分段"),
        ] = "periods",
        member_names: Annotated[
            Names | None,
            Field(description="成员姓名列表（自动解析为 member_ids，重名时会返回候选列表）"),
        ] = None,
        group_names: Annotated[
            Names | None,
            Field(description="项目小组名称列表（自动展开组内成员）"),
        ] = None,
    ) -> dict:
        """按课表找本人和所选成员某日共同空闲，自动包含本人。组会用 net 在长课间分段，periods 沿用旧节次范围。不能保证无其他安排。可传 member_names 或 member_ids，并可添加 group_names。日期支持明天、下周五。"""
        member_ids = attendees(self, member_ids, member_names, group_names)
        if isinstance(member_ids, dict):
            return member_ids
        cal, week = self._week(day)
        result = self._read(
            "availability/query",
            {
                "studentIds": list(dict.fromkeys([self.me, *member_ids])),
                "weekday": day.isoweekday(),
                "week": week,
                "minimumMinutes": minimum_minutes,
            },
        )
        row = result["days"][0]
        if row["date"] != day.isoformat() or result["semester"]["id"] != cal["semester"]["id"]:
            raise Problem("教学日期不匹配，请重新查询。")
        if basis == "net":
            if {m["id"] for m in result["members"]} != {self.me, *member_ids}:
                raise Problem("空闲查询成员不匹配。")
            return {
                "day": row["date"],
                "timeBasis": "net",
                "ranges": planning.free_ranges(result, row, minimum_minutes),
            }
        return {
            "day": row["date"],
            "ranges": [fields(x, "startTime endTime durationMinutes") for x in row["ranges"]],
        }

    @tool
    def find_meeting_slots(
        self,
        member_ids: Annotated[
            list[ID],
            Field(min_length=1, max_length=15, description="参会成员 ID 列表（自动包含本人）"),
        ]
        | None = None,
        start: Annotated[
            Day | None,
            Field(description="搜索起始日期（支持明天、下周一），省略从今天开始"),
        ] = None,
        days: Annotated[
            int,
            Field(ge=1, le=7, description="向后搜索天数（1–7，默认 7 天）"),
        ] = 7,
        minutes: Annotated[
            int,
            Field(ge=15, le=360, description="会议所需时长（分钟，15–360，默认 60）"),
        ] = 60,
        earliest: Annotated[
            Clock,
            Field(description="每日最早可开会时刻（HH:MM，默认 08:00）"),
        ] = "08:00",
        latest: Annotated[
            Clock,
            Field(description="每日最晚结束时刻（HH:MM，默认 21:00）"),
        ] = "21:00",
        limit: Annotated[
            int,
            Field(ge=1, le=10, description="最多返回的推荐时段数（1–10，默认 3）"),
        ] = 3,
        basis: Annotated[
            Literal["elapsed", "net"],
            Field(description="时长口径：'elapsed' 按实际跨度计入短课间；'net' 仅计完整无课节次净时长"),
        ] = "elapsed",
        member_names: Annotated[
            Names | None,
            Field(description="参会成员姓名列表"),
        ] = None,
        group_names: Annotated[
            Names | None,
            Field(description="参会项目小组名称列表"),
        ] = None,
    ) -> dict:
        """推荐未来几天本人和指定成员的共同空闲组会时段。自动含本人。北京时间，仅依据课表，不发邀请。要求净空闲用 net，每日最长完整节次，排除课间。elapsed 按实际跨度计入短课间。可传 member_names 或 member_ids，并可添加 group_names。日期支持明天、下周五。"""
        member_ids = attendees(self, member_ids, member_names, group_names)
        if isinstance(member_ids, dict):
            return member_ids
        return planning.meetings(
            self, member_ids, start, days, minutes, earliest, latest, limit, basis
        )

    @tool
    def get_task_calendar(
        self,
        start: Annotated[
            Day | None,
            Field(description="日历起始日期，省略为今天"),
        ] = None,
        days: Annotated[
            int,
            Field(ge=1, le=31, description="统计天数窗口（1–31，默认 7 天）"),
        ] = 7,
        offset: Annotated[
            int,
            Field(ge=0, le=10000, description="待办列表分页偏移量，按 nextOffset 续查"),
        ] = 0,
    ) -> dict:
        """按北京时间查本人待交截止日历（按日期排布），默认今天起七天。按逾期/24h 分桶汇总请用 get_deadline_overview。未定日期单列，nextOffset 非空时续查。"""
        return planning.calendar(self, start, days, offset)

    @tool
    def plan_task_slots(
        self,
        task_ids: TaskBatch,
        start: Annotated[
            Day | None,
            Field(description="排期起始日期，省略为今天"),
        ] = None,
        days: Annotated[
            int,
            Field(ge=1, le=7, description="向后排期天数（1–7，默认 7 天）"),
        ] = 7,
        minutes: Annotated[
            int,
            Field(ge=15, le=360, description="每项任务的单次专注工作块时长（分钟，15–360）"),
        ] = 60,
    ) -> dict:
        """联合本人课表与最多 3 项本人正在执行的任务，按截止时间给出互不重叠的建议工作时段。不分配任务，不写入日历。"""
        return planning.plan(self, task_ids, start, days, minutes)
