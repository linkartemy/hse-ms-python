import pytest


@pytest.fixture(scope="module")
def validation_headers(make_user):
    headers, _ = make_user("validation")
    return headers


def test_categories_and_restricted_delete(
    client, make_user, make_category, make_task
):
    owner, _ = make_user("category-owner")
    stranger, _ = make_user("category-stranger")
    category = make_category(owner, "Work")
    other = make_category(owner, "Home")
    make_category(stranger, "Work")

    response = client.get("/categories", headers=owner)
    assert [item["id"] for item in response.json()] == [other, category]
    url = f"/categories/{category}"
    assert client.get(url, headers=owner).json()["name"] == "Work"
    assert client.get(url, headers=stranger).status_code == 404
    assert (
        client.put(url, headers=stranger, json={"name": "X"}).status_code
        == 404
    )
    assert client.delete(url, headers=stranger).status_code == 404
    assert (
        client.post(
            "/categories", headers=owner, json={"name": " Work "}
        ).status_code
        == 409
    )
    assert (
        client.put(url, headers=owner, json={"name": "Home"}).status_code
        == 409
    )
    response = client.put(url, headers=owner, json={"name": "Study"})
    assert response.status_code == 200
    assert response.json()["name"] == "Study"

    task = make_task(owner, category)
    assert client.delete(url, headers=owner).status_code == 409
    assert client.delete(f"/tasks/{task}", headers=owner).status_code == 204
    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404


def test_task_crud_status_and_owner(
    client, make_user, make_category, make_task
):
    owner, _ = make_user("task-owner")
    stranger, _ = make_user("task-stranger")
    first = make_category(owner, "Work")
    second = make_category(owner, "Other")
    foreign = make_category(stranger, "Private")
    task = make_task(owner, first, due_date="2027-01-01")
    url = f"/tasks/{task}"
    response = client.patch(
        url, headers=owner, json={"category_id": second, "due_date": None}
    )
    assert response.status_code == 200
    assert response.json()["category_id"] == second
    assert response.json()["due_date"] is None
    assert response.json()["title"] == "Homework"
    assert (
        client.patch(
            url, headers=owner, json={"category_id": foreign}
        ).status_code
        == 404
    )
    assert client.get(url, headers=stranger).status_code == 404
    assert (
        client.patch(
            url, headers=stranger, json={"title": "Changed"}
        ).status_code
        == 404
    )
    assert (
        client.put(
            url + "/status", headers=stranger, json={"status": "completed"}
        ).status_code
        == 404
    )
    assert client.delete(url, headers=stranger).status_code == 404
    assert (
        client.post(
            "/tasks",
            headers=stranger,
            json={"category_id": first, "title": "No"},
        ).status_code
        == 404
    )

    status = url + "/status"
    response = client.put(
        status,
        headers=owner,
        json={"status": "completed", "spent_minutes": 70},
    )
    assert response.status_code == 200
    assert response.json()["spent_minutes"] == 70
    response = client.put(status, headers=owner, json={"status": "completed"})
    assert response.json()["spent_minutes"] == 70
    response = client.put(status, headers=owner, json={"status": "pending"})
    assert response.json()["spent_minutes"] is None
    assert client.get(url, headers=owner).json()["status"] == "pending"
    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404


def test_delete_during_edit(
    client, make_user, make_category, make_task, monkeypatch
):
    from sqlalchemy import delete

    from app.api import tasks
    from app.db.session import SessionFactory
    from app.models import Task

    headers, _ = make_user("two-tabs")
    category = make_category(headers, "Work")
    task = make_task(headers, category)
    url = f"/tasks/{task}"
    save = tasks.save_task

    async def delete_before_save(db):
        # во второй вкладке успели удалить задачу после чтения в первой
        async with SessionFactory() as other:
            await other.execute(delete(Task).where(Task.id == task))
            await other.commit()
        await save(db)

    monkeypatch.setattr(tasks, "save_task", delete_before_save)
    response = client.patch(url, headers=headers, json={"title": "Changed"})
    assert response.status_code == 409
    assert client.get(url, headers=headers).status_code == 404


def test_filter_sort_pagination(client, make_user, make_category, make_task):
    owner, _ = make_user("filter-owner")
    stranger, _ = make_user("filter-stranger")
    a = make_category(owner, "A")
    b = make_category(owner, "B")
    urgent = make_task(owner, a, "Urgent", due_date="2027-01-02", priority=3)
    soon = make_task(owner, a, "Soon", due_date="2027-01-01", priority=1)
    no_date = make_task(owner, b, "No deadline", priority=3)
    make_task(stranger, make_category(stranger, "A"))
    response = client.put(
        f"/tasks/{soon}/status", headers=owner, json={"status": "completed"}
    )
    assert response.status_code == 200

    def listed(**params):
        response = client.get("/tasks", headers=owner, params=params)
        assert response.status_code == 200
        page = response.json()
        return [item["id"] for item in page["items"]], page["total"]

    assert listed() == ([urgent, no_date, soon], 3)
    assert listed(sort="due_date") == ([soon, urgent, no_date], 3)
    assert listed(sort="due_date", limit=1, offset=1) == ([urgent], 3)
    assert listed(status="completed", category_id=a) == ([soon], 1)
    assert listed(status="completed", category_id=b) == ([], 0)
    assert listed(offset=20) == ([], 3)


