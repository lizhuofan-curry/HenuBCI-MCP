"""Domain query mixins split out from the service facade."""
from henubci_mcp.queries._common import (
    AttachmentRef,
    Clock,
    DetailMode,
    DocLimit,
    DocOffset,
    FileId,
    ID,
    OCR,
    TOOLS,
    TaskBatch,
    TextQuery,
    fields,
    today,
    tool,
)
from henubci_mcp.queries.attachments import AttachmentsMixin
from henubci_mcp.queries.briefing import BriefingMixin
from henubci_mcp.queries.schedule import ScheduleMixin
from henubci_mcp.queries.tasks import TasksMixin

__all__ = [
    "AttachmentRef",
    "AttachmentsMixin",
    "BriefingMixin",
    "Clock",
    "DetailMode",
    "DocLimit",
    "DocOffset",
    "FileId",
    "ID",
    "OCR",
    "ScheduleMixin",
    "TOOLS",
    "TaskBatch",
    "TasksMixin",
    "TextQuery",
    "fields",
    "today",
    "tool",
]
