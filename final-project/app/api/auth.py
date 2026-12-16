from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.core import security
from app.db.session import DbSession
from app.models import Session, User
from app.schemas.auth import (
    Credentials,
    PasswordChange,
    Refresh,
    Registration,
    Tokens,
    UserView,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)


def unauthorized() -> HTTPException:
    return HTTPException(
        401,
        "Invalid credentials or token",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def current_session(
    db: DbSession,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer)
    ],
) -> Session:
    if credentials is None or len(credentials.credentials) > 128:
        raise unauthorized()
    session = await db.scalar(
        select(Session).where(
            Session.access_digest == security.digest(credentials.credentials),
            Session.access_until > security.now(),
        )
    )
    if session is None:
        raise unauthorized()
    return session


ActiveSession = Annotated[Session, Depends(current_session)]


@router.post("/register", status_code=201, response_model=UserView)
async def register(data: Registration, db: DbSession):
    """Логины с разным регистром букв считаются одинаковыми"""
    user = User(
        **data.model_dump(exclude={"password"}),
        password_hash=await security.hash_password(data.password),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Login already exists") from exc
    return user


@router.post("/login", response_model=Tokens)
async def login(data: Credentials, db: DbSession):
    """Каждый вход создает отдельный сеанс с парой токенов"""
    user = await db.scalar(select(User).where(User.login == data.login))
    stored_hash = user.password_hash if user else security.DUMMY_HASH
    if (
        not await security.verify_password(data.password, stored_hash)
        or not user
    ):
        raise unauthorized()

    # если пароль сменился после проверки, новый сеанс не выдаем
    confirmed = await db.scalar(
        update(User)
        .where(User.id == user.id, User.password_hash == stored_hash)
        .values(password_hash=stored_hash)
        .returning(User.id)
    )
    if confirmed is None:
        raise unauthorized()
    await db.execute(
        delete(Session).where(
            Session.user_id == user.id, Session.refresh_until <= security.now()
        )
    )
    session, tokens = security.new_session(user.id)
    db.add(session)
    await db.commit()
    return tokens


@router.post("/refresh", response_model=Tokens)
async def refresh(data: Refresh, db: DbSession):
    """Передайте refresh_token, чтобы получить новую пару. Старые токены
    перестанут работать
    """
    # удаляем старый токен и создаем новый сеанс в одной транзакции
    user_id = await db.scalar(
        delete(Session)
        .where(
            Session.refresh_digest == security.digest(data.refresh_token),
            Session.refresh_until > security.now(),
        )
        .returning(Session.user_id)
    )
    if user_id is None:
        raise unauthorized()
    session, tokens = security.new_session(user_id)
    db.add(session)
    await db.commit()
    return tokens


@router.post("/logout", status_code=204)
async def logout(db: DbSession, session: ActiveSession):
    """Выход завершает только текущий сеанс"""
    # обновление токена могло заменить сеанс после проверки
    await db.execute(
        delete(Session).where(Session.access_digest == session.access_digest)
    )
    await db.commit()
    return Response(status_code=204)


@router.put("/password", status_code=204)
async def change_password(
    data: PasswordChange, db: DbSession, session: ActiveSession
):
    """После смены пароля нужно заново войти на всех устройствах"""
    user = await db.get(User, session.user_id)
    if user is None:
        raise unauthorized()
    old_hash = user.password_hash
    if not await security.verify_password(data.current_password, old_hash):
        raise unauthorized()
    if data.current_password == data.new_password:
        raise HTTPException(422, "New password must be different")
    new_hash = await security.hash_password(data.new_password)
    changed = await db.scalar(
        update(User)
        .where(User.id == user.id, User.password_hash == old_hash)
        .values(password_hash=new_hash)
        .returning(User.id)
    )
    if changed is None:
        raise unauthorized()
    await db.execute(delete(Session).where(Session.user_id == user.id))
    await db.commit()
    return Response(status_code=204)
