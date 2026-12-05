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
# Run it on its own with: uv run python -m sql_agent.server
# To use a different database:  uv run python -m sql_agent.server genai_sql_agent_test

import sys

from mcp.server.fastmcp import FastMCP

from sql_agent import tasks
from sql_agent.db import SCHEMA_SQL, get_engine
from sql_agent.tasks import Status

mcp = FastMCP("tasks")

# The server opens its own database connection when it starts, as the limited user.
# It uses DB_NAME from .env, unless a database name is given when starting it
# (the tests start the server with the test database's name).
db_name = None
if len(sys.argv) > 1:
    db_name = sys.argv[1]

engine = get_engine(db_name)


# ---------- Tools ----------

@mcp.tool()
def add_task(title: str, description: str | None = None, status: Status = "pending") -> str:
    """Add a new task. The title is required, the description is optional."""
    return tasks.add_task(engine, title, description, status)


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
    return tasks.list_tasks(engine, status, search, limit, deleted)


@mcp.tool()
def update_task(
    task_id: int,
    title: str | None = None,
    description: str | None = None,
    status: Status | None = None,
) -> str:
    """Change one task, found by its id. Only fill in the things you want to change."""
    return tasks.update_task(engine, task_id, title, description, status)


@mcp.tool()
def delete_task(task_id: int) -> str:
    """Delete one task, found by its id. It can be restored later with restore_task."""
    return tasks.delete_task(engine, task_id)


@mcp.tool()
def restore_task(task_id: int) -> str:
    """Bring back a deleted task, found by its id."""
    return tasks.restore_task(engine, task_id)


@mcp.tool()
def task_history(task_id: int) -> str:
    """Show every version of one task, oldest first: when it was created, changed, deleted or restored."""
    return tasks.task_history(engine, task_id)


# ---------- Resources ----------

@mcp.resource("tasks://schema")
def schema() -> str:
    """The layout of the tasks and task history tables."""
    return SCHEMA_SQL


@mcp.resource("tasks://summary")
def summary() -> str:
    """How many tasks there are with each status."""
    return tasks.count_by_status(engine)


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
