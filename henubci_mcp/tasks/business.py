"""Typed personal changes and non-recursive, bounded workflow drafts."""

from .language import DeadlineValue
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[int, Field(strict=True, ge=1, le=9007199254740991)]
Ids = Annotated[list[Id], Field(max_length=200)]
Messages = Annotated[list[Id], Field(min_length=1, max_length=50)]
Title = Annotated[str, Field(min_length=1, max_length=120)]
Body = Annotated[str, Field(min_length=1, max_length=20000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Work(Strict):
    title: Title
    description: Body
    status: Literal["active", "completed", "paused"]


class Course(Strict):
    semester_id: Id
    name: Annotated[str, Field(min_length=1, max_length=100)]
    weekday: Annotated[int, Field(ge=1, le=7)]
    start_period: Annotated[int, Field(ge=1, le=20)]
    end_period: Annotated[int, Field(ge=1, le=20)]
    weeks: Annotated[
        list[Annotated[int, Field(ge=1, le=30)]], Field(min_length=1, max_length=30)
    ]
    teacher: Annotated[str, Field(max_length=80)] | None = None
    location: Annotated[str, Field(max_length=120)] | None = None
    note: Annotated[str, Field(max_length=500)] | None = None
    color: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] = "#dce8e3"

    @model_validator(mode="after")
    def validate_time(self):
        if self.start_period > self.end_period or len(set(self.weeks)) != len(
            self.weeks
        ):
            raise ValueError("节次或周次无效")
        return self

    def wire(self):
        data = self.model_dump()
        for key, dest in (
            ("semester_id", "semesterId"),
            ("start_period", "startPeriod"),
            ("end_period", "endPeriod"),
        ):
            data[dest] = data.pop(key)
        data["weeks"] = sorted(self.weeks)
        return data


class PersonalAssignment(Strict):
    member_id: Id
    description: Body


class Roster(Strict):
    member_ids: Ids
    group_ids: Ids
    assignments: Annotated[list[PersonalAssignment], Field(max_length=200)] | None = (
        None
    )

    def targets(self):
        data = {"directIds": self.member_ids, "groupIds": self.group_ids}
        if self.assignments is not None:
            data["personalAssignments"] = [
                dict(studentId=a.member_id, description=a.description)
                for a in self.assignments
            ]
        return data


class Create(Roster):
    action: Literal["create"]
    title: Title
    description: Body
    deadline: DeadlineValue | None = None
    delivery: Literal["individual", "shared"] = "individual"

    def wire(self):
        return dict(
            action=self.action,
            task=dict(
                **self.targets(),
                title=self.title,
                description=self.description,
                deadline=self.deadline,
                delivery=self.delivery,
                capacity=None,
                kind="assigned",
                fileIds=[],
            ),
        )


class Assign(Roster):
    action: Literal["assign"]
    task_id: Id

    def wire(self):
        return dict(action=self.action, taskId=self.task_id, targets=self.targets())


class Review(Strict):
    action: Literal["review"]
    task_id: Id
    submission_id: Id
    decision: Literal["approve", "return"]
    reason: Annotated[str, Field(max_length=2000)]

    def wire(self):
        return dict(
            action=self.action,
            taskId=self.task_id,
            submissionId=self.submission_id,
            decision=self.decision,
            reason=self.reason,
        )


class Deadline(Strict):
    action: Literal["deadline"]
    task_id: Id
    deadline: DeadlineValue | None

    def wire(self):
        return dict(action=self.action, taskId=self.task_id, deadline=self.deadline)


class NewWork(Strict):
    action: Literal["work_create"]
    record: Work

    def wire(self):
        return dict(action="workCreate", record=self.record.model_dump())


class NewCourse(Strict):
    action: Literal["course_create"]
    course: Course

    def wire(self):
        return dict(action="courseCreate", course=self.course.wire())


class Read(Strict):
    action: Literal["notifications_read"]
    ids: Messages

    def wire(self):
        return dict(action="notificationsRead", ids=self.ids)


Step = Annotated[
    Create | Assign | Review | Deadline | NewWork | NewCourse | Read,
    Field(discriminator="action"),
]
Steps = Annotated[list[Step], Field(min_length=2, max_length=8)]


class GroupChange(Strict):
    operation: Literal["create", "rename", "add", "remove", "transfer", "delete"]
    group_id: Id | None = None
    student_id: Id | None = None
    name: Annotated[str, Field(min_length=1, max_length=40)] | None = None

    @model_validator(mode="after")
    def required_fields(self):
        if (
            (self.group_id is not None) != (self.operation != "create")
            or (self.student_id is not None)
            != (self.operation in ("add", "remove", "transfer"))
            or (self.name is not None) != (self.operation in ("create", "rename"))
        ):
            raise ValueError("小组操作字段不匹配")
        return self

    def wire(self):
        data = self.model_dump(exclude_none=True)
        for key, dest in (("group_id", "groupId"), ("student_id", "studentId")):
            if key in data:
                data[dest] = data.pop(key)
        return data


class Replacement(Roster):
    title: Title
    description: Body
    deadline: DeadlineValue | None
    capacity: Annotated[int, Field(ge=1, le=1000)] | None
    kind: Literal["assigned", "announcement"]
    delivery: Literal["individual", "shared"]
    file_ids: Annotated[
        list[
            Annotated[
                str,
                Field(
                    pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$"
                ),
            ]
        ],
        Field(max_length=5),
    ]
    assignments: Annotated[list[PersonalAssignment], Field(max_length=200)]

    def wire(self):
        return dict(
            **self.targets(),
            title=self.title,
            description=self.description,
            deadline=self.deadline,
            kind=self.kind,
            delivery=self.delivery,
            capacity=self.capacity,
            fileIds=self.file_ids,
        )