def test_sort_before_pagination(client, make_user, make_category, make_task):
    headers, _ = make_user("sort-owner")
    work = make_category(headers, "Work")
    home = make_category(headers, "Home")
    done = make_task(headers, home, priority=3)
    first = make_task(headers, work)
    second = make_task(headers, work)
    last = make_task(headers, home, priority=1)
    response = client.put(
        f"/tasks/{done}/status", headers=headers, json={"status": "completed"}
    )
    assert response.status_code == 200

    def page(sort, offset=0):
        response = client.get(
            "/tasks",
            headers=headers,
            params={"sort": sort, "limit": 2, "offset": offset},
        )
        assert response.status_code == 200
        assert response.json()["total"] == 4
        return [task["id"] for task in response.json()["items"]]

    assert page("category") == [done, last]
    assert page("category", 2) == [first, second]
    assert page("status") == [first, second]
    assert page("status", 2) == [last, done]


def test_edit_task_and_check_saved_fields(
    client, make_user, make_category, make_task
):
    headers, _ = make_user("edit-owner")
    category = make_category(headers, "Study")
    task = make_task(headers, category)
    url = f"/tasks/{task}"
    changes = {
        "title": "Сдать проект",
        "description": "Ссылка на GitHub",
        "due_date": "2028-02-29",
        "priority": 3,
    }
    assert client.patch(url, headers=headers, json=changes).status_code == 200
    for fields in ({}, {"due_date": "2027-02-29"}, {"due_date": 0}):
        response = client.patch(url, headers=headers, json=fields)
        assert response.status_code == 422
    stored = client.get(url, headers=headers).json()
    assert stored == {
        **changes,
        "id": task,
        "category_id": category,
        "status": "pending",
        "spent_minutes": None,
    }


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/categories", {"name": "  "}),
        ("POST", "/tasks", {"title": " ", "category_id": 1}),
        ("POST", "/tasks", {"title": "A", "priority": 4, "category_id": 1}),
        ("POST", "/tasks", {"title": "A", "due_date": "0", "category_id": 1}),
        ("POST", "/tasks", {"title": "A", "due_date": 0, "category_id": 1}),
        (
            "POST",
            "/tasks",
            {"title": "A", "due_date": "bad", "category_id": 1},
        ),
        ("PATCH", "/tasks/1", {"title": None}),
        ("PUT", "/tasks/1/status", {"status": "pending", "spent_minutes": 20}),
        (
            "PUT",
            "/tasks/1/status",
            {"status": "completed", "spent_minutes": 0},
        ),
        ("GET", "/tasks?limit=101", None),
        ("GET", "/tasks?limit=0", None),
        ("GET", "/tasks?offset=-1", None),
        ("GET", "/tasks?status=unknown", None),
        ("GET", "/tasks?sort=title", None),
        ("GET", "/tasks/-1", None),
    ],
)
def test_invalid_inputs(client, validation_headers, method, path, body):
    response = client.request(
        method, path, headers=validation_headers, json=body
    )
    assert response.status_code == 422


def test_estimate_uses_only_personal_history(
    client, make_user, make_category, make_task
):
    owner, _ = make_user("estimate-owner")
    stranger, _ = make_user("estimate-stranger")
    category = make_category(owner, "Study")
    other = make_category(owner, "Work")
    foreign = make_category(stranger, "Study")

    def estimate(category_id):
        response = client.get(
            "/tasks/estimate",
            headers=owner,
            params={"category_id": category_id, "priority": 2},
        )
        assert response.status_code == 200
        return response.json()

    assert estimate(category) == {
        "minutes": None,
        "samples": 0,
        "basis": "insufficient",
    }
    for headers, target, spent in (
        (stranger, foreign, 200),
        (owner, category, 20),
        (owner, category, 35),
        (owner, category, 120),
    ):
        task = make_task(headers, target)
        response = client.put(
            f"/tasks/{task}/status",
            headers=headers,
            json={"status": "completed", "spent_minutes": spent},
        )
        assert response.status_code == 200

    assert estimate(category) == {
        "minutes": 35,
        "samples": 3,
        "basis": "category_and_priority",
    }
    assert estimate(other) == {
        "minutes": 35,
        "samples": 3,
        "basis": "personal_history",
    }
    assert (
        client.get(
            "/tasks/estimate",
            headers=stranger,
            params={"category_id": category, "priority": 2},
        ).status_code
        == 404
    )


def test_deleted_resource_ids_are_not_reused(
    client, make_user, make_category, make_task
):
    owner, _ = make_user("deleted-id-owner")
    stranger, _ = make_user("deleted-id-stranger")
    old_category = make_category(owner, "Old")
    old_task = make_task(owner, old_category)
    assert (
        client.delete(f"/tasks/{old_task}", headers=owner).status_code == 204
    )
    assert (
        client.delete(f"/categories/{old_category}", headers=owner).status_code
        == 204
    )

    category = make_category(stranger, "New")
    task = make_task(stranger, category)
    assert category > old_category
    assert task > old_task


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/tasks/9223372036854775808", None),
        ("GET", "/categories/9223372036854775808", None),
        ("GET", "/tasks?category_id=9223372036854775808", None),
        ("POST", "/tasks", {"title": "A", "category_id": 9223372036854775808}),
    ],
)
def test_ids_that_do_not_fit_in_sqlite_return_422(
    client, validation_headers, method, path, body
):
    response = client.request(
        method, path, headers=validation_headers, json=body
    )
    assert response.status_code == 422
