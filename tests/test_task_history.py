# Checks that the history trigger records every change, SCD Type 2 style.
# No AI here: we change a task directly as the app's limited user,
# then read task_history to see what the trigger wrote.
#
# Run with: uv run pytest tests/test_task_history.py -v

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


def get_history(engine, task_id):
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM task_history WHERE task_id = :id ORDER BY version"),
            {"id": task_id},
        ).mappings()
        return [dict(row) for row in rows]


def test_every_change_adds_a_version(app_engine):
    # Go through a task's whole life using the same functions the MCP server uses
    result = tasks.add_task(app_engine, "History test task")
    task_id = int(result.split("id=")[1].split(" ")[0])

    tasks.update_task(app_engine, task_id, status="completed")
    tasks.delete_task(app_engine, task_id)
    tasks.restore_task(app_engine, task_id)

    history = get_history(app_engine, task_id)

    changes = [row["change_type"] for row in history]
    assert changes == ["created", "updated", "deleted", "restored"]
    assert [row["version"] for row in history] == [1, 2, 3, 4]

    # Each version holds a full copy of the task at that time
    assert history[0]["status"] == "pending"
    assert history[1]["status"] == "completed"
    assert history[2]["deleted_at"] is not None
    assert history[3]["deleted_at"] is None


def test_only_the_newest_version_is_current(app_engine):
    result = tasks.add_task(app_engine, "Current version test")
    task_id = int(result.split("id=")[1].split(" ")[0])
    tasks.update_task(app_engine, task_id, title="Current version test (renamed)")

    old, new = get_history(app_engine, task_id)

    # The old version was closed when the new one started
    assert old["is_current"] is False
    assert old["valid_to"] is not None
    assert new["is_current"] is True
    assert new["valid_to"] is None


def test_update_that_changes_nothing_adds_no_version(app_engine):
    result = tasks.add_task(app_engine, "No change test", status="pending")
    task_id = int(result.split("id=")[1].split(" ")[0])

    # Setting the status to what it already is shouldn't create a new version
    tasks.update_task(app_engine, task_id, status="pending")

    assert len(get_history(app_engine, task_id)) == 1


def test_deleted_task_is_hidden_but_kept(app_engine):
    result = tasks.add_task(app_engine, "Hidden test task")
    task_id = int(result.split("id=")[1].split(" ")[0])
    tasks.delete_task(app_engine, task_id)

    # Not in the normal list...
    assert "Hidden test task" not in tasks.list_tasks(app_engine, search="Hidden test task")
    # ...but still in the deleted list, so it can be restored
    assert "Hidden test task" in tasks.list_tasks(app_engine, search="Hidden test task", deleted=True)
