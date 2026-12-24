# One-time database setup, run as the admin user.
# It creates the tables, the history trigger, and the limited user that the app connects as.
# It's safe to run again: it also upgrades an older database to the new tables.
#
# Run with:  uv run python -m sql_agent.setup_db
# (it sets up the database named in DB_NAME; the tests set up their own test database)
#
# What the limited user can do:     read, add and change rows in daily_tasks
#                                   (deleting a task just sets deleted_at), and read task_history,
#                                   read and add users, and link a user to their login,
#                                   read, add and change saved chats (memory.py)
# What the limited user can't do:   really DELETE rows, write to or change task_history,
#                                   move a task to another user, change a user's email,
#                                   create, change or drop tables, TRUNCATE, create database users
#
# If OWNER_EMAIL is set in .env, tasks that have no owner yet (from before
# users existed) are given to that user in the real database.

import os
import re

from sqlalchemy import text

from sql_agent.db import HISTORY_TRIGGER_SQL, SCHEMA_SQL, get_engine
from sql_agent.memory import create_memory_tables

# LangGraph's tables for saved chats (created by create_memory_tables)
MEMORY_TABLES = "checkpoints, checkpoint_blobs, checkpoint_writes"

APP_USER = os.getenv("DB_USER")
APP_PASSWORD = os.getenv("DB_PASSWORD")
OWNER_EMAIL = os.getenv("OWNER_EMAIL")
TEST_DB_NAME = "genai_sql_agent_test"


def check_name(name):
    # User and database names get put straight into the SQL below (Postgres
    # doesn't allow :placeholders for names), so only allow simple names.
    if not name or not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise ValueError(f"Not a safe name: {name!r}. Use lowercase letters, numbers and _ only.")


def create_app_user(conn):
    check_name(APP_USER)
    if APP_USER == os.getenv("DB_ADMIN_USER", "postgres"):
        raise ValueError("DB_USER must be a different user from DB_ADMIN_USER.")

    exists = conn.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": APP_USER}
    ).first()

    # LOGIN means the user can connect. It gets no other powers by default.
    if exists:
        conn.execute(text(f"ALTER ROLE {APP_USER} WITH LOGIN PASSWORD :password"), {"password": APP_PASSWORD})
    else:
        conn.execute(text(f"CREATE ROLE {APP_USER} WITH LOGIN PASSWORD :password"), {"password": APP_PASSWORD})


def create_table_and_grants(conn, db_name, owner_email=None):
    check_name(db_name)

    conn.execute(text(SCHEMA_SQL))
    conn.execute(text(HISTORY_TRIGGER_SQL))

    # Every task must belong to someone. Tasks from before users existed get
    # an owner first, otherwise Postgres can't make the column required.
    if owner_email:
        count = assign_unowned_tasks(conn, owner_email)
        print(f"Gave {count} task(s) without an owner to {owner_email.strip().lower()}.")
    unowned = conn.execute(text("SELECT COUNT(*) FROM daily_tasks WHERE user_id IS NULL")).scalar()
    if unowned:
        raise RuntimeError(
            f"{unowned} task(s) in {db_name} have no owner. Set OWNER_EMAIL in .env and run setup_db again."
        )
    conn.execute(text("ALTER TABLE daily_tasks ALTER COLUMN user_id SET NOT NULL"))

    # Let the app user connect to this database and see the tables in it
    conn.execute(text(f"GRANT CONNECT ON DATABASE {db_name} TO {APP_USER}"))
    conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP_USER}"))

    # Start from nothing (this also takes away DELETE if an older setup gave it)
    conn.execute(text(f"REVOKE ALL ON daily_tasks, task_history, users FROM {APP_USER}"))

    # Tasks: read, add and change. No DELETE: deleting a task means setting deleted_at.
    # UPDATE is only allowed on these columns, so a task can never be moved to another user.
    conn.execute(text(f"GRANT SELECT, INSERT ON daily_tasks TO {APP_USER}"))
    conn.execute(text(f"GRANT UPDATE (title, description, status, deleted_at) ON daily_tasks TO {APP_USER}"))

    # Users: the app looks people up and adds them at their first login, and fills in
    # cognito_sub to link a login to an existing user. It can't change emails or remove users.
    conn.execute(text(f"GRANT SELECT, INSERT ON users TO {APP_USER}"))
    conn.execute(text(f"GRANT UPDATE (cognito_sub) ON users TO {APP_USER}"))

    # History: read only. The trigger writes it, so the app can never change the past.
    conn.execute(text(f"GRANT SELECT ON task_history TO {APP_USER}"))

    # New tasks and users get their id from a counter (the "sequence"), so it needs to use those too
    conn.execute(text(f"GRANT USAGE ON SEQUENCE daily_tasks_id_seq, users_id_seq TO {APP_USER}"))

    # Saved chats: read, add and change (saving a chat updates its rows). No DELETE.
    conn.execute(text(f"REVOKE ALL ON {MEMORY_TABLES}, checkpoint_migrations FROM {APP_USER}"))
    conn.execute(text(f"GRANT SELECT, INSERT, UPDATE ON {MEMORY_TABLES} TO {APP_USER}"))


def assign_unowned_tasks(conn, email):
    # Give every task without an owner to the user with this email,
    # creating that user if needed. Their login is linked at their first sign-in.
    email = email.strip().lower()
    conn.execute(
        text("INSERT INTO users (email) VALUES (:email) ON CONFLICT (email) DO NOTHING"),
        {"email": email},
    )
    owner_id = conn.execute(
        text("SELECT id FROM users WHERE email = :email"), {"email": email}
    ).scalar()
    result = conn.execute(
        text("UPDATE daily_tasks SET user_id = :owner_id WHERE user_id IS NULL"),
        {"owner_id": owner_id},
    )
    return result.rowcount


def setup(db_name, owner_email=None):
    # Its own connection: LangGraph's setup can't run inside the transaction below
    create_memory_tables(db_name)
    engine = get_engine(db_name, admin=True)
    with engine.begin() as conn:
        create_app_user(conn)
        create_table_and_grants(conn, db_name, owner_email)
    engine.dispose()
    print(f"Set up {db_name}: tables ready, {APP_USER} has limited access.")


if __name__ == "__main__":
    # Only the real database. The tests call setup(TEST_DB_NAME) themselves,
    # so people who just use the app never need a test database.
    setup(os.getenv("DB_NAME"), owner_email=OWNER_EMAIL)
