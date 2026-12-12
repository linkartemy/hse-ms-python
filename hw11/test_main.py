import fakeredis
import pytest
from fastapi.testclient import TestClient

from main import (
    AuthRepository,
    Cache,
    StudentRepository,
    app,
    get_auth,
    get_cache,
    get_repo,
)

CSV = """Фамилия,Имя,Факультет,Курс,Оценка
Ли,Иван,АВТФ,Теор. Механика,52
Ким,Петр,ФПМИ,Мат. Анализ,28
Джонс,Андрей,РЭФ,Мат. Анализ,4
"""

NEW = {
    "last_name": "Смит",
    "first_name": "Федор",
    "faculty": "ФТФ",
    "course": "Физика",
    "grade": 75,
}

USER = {"username": "ivan", "password": "secret1"}


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "students.csv"
    path.write_text(CSV, encoding="utf-8")
    # отдельная база во временной папке, чтобы не трогать students.db
    repo = StudentRepository(f"sqlite:///{tmp_path / 'test.db'}")
    repo.load_csv(path)
    return repo


@pytest.fixture
def client(tmp_path, repo):
    auth = AuthRepository(f"sqlite:///{tmp_path / 'test.db'}")
    # вместо настоящего redis - fakeredis, чтобы тестам ничего не нужно
    # было поднимать
    cache = Cache(fakeredis.FakeRedis(decode_responses=True))
    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_auth] = lambda: auth
    app.dependency_overrides[get_cache] = lambda: cache
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(client, user=USER, read_only=False):
    # регистрируем и сразу входим, возвращаем заголовок с токеном
    client.post("/auth/register", json={**user, "read_only": read_only})
    r = client.post("/auth/login", json=user)
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# 1. POST /auth/register

def test_register_ok(client):
    r = client.post("/auth/register", json=USER)
    assert r.status_code == 201
    assert r.json() == {"id": 1, "username": "ivan", "read_only": False}
    # пароль и его хеш наружу не отдаются
    assert "password" not in r.text
    assert "secret1" not in r.text


def test_register_duplicate(client):
    assert client.post("/auth/register", json=USER).status_code == 201
    r = client.post("/auth/register", json=USER)
    assert r.status_code == 409
    # пробелы по краям логина срезаются, так что это тот же пользователь
    same = {"username": "  ivan ", "password": "other12"}
    assert client.post("/auth/register", json=same).status_code == 409


def test_register_invalid(client):
    bad = [
        {"username": "iv", "password": "secret1"},
        {"username": "ivan", "password": "12345"},
        {"username": "x" * 51, "password": "secret1"},
        {"username": "ivan"},
        {},
    ]
    for data in bad:
        assert client.post("/auth/register", json=data).status_code == 422


# 2. POST /auth/login

def test_login_ok(client):
    client.post("/auth/register", json=USER)
    first = client.post("/auth/login", json=USER)
    assert first.status_code == 200
    assert first.json()["token_type"] == "bearer"
    # при каждом входе выдается новый токен
    second = client.post("/auth/login", json=USER)
    assert first.json()["access_token"] != second.json()["access_token"]


def test_login_wrong(client):
    client.post("/auth/register", json=USER)
    wrong = {"username": "ivan", "password": "secret2"}
    assert client.post("/auth/login", json=wrong).status_code == 401
    nobody = {"username": "petr", "password": "secret1"}
    assert client.post("/auth/login", json=nobody).status_code == 401
    # пароль берется как есть, с пробелом это уже другой пароль
    spaced = {"username": "ivan", "password": " secret1"}
    assert client.post("/auth/login", json=spaced).status_code == 401


# 3. POST /auth/logout

def test_logout_ok(client):
    headers = login(client)
    assert client.get("/students/", headers=headers).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 204
    # после выхода старый токен больше не работает
    assert client.get("/students/", headers=headers).status_code == 401


def test_logout_only_current_session(client):
    # два входа - две сессии, выход закрывает только свою
    first = login(client)
    second = login(client)
    assert client.post("/auth/logout", headers=first).status_code == 204
    assert client.get("/students/", headers=second).status_code == 200


def test_logout_errors(client):
    assert client.post("/auth/logout").status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.post("/auth/logout", headers=bad).status_code == 401

    headers = login(client)
    client.post("/auth/logout", headers=headers)
    # второй раз тем же токеном уже нельзя
    assert client.post("/auth/logout", headers=headers).status_code == 401


# 4. GET /students/

def test_list_students_ok(client):
    headers = login(client)
    r = client.get("/students/", headers=headers)
    assert r.status_code == 200
    assert [s["id"] for s in r.json()] == [1, 2, 3]

    math = client.get(
        "/students/", params={"course": "Мат. Анализ"}, headers=headers
    )
    assert [s["last_name"] for s in math.json()] == ["Ким", "Джонс"]
    none = client.get(
        "/students/", params={"faculty": "Нет такого"}, headers=headers
    )
    assert none.json() == []


def test_list_students_needs_token(client):
    assert client.get("/students/").status_code == 401
    r = client.get("/students/", headers={"Authorization": "Bearer xxx"})
    assert r.status_code == 401
    # в ответе только текст ошибки, без данных
    assert r.json() == {"detail": "Токен неверный или сессия завершена"}


# 5. POST /students/

def test_create_student_ok(client):
    headers = login(client)
    r = client.post("/students/", json=NEW, headers=headers)
    assert r.status_code == 201
    assert r.json() == {"id": 4, **NEW}
    # запись правда появилась
    r = client.get("/students/4", headers=headers)
    assert r.json()["last_name"] == "Смит"


def test_create_student_invalid(client):
    headers = login(client)
    bad = [
        {**NEW, "grade": 101},
        {**NEW, "grade": -1},
        {**NEW, "grade": "75"},
        {**NEW, "last_name": "   "},
        {k: v for k, v in NEW.items() if k != "course"},
    ]
    for data in bad:
        r = client.post("/students/", json=data, headers=headers)
        assert r.status_code == 422
    # ничего лишнего не добавилось
    assert len(client.get("/students/", headers=headers).json()) == 3


def test_create_student_forbidden(client):
    assert client.post("/students/", json=NEW).status_code == 401
    reader = login(client, read_only=True)
    r = client.post("/students/", json=NEW, headers=reader)
    assert r.status_code == 403
    assert len(client.get("/students/", headers=reader).json()) == 3
