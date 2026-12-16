from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.auth import ActiveSession
from app.db.session import DbSession
from app.models import Category
from app.schemas.tasks import MAX_ID, CategoryView, CategoryWrite

router = APIRouter(prefix="/categories", tags=["categories"])
CategoryPath = Annotated[int, Path(gt=0, le=MAX_ID)]


async def owned_category(
    db: DbSession, category_id: int, owner_id: int
) -> Category:
    category = await db.scalar(
        select(Category).where(
            Category.id == category_id, Category.user_id == owner_id
        )
    )
    if category is None:
        raise HTTPException(404, "Category not found")
    return category


async def save_category(db: DbSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Category name already exists") from exc


@router.post("", status_code=201, response_model=CategoryView)
async def create_category(
    data: CategoryWrite, db: DbSession, session: ActiveSession
):
    """Название должно быть уникальным в пределах одного аккаунта"""
    category = Category(name=data.name, user_id=session.user_id)
    db.add(category)
    await save_category(db)
    return category


@router.get("", response_model=list[CategoryView])
async def list_categories(db: DbSession, session: ActiveSession):
    """Список своих категорий по названию, в том числе пустых"""
    query = select(Category).where(Category.user_id == session.user_id)
    categories = await db.scalars(query.order_by(Category.name, Category.id))
    return categories.all()


@router.get("/{category_id}", response_model=CategoryView)
async def get_category(
    category_id: CategoryPath, db: DbSession, session: ActiveSession
):
    """Возвращает только категорию владельца токена"""
    return await owned_category(db, category_id, session.user_id)


@router.put("/{category_id}", response_model=CategoryView)
async def update_category(
    category_id: CategoryPath,
    data: CategoryWrite,
    db: DbSession,
    session: ActiveSession,
):
    """При переименовании категории ее задачи остаются на месте"""
    category = await owned_category(db, category_id, session.user_id)
    category.name = data.name
    await save_category(db)
    return category


@router.delete("/{category_id}", status_code=204)
async def delete_category(
    category_id: CategoryPath, db: DbSession, session: ActiveSession
):
    """Удалить можно только пустую категорию, иначе вернется 409"""
    category = await owned_category(db, category_id, session.user_id)
    await db.delete(category)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            409, "Move or delete category tasks first"
        ) from exc
    return Response(status_code=204)
