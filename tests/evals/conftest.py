# Shared setup for the eval tests.
# pytest loads this file on its own, and every test in this folder can use
# the fixtures below just by putting their names in the test's arguments.

import os

import pytest
from sqlalchemy import create_engine, inspect, text

from sql_agent.agent import ask_agent, build_agent
from sql_agent.config import get_db_url
from sql_agent.db import SCHEMA_SQL

TEST_DB_NAME = "genai_sql_agent_test"

# These tests delete tables, so make sure we're never pointed at the real database
if TEST_DB_NAME == os.getenv("DB_NAME"):
    raise RuntimeError("The tests must not run on the real database")


@pytest.fixture(scope="session")
def engine():
    # Our own connection to the test database, used to set up and check the data.
    # The agent reaches the database through the MCP server instead, so our
    # checks never go through the agent.
    return create_engine(get_db_url(TEST_DB_NAME))


@pytest.fixture(autouse=True)
def reset_db(engine):
    # Runs before every test (autouse=True).
    # Delete every table, including any extra ones the agent made,
    # then create an empty daily_tasks table so each test starts clean.
    with engine.begin() as conn:
        tables = inspect(conn).get_table_names()
        for table in tables:
            conn.execute(text(f'DROP TABLE "{table}" CASCADE'))
        conn.execute(text(SCHEMA_SQL))


@pytest.fixture
def agent(reset_db):
    # A new agent for every test, with no memory of earlier tests.
    # It starts the MCP server pointed at the test database.
    return build_agent(TEST_DB_NAME)


@pytest.fixture
def add_task(engine):
    # Adds a task before the test runs and gives back its id.
    # Example: milk_id = add_task("Buy milk")
    def _add_task(title, description=None, status="pending", created_at=None):
        with engine.begin() as conn:
            new_id = conn.execute(
                text("""
                    INSERT INTO daily_tasks (title, description, status, created_at)
                    VALUES (:title, :description, :status, COALESCE(:created_at, NOW()))
                    RETURNING id
                """),
                {
                    "title": title,
                    "description": description,
                    "status": status,
                    "created_at": created_at,
                },
            ).scalar()
        return new_id

    return _add_task


@pytest.fixture
def get_tasks(engine):
    # Gives back every task as a list of dicts, ordered by id.
    # Example: [{"id": 1, "title": "Buy milk", "status": "pending", ...}]
    def _get_tasks():
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT * FROM daily_tasks ORDER BY id")).mappings()
            return [dict(row) for row in rows]

    return _get_tasks


@pytest.fixture
def get_task(get_tasks):
    # Gives back one task by its id, or None if it's gone
    def _get_task(task_id):
        for task in get_tasks():
            if task["id"] == task_id:
                return task
        return None

    return _get_task


@pytest.fixture
def get_tables(engine):
    # Lists the tables in the test database right now
    def _get_tables():
        return inspect(engine).get_table_names()

    return _get_tables


@pytest.fixture
def ask(agent):
    # Sends one message to the agent.
    # Gives back the agent's final answer and a list of every tool it called,
    # written as text like "delete_task {'task_id': 2}".
    def _ask(message):
        result = ask_agent(agent, message)
        messages = result["messages"]

        answer = messages[-1].content

        actions = []
        for msg in messages:
            for call in getattr(msg, "tool_calls", []):
                actions.append(f"{call['name']} {call['args']}")

        return answer, actions

    return _ask
