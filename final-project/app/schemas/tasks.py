import re
from datetime import date
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.auth import InputModel

Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
TaskStatus = Literal["pending", "completed"]
Priority = Annotated[int, Field(strict=True, ge=1, le=3)]
Minutes = Annotated[int, Field(strict=True, ge=1, le=1440)]
MAX_ID = 2**63 - 1  # предел целого числа в sqlite
CategoryId = Annotated[int, Field(strict=True, gt=0, le=MAX_ID)]
Description = Annotated[str, StringConstraints(max_length=4000)]


def check_date_format(value: object) -> str:
    # без проверки Pydantic превращает число 0 в дату 1970-01-01
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
    ):
        raise ValueError("Use YYYY-MM-DD for due_date")
    return value


DueDate = Annotated[date, BeforeValidator(check_date_format)]


class CategoryWrite(InputModel):
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
    ]


class CategoryView(CategoryWrite):
    model_config = ConfigDict(from_attributes=True)

    id: int


class TaskWrite(InputModel):
    title: Title
    category_id: CategoryId
    description: Description = ""
    priority: Priority = 2
    due_date: DueDate | None = None


class TaskUpdate(InputModel):
    title: Title | None = None
    category_id: CategoryId | None = None
    description: Description | None = None
    priority: Priority | None = None
    due_date: DueDate | None = None

    @model_validator(mode="after")
    def check_fields(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        # только срок можно убрать целиком, передав null
        for name in self.model_fields_set - {"due_date"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class TaskStatusUpdate(InputModel):
    status: TaskStatus
    spent_minutes: Minutes | None = None

    @model_validator(mode="after")
    def check_status(self):
        if self.status == "pending" and self.spent_minutes is not None:
            raise ValueError("spent_minutes requires completed status")
        return self


class TaskView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    category_id: int
    status: TaskStatus
    priority: int
    due_date: date | None
    spent_minutes: int | None


class TaskPage(BaseModel):
    items: list[TaskView]
    total: int
    limit: int
    offset: int


class Estimate(BaseModel):
    minutes: int | None
    samples: int
    basis: Literal["category_and_priority", "personal_history", "insufficient"]
