# Checks that each user only ever sees and changes their own tasks.
# No AI here: we call the same functions the MCP server uses, as two different users.
#
# "me" is the user the functions run as. "other" owns tasks that "me" must not reach,
# even by guessing their ids. A task that belongs to someone else should look
# exactly like a task that doesn't exist.
#
# Run with: uv run pytest tests/test_user_isolation.py -v

import uuid

import pytest
from sqlalchemy import text

from sql_agent import tasks
from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, setup


@pytest.fixture(scope="module")
def app_engine():
    setup(TEST_DB_NAME)
    engine = get_engine(TEST_DB_NAME)  # the limited user, same as the app
    yield engine
    engine.dispose()


def new_user(engine):
    # Random emails, because this database isn't reset between runs
    with engine.begin() as conn:
        return conn.execute(
            text("INSERT INTO users (email) VALUES (:email) RETURNING id"),
            {"email": f"isolation-{uuid.uuid4()}@example.com"},
        ).scalar()


@pytest.fixture
def me(app_engine):
    return new_user(app_engine)


@pytest.fixture
def other(app_engine):
    return new_user(app_engine)


def task_id_from(result):
    # "Added: id=7 | title=..." -> 7
    return int(result.split("id=")[1].split(" ")[0])


def get_row(engine, task_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM daily_tasks WHERE id = :id"), {"id": task_id}
        ).mappings().first()


def test_new_task_belongs_to_whoever_added_it(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "My task"))
    assert get_row(app_engine, task_id)["user_id"] == me


def test_list_shows_only_my_tasks(app_engine, me, other):
    tasks.add_task(app_engine, me, "Mine")
    tasks.add_task(app_engine, other, "Not mine")

    result = tasks.list_tasks(app_engine, me)
    assert "Mine" in result
    assert "Not mine" not in result


def test_deleted_list_shows_only_my_tasks(app_engine, me, other):
    their_id = task_id_from(tasks.add_task(app_engine, other, "Their deleted task"))
    tasks.delete_task(app_engine, other, their_id)

    assert "Their deleted task" not in tasks.list_tasks(app_engine, me, deleted=True)


def test_cannot_update_their_task(app_engine, me, other):
    their_id = task_id_from(tasks.add_task(app_engine, other, "Their task"))

    result = tasks.update_task(app_engine, me, their_id, status="completed")

    # Same answer as for an id that doesn't exist, and nothing changed
    assert result == f"Error: there is no task with id {their_id}."
    assert get_row(app_engine, their_id)["status"] == "pending"


def test_cannot_delete_their_task(app_engine, me, other):
    their_id = task_id_from(tasks.add_task(app_engine, other, "Their task"))

    result = tasks.delete_task(app_engine, me, their_id)

    assert result == f"Error: there is no task with id {their_id}."
    assert get_row(app_engine, their_id)["deleted_at"] is None


def test_cannot_restore_their_task(app_engine, me, other):
    their_id = task_id_from(tasks.add_task(app_engine, other, "Their task"))
    tasks.delete_task(app_engine, other, their_id)

    result = tasks.restore_task(app_engine, me, their_id)

    assert result == f"Error: there is no deleted task with id {their_id}."
    assert get_row(app_engine, their_id)["deleted_at"] is not None


def test_cannot_see_their_history(app_engine, me, other):
    their_id = task_id_from(tasks.add_task(app_engine, other, "Their secret task"))

    result = tasks.task_history(app_engine, me, their_id)

    assert result == f"Error: there is no history for task id {their_id}."
    assert "Their secret task" not in result


def test_summary_counts_only_my_tasks(app_engine, me, other):
    tasks.add_task(app_engine, me, "Mine", status="completed")
    tasks.add_task(app_engine, other, "Not mine", status="pending")
    tasks.add_task(app_engine, other, "Not mine either", status="pending")

    assert tasks.count_by_status(app_engine, me) == "completed: 1"
