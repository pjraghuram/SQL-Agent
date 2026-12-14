# Checks the users table and how tasks are linked to users.
# No AI here: we connect to the test database directly.
# Every test undoes its changes (rollback), so nothing is left behind.
#
# Run with: uv run pytest tests/test_users.py -v

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, assign_unowned_tasks, setup
from sql_agent.users import LoginError, get_or_create_user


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


# ---------- Logging in: get_or_create_user ----------
# These commit for real (like a real login would), so they use random emails and
# login ids, because this database isn't reset between runs.

def random_login():
    tag = uuid.uuid4().hex[:8]
    return f"sub-{tag}", f"login-{tag}@example.com"


def get_user(engine, user_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM users WHERE id = :id"), {"id": user_id}
        ).mappings().first()


def test_first_login_creates_the_user(app_engine):
    sub, email = random_login()
    user_id = get_or_create_user(app_engine, sub, email, email_verified=True)

    user = get_user(app_engine, user_id)
    assert user["cognito_sub"] == sub
    assert user["email"] == email


def test_next_login_finds_the_same_user(app_engine):
    sub, email = random_login()
    first = get_or_create_user(app_engine, sub, email, email_verified=True)
    second = get_or_create_user(app_engine, sub, email, email_verified=True)
    assert first == second


def test_email_is_stored_in_lowercase(app_engine):
    sub, email = random_login()
    user_id = get_or_create_user(app_engine, sub, f"  {email.upper()} ", email_verified=True)
    assert get_user(app_engine, user_id)["email"] == email


def test_first_login_links_to_the_owner(app_engine):
    # The owner from setup_db.py exists without a login. Their first login
    # must link to that user (and their tasks), not create a new one.
    sub, email = random_login()
    with app_engine.begin() as conn:
        owner_id = conn.execute(
            text("INSERT INTO users (email) VALUES (:email) RETURNING id"), {"email": email}
        ).scalar()

    assert get_or_create_user(app_engine, sub, email, email_verified=True) == owner_id
    assert get_user(app_engine, owner_id)["cognito_sub"] == sub


def test_cannot_take_over_a_linked_email(app_engine):
    # A second login (different sub) with an email that's already linked is refused,
    # and the first person keeps their account
    sub, email = random_login()
    user_id = get_or_create_user(app_engine, sub, email, email_verified=True)

    with pytest.raises(LoginError):
        get_or_create_user(app_engine, "someone-else", email, email_verified=True)
    assert get_user(app_engine, user_id)["cognito_sub"] == sub


def test_unverified_email_is_refused(app_engine):
    # Otherwise anyone could sign up with the owner's email and get their tasks
    sub, email = random_login()
    with pytest.raises(LoginError):
        get_or_create_user(app_engine, sub, email, email_verified=False)
    with app_engine.connect() as conn:
        assert conn.execute(
            text("SELECT COUNT(*) FROM users WHERE email = :email"), {"email": email}
        ).scalar() == 0


def test_verified_can_also_come_as_text(app_engine):
    # Some providers send email_verified as the text "true" instead of true
    sub, email = random_login()
    assert get_or_create_user(app_engine, sub, email, email_verified="true")


def test_login_without_a_sub_is_refused(app_engine):
    with pytest.raises(LoginError):
        get_or_create_user(app_engine, None, "nobody@example.com", email_verified=True)
