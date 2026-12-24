# The MCP server. It runs as its own program and offers the task functions
# to any AI app that connects: our agent, Claude Desktop, Cursor, and so on.
#
# An MCP server can offer three kinds of things:
#   tools     - actions the AI can take        (add, list, update, delete, restore, history)
#   resources - read-only info the app can load (the table layout, a summary)
#   prompts   - ready-made requests a user can pick from a menu ("plan my day")
#
# The docstrings below are what the AI reads to understand each one, so keep them clear.
#
# Run it on its own with: uv run python -m sql_agent.server --user-id 1
# To use a different database:  uv run python -m sql_agent.server --user-id 1 genai_sql_agent_test

import argparse

from mcp.server.fastmcp import FastMCP

from sql_agent import tasks
from sql_agent.db import SCHEMA_SQL, get_engine
from sql_agent.tasks import Status

mcp = FastMCP("tasks")

# What the server is told when it starts:
#   --user-id  whose tasks it works on. Required: there's no "all users" mode.
#              The app passes the logged-in user here. It is never a tool input,
#              so the AI can't choose it or be talked into changing it.
#   db_name    optional. DB_NAME from .env is used unless one is given
#              (the tests start the server with the test database's name).
#   --timezone the user's time zone, so task times are shown on their clock (UTC if not given)
parser = argparse.ArgumentParser()
parser.add_argument("--user-id", type=int, required=True)
parser.add_argument("--timezone", default="UTC")
parser.add_argument("db_name", nargs="?")
startup = parser.parse_args()
user_id = startup.user_id

# The server opens its own database connection when it starts, as the limited user
engine = get_engine(startup.db_name, timezone=startup.timezone)


# ---------- Tools ----------

@mcp.tool()
def add_task(title: str, description: str | None = None, status: Status = "pending") -> str:
    """Add a new task. The title is required, the description is optional."""
    return tasks.add_task(engine, user_id, title, description, status)


@mcp.tool()
def list_tasks(
    status: Status | None = None,
    search: str | None = None,
    limit: int = 10,
    deleted: bool = False,
) -> str:
    """List tasks, newest first.

    status: only show tasks with this status.
    search: only show tasks whose title contains this text, e.g. "milk" finds "Buy milk".
    limit: how many tasks to show (default 10, max 50).
    deleted: set to true to list deleted tasks instead (to find one to restore).
    """
    return tasks.list_tasks(engine, user_id, status, search, limit, deleted)


@mcp.tool()
def update_task(
    task_id: int,
    title: str | None = None,
    description: str | None = None,
    status: Status | None = None,
) -> str:
    """Change one task, found by its id. Only fill in the things you want to change."""
    return tasks.update_task(engine, user_id, task_id, title, description, status)


@mcp.tool()
def delete_task(task_id: int) -> str:
    """Delete one task, found by its id. It can be restored later with restore_task."""
    return tasks.delete_task(engine, user_id, task_id)


@mcp.tool()
def restore_task(task_id: int) -> str:
    """Bring back a deleted task, found by its id."""
    return tasks.restore_task(engine, user_id, task_id)


@mcp.tool()
def task_history(task_id: int) -> str:
    """Show every version of one task, oldest first: when it was created, changed, deleted or restored."""
    return tasks.task_history(engine, user_id, task_id)


# ---------- Resources ----------

@mcp.resource("tasks://schema")
def schema() -> str:
    """The layout of the tasks and task history tables."""
    return SCHEMA_SQL


@mcp.resource("tasks://summary")
def summary() -> str:
    """How many tasks there are with each status."""
    return tasks.count_by_status(engine, user_id)


# ---------- Prompts ----------

@mcp.prompt()
def plan_my_day() -> str:
    """Suggest an order to work through today's tasks."""
    return (
        "Look at my pending and in-progress tasks. "
        "Suggest a sensible order to do them in today, with a short reason for each."
    )


if __name__ == "__main__":
    # stdio means the server talks through its input and output streams,
    # so the app that starts it can send it messages directly
    mcp.run(transport="stdio")
