from concurrent.futures import ThreadPoolExecutor

import pytest


def test_private_endpoints_require_bearer_token(client):
    for path in ("/tasks", "/categories"):
        response = client.get(path)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_registration_and_invalid_password(client, make_user):
    make_user("unique")
    invalid = {
        "login": "UNIQUE",
        "first_name": "A",
        "last_name": "B",
        "password": "p4X9",
    }
    response = client.post("/auth/register", json=invalid)
    assert response.status_code == 422
    assert "p4X9" not in response.text
    invalid["password"] = " " * 8
    assert client.post("/auth/register", json=invalid).status_code == 422
    invalid["password"] = "valid-password"
    assert client.post("/auth/register", json=invalid).status_code == 409
    invalid["login"] = "anything' OR 1=1"
    assert client.post("/auth/register", json=invalid).status_code == 422


@pytest.mark.parametrize("login", ["unknown", "bad-password"])
def test_login_rejects_bad_credentials(client, make_user, login):
    if login == "bad-password":
        make_user(login)
    response = client.post(
        "/auth/login", json={"login": login, "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_rotation_and_logout(client, make_user):
    headers, issued = make_user("rotation")
    body = {"refresh_token": issued["refresh_token"]}
    response = client.post("/auth/refresh", json=body)
    assert response.status_code == 200
    updated = response.json()

    assert client.post("/auth/refresh", json=body).status_code == 401
    assert client.get("/tasks", headers=headers).status_code == 401
    headers = {"Authorization": f"Bearer {updated['access_token']}"}
    assert client.get("/tasks", headers=headers).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/tasks", headers=headers).status_code == 401
    assert (
        client.post(
            "/auth/refresh", json={"refresh_token": updated["refresh_token"]}
        ).status_code
        == 401
    )


def test_concurrent_refresh_consumes_token_once(client, make_user):
    _, tokens = make_user("concurrent")
    body = {"refresh_token": tokens["refresh_token"]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(client.post, "/auth/refresh", json=body)
            for _ in range(2)
        ]
    assert sorted(result.result().status_code for result in futures) == [
        200,
        401,
    ]


def test_password_change_revokes_sessions(client, make_user):
    headers, first = make_user("password-change")
    current = "course-test-password"
    new = "updated-course-password"
    login = {"login": "password-change", "password": current}
    second = client.post("/auth/login", json=login).json()

    response = client.put(
        "/auth/password",
        headers=headers,
        json={"current_password": "wrong-password", "new_password": new},
    )
    assert response.status_code == 401
    response = client.put(
        "/auth/password",
        headers=headers,
        json={"current_password": current, "new_password": current},
    )
    assert response.status_code == 422
    response = client.put(
        "/auth/password",
        headers=headers,
        json={"current_password": current, "new_password": new},
    )
    assert response.status_code == 204
    for tokens in (first, second):
        assert (
            client.get(
                "/tasks",
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/auth/refresh",
                json={"refresh_token": tokens["refresh_token"]},
            ).status_code
            == 401
        )

    assert client.post("/auth/login", json=login).status_code == 401
    assert (
        client.post("/auth/login", json={**login, "password": new}).status_code
        == 200
    )


def test_refresh_after_access_expires(client, make_user, monkeypatch):
    from app.core import security

    issued_at = security.now()
    monkeypatch.setattr(security, "now", lambda: issued_at)
    headers, tokens = make_user("refresh-after-expiry")

    monkeypatch.setattr(
        security, "now", lambda: issued_at + security.ACCESS_SECONDS
    )
    assert client.get("/tasks", headers=headers).status_code == 401

    response = client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert response.status_code == 200
    access = response.json()["access_token"]
    updated_headers = {"Authorization": f"Bearer {access}"}
    assert client.get("/tasks", headers=updated_headers).status_code == 200


def test_token_expiry(client, make_user, monkeypatch):
    from app.core import security

    headers, tokens = make_user("expiry")
    now = security.now()
    monkeypatch.setattr(security, "now", lambda: now + security.ACCESS_SECONDS)
    assert client.get("/tasks", headers=headers).status_code == 401
    monkeypatch.setattr(
        security, "now", lambda: now + security.REFRESH_SECONDS
    )
    assert (
        client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )
