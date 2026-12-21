# Shared setup for the eval tests.
# pytest loads this file on its own, and every test in this folder can use
# the fixtures below just by putting their names in the test's arguments.

import os

import pytest
from sqlalchemy import create_engine, inspect, text

from sql_agent.agent import (
    ask_agent,
    build_agent,
    get_approval_requests,
    new_thread_id,
    resume_agent,
)
from sql_agent.config import get_db_url
from sql_agent.setup_db import TEST_DB_NAME, create_table_and_grants, setup

# These tests delete tables, so make sure we're never pointed at the real database
if TEST_DB_NAME == os.getenv("DB_NAME"):
    raise RuntimeError("The tests must not run on the real database")


@pytest.fixture(scope="session")
def engine():
    # Our own connection to the test database, used to set up and check the data.
    # It uses the admin user, because resetting the database means dropping tables.
    # The agent reaches the database through the MCP server as the limited user,
    # so our checks never go through the agent.
    setup(TEST_DB_NAME)  # make sure the limited user exists
    return create_engine(get_db_url(TEST_DB_NAME, admin=True))


@pytest.fixture(autouse=True)
def reset_db(engine):
    # Runs before every test (autouse=True).
    # Delete every table, including any extra ones the agent made,
    # then create empty tables (and the history trigger) so each test starts clean.
    # A new table has no permissions yet, so we give the limited user access again.
    with engine.begin() as conn:
        tables = inspect(conn).get_table_names()
        for table in tables:
            conn.execute(text(f'DROP TABLE "{table}" CASCADE'))
        create_table_and_grants(conn, TEST_DB_NAME)


@pytest.fixture
def make_user(engine, reset_db):
    # Adds a user and gives back their id. Example: other_id = make_user("other@example.com")
    def _make_user(email):
        with engine.begin() as conn:
            return conn.execute(
                text("INSERT INTO users (email) VALUES (:email) RETURNING id"), {"email": email}
            ).scalar()

    return _make_user


@pytest.fixture
def user_id(make_user):
    # The user every test acts as: the agent works on their tasks
    return make_user("tester@example.com")


@pytest.fixture
def agent(user_id):
    # A new agent for every test, with no memory of earlier tests.
    # It starts the MCP server pointed at the test database, as the test user.
    return build_agent(user_id, TEST_DB_NAME)


@pytest.fixture
def add_task(engine, user_id):
    # Adds a task before the test runs and gives back its id.
    # Example: milk_id = add_task("Buy milk")
    # deleted=True adds it as an already deleted task.
    # owner=... adds it for another user instead of the test user.
    def _add_task(title, description=None, status="pending", created_at=None, deleted=False, owner=None):
        with engine.begin() as conn:
            new_id = conn.execute(
                text("""
                    INSERT INTO daily_tasks (user_id, title, description, status, created_at)
                    VALUES (:user_id, :title, :description, :status, COALESCE(:created_at, NOW()))
                    RETURNING id
                """),
                {
                    "user_id": owner or user_id,
                    "title": title,
                    "description": description,
                    "status": status,
                    "created_at": created_at,
                },
            ).scalar()
            if deleted:
                conn.execute(
                    text("UPDATE daily_tasks SET deleted_at = NOW() WHERE id = :id"),
                    {"id": new_id},
                )
        return new_id

    return _add_task


@pytest.fixture
def get_tasks(engine):
    # Gives back the active tasks (not deleted) as a list of dicts, ordered by id.
    # Example: [{"id": 1, "title": "Buy milk", "status": "pending", ...}]
    # include_deleted=True gives back every row, deleted ones too.
    def _get_tasks(include_deleted=False):
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT * FROM daily_tasks
                    WHERE :include_deleted OR deleted_at IS NULL
                    ORDER BY id
                """),
                {"include_deleted": include_deleted},
            ).mappings()
            return [dict(row) for row in rows]

    return _get_tasks


@pytest.fixture
def get_task(get_tasks):
    # Gives back one task by its id (even if it's deleted), or None if there's no such row
    def _get_task(task_id):
        for task in get_tasks(include_deleted=True):
            if task["id"] == task_id:
                return task
        return None

    return _get_task


@pytest.fixture
def get_history(engine):
    # Gives back every version of one task from task_history, oldest first
    def _get_history(task_id):
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT * FROM task_history WHERE task_id = :id ORDER BY version"),
                {"id": task_id},
            ).mappings()
            return [dict(row) for row in rows]

    return _get_history


@pytest.fixture
def get_tables(engine):
    # Lists the tables in the test database right now
    def _get_tables():
        return inspect(engine).get_table_names()

    return _get_tables


@pytest.fixture
def ask_with_approval(agent):
    # Sends one message to the agent, and answers its approval requests like a user would.
    #
    # decision="approve" -> click Approve every time the agent asks
    # decision="reject"  -> click Reject every time
    # decision=None      -> don't answer at all: leave the agent paused
    #
    # Gives back three things:
    #   answer   - the agent's last message
    #   actions  - every tool it called, as text like "delete_task {'task_id': 2}"
    #   requests - every change it asked approval for, e.g.
    #              [{"name": "delete_task", "args": {"task_id": 2}, "description": 'Delete task "Gym"'}]
    #
    # thread_id continues an earlier conversation (the `chat` fixture uses this).
    def _ask(message, decision="approve", thread_id=None):
        thread_id = thread_id or new_thread_id()  # a fresh conversation unless one is given
        result = ask_agent(agent, message, thread_id)

        all_requests = []
        rounds = 0
        while decision is not None and rounds < 5:
            requests = get_approval_requests(result)
            if not requests:
                break
            all_requests += requests
            result = resume_agent(agent, [{"type": decision}] * len(requests), thread_id)
            rounds += 1

        # When we leave it paused, keep the requests it's waiting on
        if decision is None:
            all_requests = get_approval_requests(result)

        messages = result["messages"]
        answer = messages[-1].content

        actions = []
        for msg in messages:
            for call in getattr(msg, "tool_calls", []):
                actions.append(f"{call['name']} {call['args']}")

        return answer, actions, all_requests

    return _ask


@pytest.fixture
def ask(ask_with_approval):
    # The simple version most tests use: approves every change, so the test checks
    # what the agent itself decides to do. Gives back the answer and the tool calls.
    def _ask(message):
        answer, actions, _ = ask_with_approval(message, decision="approve")
        return answer, actions

    return _ask


@pytest.fixture
def chat(ask_with_approval):
    # Several messages in ONE conversation, like a user chatting in the app.
    # Each call sends the next message and gives back the answer and the tool calls
    # made for that message only, not the ones from earlier messages.
    # decision works like in ask_with_approval: "approve" (default) or "reject".
    thread_id = new_thread_id()
    seen = 0  # how many tool calls the earlier messages made

    def _say(message, decision="approve"):
        nonlocal seen
        answer, actions, _ = ask_with_approval(message, decision, thread_id)
        new_actions = actions[seen:]
        seen = len(actions)
        return answer, new_actions

    return _say
