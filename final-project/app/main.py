from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm.exc import StaleDataError

from app.api import auth, categories, tasks
from app.db.session import engine


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await engine.dispose()


app = FastAPI(title="todo API", version="1.0.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(categories.router)
app.include_router(tasks.router)


@app.exception_handler(StaleDataError)
async def edit_conflict(_request: Request, _exc: StaleDataError):
    # между чтением и update запись могли удалить в другом запросе
    return JSONResponse(
        status_code=409, content={"detail": "Record changed during update"}
    )


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError):
    # убираем значения полей из ошибки, чтобы не показать пароль или токен
    errors = [
        {key: error[key] for key in ("loc", "msg", "type")}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})
