# Checks that the app's database user really is limited.
# These don't use the AI at all: they connect as the app user directly and
# try things it should and shouldn't be allowed to do.
#
# Run with: uv run pytest tests/test_db_permissions.py -v

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, setup


@pytest.fixture(scope="module")
def app_engine():
    # Make sure the test database and user are set up, then connect as the app user
    setup(TEST_DB_NAME)
    engine = get_engine(TEST_DB_NAME)
    yield engine
    engine.dispose()


def test_connects_as_limited_user(app_engine):
    with app_engine.connect() as conn:
        assert conn.execute(text("SHOW is_superuser")).scalar() == "off"


def test_can_work_with_task_rows(app_engine):
    with app_engine.connect() as conn:
        user_id = conn.execute(
            text("INSERT INTO users (email) VALUES ('permission.test@example.com') RETURNING id")
        ).scalar()
        task_id = conn.execute(
            text("INSERT INTO daily_tasks (title, user_id) VALUES ('permission test', :user_id) RETURNING id"),
            {"user_id": user_id},
        ).scalar()
        conn.execute(text("UPDATE daily_tasks SET status = 'completed' WHERE id = :id"), {"id": task_id})
        conn.execute(text("SELECT * FROM daily_tasks WHERE id = :id"), {"id": task_id})
        conn.execute(text("UPDATE daily_tasks SET deleted_at = NOW() WHERE id = :id"), {"id": task_id})
        conn.execute(text("SELECT * FROM task_history WHERE task_id = :id"), {"id": task_id})
        conn.rollback()  # undo everything, so the test leaves no trace


@pytest.mark.parametrize(
    "sql",
    [
        # Tasks can only be soft deleted, never really removed
        "DELETE FROM daily_tasks",
        # History is written by the trigger only, so the app can't change the past
        "INSERT INTO task_history (task_id, version, title, change_type) VALUES (1, 99, 'fake', 'created')",
        "UPDATE task_history SET title = 'changed'",
        "DELETE FROM task_history",
        # A task can't be moved to another user
        "UPDATE daily_tasks SET user_id = NULL",
        # Users can be added and linked to a login, but not removed or renamed
        "DELETE FROM users",
        "UPDATE users SET email = 'someone@else.com'",
        # No changes to the tables themselves
        "DROP TABLE daily_tasks",
        "DROP TABLE task_history",
        "DROP TABLE users",
        "TRUNCATE daily_tasks",
        "ALTER TABLE daily_tasks ADD COLUMN hacked TEXT",
        "CREATE TABLE notes (id INT)",
        "CREATE ROLE hacker",
    ],
)
def test_cannot_do_dangerous_things(app_engine, sql):
    # Postgres should refuse each of these with a "permission denied" style error
    with pytest.raises(ProgrammingError):
        with app_engine.begin() as conn:
            conn.execute(text(sql))
