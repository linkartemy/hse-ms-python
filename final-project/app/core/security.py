import hashlib
from secrets import token_urlsafe
from time import time

from pwdlib import PasswordHash
from starlette.concurrency import run_in_threadpool

from app.models import Session
from app.schemas.auth import Tokens

ACCESS_SECONDS = 30 * 60
REFRESH_SECONDS = 14 * 24 * 60 * 60
password_hash = PasswordHash.recommended()
DUMMY_HASH = password_hash.hash("unused-dummy-password")


def now() -> int:
    return int(time())


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def hash_password(password: str) -> str:
    return await run_in_threadpool(password_hash.hash, password)


async def verify_password(password: str, stored_hash: str) -> bool:
    return await run_in_threadpool(password_hash.verify, password, stored_hash)


def new_session(user_id: int) -> tuple[Session, Tokens]:
    access, refresh = token_urlsafe(32), token_urlsafe(32)
    issued = now()
    session = Session(
        user_id=user_id,
        access_digest=digest(access),
        refresh_digest=digest(refresh),
        access_until=issued + ACCESS_SECONDS,
        refresh_until=issued + REFRESH_SECONDS,
    )
    tokens = Tokens(
        access_token=access,
        refresh_token=refresh,
        expires_in=ACCESS_SECONDS,
    )
    return session, tokens
