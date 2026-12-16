from math import ceil
from statistics import median

from sqlalchemy import select

from app.db.session import DbSession
from app.models import Category, Task
from app.schemas.tasks import Estimate

MIN_SAMPLES = 3
HISTORY_LIMIT = 30


async def estimate_duration(
    db: DbSession, owner_id: int, category_id: int, priority: int
) -> Estimate:
    history = (
        select(Task.spent_minutes)
        .join(Category)
        .where(
            Category.user_id == owner_id,
            Task.status == "completed",
            Task.spent_minutes.is_not(None),
        )
        .order_by(Task.id.desc())
        .limit(HISTORY_LIMIT)
    )
    similar_tasks = history.where(
        Task.category_id == category_id, Task.priority == priority
    )
    durations = (await db.scalars(similar_tasks)).all()
    basis = "category_and_priority"

    # если похожих задач мало, берем до 30 задач из личной истории
    if len(durations) < MIN_SAMPLES:
        durations = (await db.scalars(history)).all()
        basis = "personal_history"

    if len(durations) < MIN_SAMPLES:
        return Estimate(
            minutes=None, samples=len(durations), basis="insufficient"
        )
    return Estimate(
        minutes=ceil(median(durations)), samples=len(durations), basis=basis
    )
