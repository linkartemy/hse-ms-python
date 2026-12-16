from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.auth import ActiveSession
from app.api.categories import owned_category
from app.db.session import DbSession
from app.models import Category, Task
from app.schemas.tasks import (
    MAX_ID,
    Estimate,
    TaskPage,
    TaskStatus,
    TaskStatusUpdate,
    TaskUpdate,
    TaskView,
    TaskWrite,
)
from app.services.estimate import estimate_duration

router = APIRouter(prefix="/tasks", tags=["tasks"])
TaskPath = Annotated[int, Path(gt=0, le=MAX_ID)]
CategoryFilter = Annotated[int, Query(gt=0, le=MAX_ID)]
PriorityFilter = Annotated[int, Query(ge=1, le=3)]
Sort = Literal["priority", "due_date", "category", "status"]


def owned_tasks(owner_id: int):
    # владелец задачи определяется через категорию
    return select(Task).join(Category).where(Category.user_id == owner_id)


async def owned_task(db: DbSession, task_id: int, owner_id: int) -> Task:
    task = await db.scalar(owned_tasks(owner_id).where(Task.id == task_id))
    if task is None:
        raise HTTPException(404, "Task not found")
    return task


async def save_task(db: DbSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        # категорию могли удалить, пока сохранялась задача
        await db.rollback()
        raise HTTPException(409, "Task could not be saved") from exc


@router.post("", status_code=201, response_model=TaskView)
async def create_task(data: TaskWrite, db: DbSession, session: ActiveSession):
    """Новая задача всегда открыта и должна быть в своей категории"""
    await owned_category(db, data.category_id, session.user_id)
    task = Task(**data.model_dump(), status="pending", spent_minutes=None)
    db.add(task)
    await save_task(db)
    return task


@router.get("", response_model=TaskPage)
async def list_tasks(
    db: DbSession,
    session: ActiveSession,
    status: Annotated[
        TaskStatus | None, Query(description="Открытые или выполненные задачи")
    ] = None,
    category_id: Annotated[
        int | None, Query(gt=0, le=MAX_ID, description="Номер категории")
    ] = None,
    sort: Annotated[
        Sort,
        Query(
            description=(
                "priority - от высокого приоритета к низкому, "
                "due_date - по ближайшему сроку, задачи без срока в конце, "
                "category - по названию категории, "
                "status - сначала открытые задачи"
            )
        ),
    ] = "priority",
    limit: Annotated[
        int, Query(ge=1, le=100, description="Сколько задач показать за раз")
    ] = 20,
    offset: Annotated[
        int,
        Query(ge=0, le=2_147_483_647, description="Сколько задач пропустить"),
    ] = 0,
):
    """Список своих задач

    Фильтры можно сочетать. В total входит число задач по этим фильтрам
    на всех страницах
    """
    query = owned_tasks(session.user_id)
    if status is not None:
        query = query.where(Task.status == status)
    if category_id is not None:
        query = query.where(Task.category_id == category_id)

    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    by_due_date = Task.due_date.asc().nulls_last()
    by_priority = Task.priority.desc()
    order = {
        "priority": (by_priority, by_due_date),
        "due_date": (by_due_date, by_priority),
        "category": (Category.name, by_priority, by_due_date),
        "status": (Task.status == "completed", by_priority, by_due_date),
    }

    # при равенстве сортируем по id, чтобы порядок страниц был стабильным
    page = query.order_by(*order[sort], Task.id).offset(offset).limit(limit)
    tasks = await db.scalars(page)
    return {
        "items": tasks.all(),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/estimate", response_model=Estimate)
async def get_estimate(
    category_id: CategoryFilter,
    priority: PriorityFilter,
    db: DbSession,
    session: ActiveSession,
):
    """Для прогноза укажите время хотя бы у трех выполненных задач"""
    await owned_category(db, category_id, session.user_id)
    return await estimate_duration(db, session.user_id, category_id, priority)


@router.get("/{task_id}", response_model=TaskView)
async def get_task(task_id: TaskPath, db: DbSession, session: ActiveSession):
    """Чужая и несуществующая задачи дают одинаковый ответ 404"""
    return await owned_task(db, task_id, session.user_id)


@router.patch("/{task_id}", response_model=TaskView)
async def update_task(
    task_id: TaskPath, data: TaskUpdate, db: DbSession, session: ActiveSession
):
    """Меняются переданные поля. Чтобы убрать срок, передайте due_date: null"""
    task = await owned_task(db, task_id, session.user_id)
    changes = data.model_dump(exclude_unset=True)
    if "category_id" in changes:
        await owned_category(db, changes["category_id"], session.user_id)
    for name, value in changes.items():
        setattr(task, name, value)
    await save_task(db)
    return task


@router.put("/{task_id}/status", response_model=TaskView)
async def set_status(
    task_id: TaskPath,
    data: TaskStatusUpdate,
    db: DbSession,
    session: ActiveSession,
):
    """При выполнении можно указать время в минутах

    Если поле spent_minutes пропустить, прежнее время сохранится.
    Чтобы стереть время, передайте null или верните задачу в pending
    """
    task = await owned_task(db, task_id, session.user_id)
    task.status = data.status
    if data.status == "pending" or "spent_minutes" in data.model_fields_set:
        task.spent_minutes = data.spent_minutes
    await save_task(db)
    return task


@router.delete("/{task_id}", status_code=204)
async def delete_task(
    task_id: TaskPath, db: DbSession, session: ActiveSession
):
    task = await owned_task(db, task_id, session.user_id)
    await db.delete(task)
    await db.commit()
    return Response(status_code=204)
