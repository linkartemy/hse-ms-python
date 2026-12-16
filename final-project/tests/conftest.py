import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("functional") / "todo.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", db_url)
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT,
            check=True,
        )
        from app.main import app

        with TestClient(app) as test_client:
            yield test_client


@pytest.fixture(scope="module")
def make_user(client):
    def make(login, password="course-test-password"):
        response = client.post(
            "/auth/register",
            json={
                "login": login,
                "password": password,
                "first_name": "Test",
                "last_name": "User",
            },
        )
        assert response.status_code == 201, response.text
        assert set(response.json()) == {
            "id",
            "login",
            "first_name",
            "last_name",
        }
        response = client.post(
            "/auth/login", json={"login": login, "password": password}
        )
        assert response.status_code == 200, response.text
        tokens = response.json()
        return {"Authorization": f"Bearer {tokens['access_token']}"}, tokens

    return make


@pytest.fixture
def make_category(client):
    def make(headers, name):
        response = client.post(
            "/categories", headers=headers, json={"name": name}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    return make


@pytest.fixture
def make_task(client):
    def make(headers, category, title="Homework", **fields):
        response = client.post(
            "/tasks",
            headers=headers,
            json={"category_id": category, "title": title, **fields},
        )
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "pending"
        return response.json()["id"]

    return make
