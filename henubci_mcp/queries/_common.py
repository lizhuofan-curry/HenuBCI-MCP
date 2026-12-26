"""Shared types, tool registry and helpers for domain query mixins."""
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, validate_call

FileId = Annotated[
    str,
    Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        description="附件 UUID（从任务详情或附件列表的 arguments.file_id 原样获取）",
    ),
]
ID = Annotated[int, Field(gt=0, le=9007199254740991)]
Clock = Annotated[
    str,
    Field(
        pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$",
        description="24 小时制时刻（HH:MM，北京时间）",
    ),
]
TaskBatch = Annotated[
    list[ID],
    Field(min_length=1, max_length=3, description="1 至 3 个任务 ID 列表"),
]
TextQuery = Annotated[
    str,
    Field(min_length=1, max_length=100, description="非空搜索关键词（1–100 字符）"),
]
DocLimit = Annotated[
    int,
    Field(ge=1, le=20, description="单次最多读取的页数或工作表数（1–20）"),
]
DocOffset = Annotated[
    int,
    Field(ge=0, le=10485760, description="续读字符偏移量（由上一次返回的 next.offset 提供）"),
]
OCR = Literal["off", "auto", "force"]
DetailMode = Annotated[
    Literal["summary", "full"],
    Field(
        description=(
            "返回详略模式：'full'（默认）返回全部完整字段；"
            "'summary' 剥离冗长下载/预览 URL 与说明文本，截断超长正文，适合快速概览并节省上下文。"
        )
    ),
]

TOOLS = {}


class AttachmentRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: ID
    file_id: FileId
    round_id: ID | None = None
    before: ID | None = None


def tool(fn):
    TOOLS[fn.__name__] = validate_call(fn)
    return fn


def fields(obj, keys):
    return {key: obj[key] for key in keys.split() if key in obj}


def today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()
