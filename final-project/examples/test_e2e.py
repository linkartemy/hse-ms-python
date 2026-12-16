import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def live_server(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    path = os.pathsep.join(
        (str(Path(sys.executable).parent), os.environ["PATH"])
    )
    env = {
        "PATH": path,
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path / 'e2e.db'}",
    }
    log = tmp_path / "server.log"
    with log.open("w") as output:
        server = subprocess.Popen(
            ["sh", "start.sh"],
            cwd=ROOT,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx2.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False
            ) as client:
                for _ in range(150):
                    if server.poll() is not None:
                        break
                    try:
                        if client.get("/openapi.json").status_code == 200:
                            break
                    except httpx2.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    raise AssertionError(log.read_text())
                assert server.poll() is None, log.read_text()
                yield client
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


def register_and_login(client, credentials):
    response = client.post(
        "/auth/register",
        json={**credentials, "first_name": "Test", "last_name": "User"},
    )
    assert response.status_code == 201
    response = client.post("/auth/login", json=credentials)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_register_create_complete_and_recover_after_restart(tmp_path):
    credentials = {"login": "student", "password": "example-password"}
    with live_server(tmp_path) as client:
        headers = register_and_login(client, credentials)

        response = client.post(
            "/categories", headers=headers, json={"name": "University"}
        )
        assert response.status_code == 201
        category_id = response.json()["id"]

        response = client.post(
            "/tasks",
            headers=headers,
            json={
                "title": "Submit Python project",
                "category_id": category_id,
            },
        )
        assert response.status_code == 201
        task_id = response.json()["id"]
        assert response.json()["status"] == "pending"

        response = client.put(
            f"/tasks/{task_id}/status",
            headers=headers,
            json={"status": "completed", "spent_minutes": 45},
        )
        assert response.status_code == 200

    # при перезапуске тот же скрипт повторно проверяет миграции
    with live_server(tmp_path) as client:
        response = client.get(
            "/tasks", headers=headers, params={"status": "completed"}
        )
        assert response.status_code == 200
        assert response.json()["total"] == 1
        completed = response.json()["items"][0]
        assert completed["id"] == task_id
        assert completed["spent_minutes"] == 45


def test_change_password_and_return_to_tasks(tmp_path):
    credentials = {"login": "author", "password": "initial-password"}
    new_password = "updated-password"
    with live_server(tmp_path) as client:
        headers = register_and_login(client, credentials)
        category = client.post(
            "/categories", headers=headers, json={"name": "Study"}
        )
        assert category.status_code == 201
        task = client.post(
            "/tasks",
            headers=headers,
            json={"category_id": category.json()["id"], "title": "Read"},
        )
        assert task.status_code == 201
        url = f"/tasks/{task.json()['id']}"

        response = client.put(
            "/auth/password",
            headers=headers,
            json={
                "current_password": credentials["password"],
                "new_password": new_password,
            },
        )
        assert response.status_code == 204
        assert client.get(url, headers=headers).status_code == 401
        assert client.post("/auth/login", json=credentials).status_code == 401

        response = client.post(
            "/auth/login", json={**credentials, "password": new_password}
        )
        assert response.status_code == 200
        headers = {
            "Authorization": f"Bearer {response.json()['access_token']}"
        }
        saved = client.get(url, headers=headers)
        assert saved.status_code == 200
        assert saved.json() == task.json()
