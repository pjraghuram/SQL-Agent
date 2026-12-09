# Checks the users table and how tasks are linked to users.
# No AI here: we connect to the test database directly.
# Every test undoes its changes (rollback), so nothing is left behind.
#
# Run with: uv run pytest tests/test_users.py -v

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, assign_unowned_tasks, setup


@pytest.fixture(scope="module")
def app_engine():
    setup(TEST_DB_NAME)
    engine = get_engine(TEST_DB_NAME)  # the limited user, same as the app
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def admin_engine():
    setup(TEST_DB_NAME)
    engine = get_engine(TEST_DB_NAME, admin=True)  # the admin, same as setup_db.py
    yield engine
    engine.dispose()


def test_app_can_add_a_user_and_link_their_login(app_engine):
    # What the app will do at someone's first login
    with app_engine.connect() as conn:
        user_id = conn.execute(
            text("INSERT INTO users (email) VALUES ('new.user@example.com') RETURNING id")
        ).scalar()
        conn.execute(
            text("UPDATE users SET cognito_sub = 'abc-123' WHERE id = :id"), {"id": user_id}
        )
        conn.rollback()


def test_email_must_be_unique(app_engine):
    with pytest.raises(IntegrityError):
        with app_engine.begin() as conn:
            conn.execute(text("INSERT INTO users (email) VALUES ('twice@example.com')"))
            conn.execute(text("INSERT INTO users (email) VALUES ('twice@example.com')"))


def test_email_must_be_lowercase(app_engine):
    # Stops Twice@example.com and twice@example.com from becoming two accounts
    with pytest.raises(IntegrityError):
        with app_engine.begin() as conn:
            conn.execute(text("INSERT INTO users (email) VALUES ('Upper@Example.com')"))


def test_task_must_belong_to_a_real_user(app_engine):
    with pytest.raises(IntegrityError):
        with app_engine.begin() as conn:
            conn.execute(text("INSERT INTO daily_tasks (title, user_id) VALUES ('orphan', -1)"))


def test_task_must_have_an_owner(app_engine):
    with pytest.raises(IntegrityError):
        with app_engine.begin() as conn:
            conn.execute(text("INSERT INTO daily_tasks (title) VALUES ('no owner')"))


def test_unowned_tasks_go_to_the_owner(admin_engine):
    with admin_engine.connect() as conn:
        # Pretend this is a database from before users existed, where user_id could be empty.
        # It's all rolled back at the end, so the real rule comes back.
        conn.execute(text("ALTER TABLE daily_tasks ALTER COLUMN user_id DROP NOT NULL"))
        task_id = conn.execute(
            text("INSERT INTO daily_tasks (title) VALUES ('old task') RETURNING id")
        ).scalar()

        # The email is cleaned up (spaces, capitals) the same way logins will be
        assign_unowned_tasks(conn, "  Owner@Example.com ")

        owner = conn.execute(
            text("""
                SELECT users.email FROM daily_tasks
                JOIN users ON users.id = daily_tasks.user_id
                WHERE daily_tasks.id = :id
            """),
            {"id": task_id},
        ).scalar()
        assert owner == "owner@example.com"

        # Giving a task an owner isn't a change to the task, so history has no new version
        versions = conn.execute(
            text("SELECT COUNT(*) FROM task_history WHERE task_id = :id"), {"id": task_id}
        ).scalar()
        assert versions == 1

        conn.rollback()


def test_assigning_owner_twice_is_safe(admin_engine):
    # Running setup_db.py again must not create a second owner or fail
    with admin_engine.connect() as conn:
        assign_unowned_tasks(conn, "owner@example.com")
        assign_unowned_tasks(conn, "owner@example.com")
        count = conn.execute(
            text("SELECT COUNT(*) FROM users WHERE email = 'owner@example.com'")
        ).scalar()
        assert count == 1
        conn.rollback()
