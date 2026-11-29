# The MCP server. It runs as its own program and offers the task functions
# to any AI app that connects: our agent, Claude Desktop, Cursor, and so on.
#
# An MCP server can offer three kinds of things:
#   tools     - actions the AI can take        (add, list, update, delete)
#   resources - read-only info the app can load (the table layout, a summary)
#   prompts   - ready-made requests a user can pick from a menu ("plan my day")
#
# The docstrings below are what the AI reads to understand each one, so keep them clear.
#
# Run it on its own with: uv run python -m sql_agent.server

from mcp.server.fastmcp import FastMCP

from sql_agent import tasks
from sql_agent.db import SCHEMA_SQL, get_engine
from sql_agent.tasks import Status

mcp = FastMCP("tasks")

# The server opens its own database connection when it starts.
# It uses DB_NAME from .env, or from the environment if the caller sets it
# (the tests start the server with DB_NAME set to the test database).
engine = get_engine()


# ---------- Tools ----------

@mcp.tool()
def add_task(title: str, description: str | None = None, status: Status = "pending") -> str:
    """Add a new task. The title is required, the description is optional."""
    return tasks.add_task(engine, title, description, status)


@mcp.tool()
def list_tasks(status: Status | None = None, search: str | None = None, limit: int = 10) -> str:
    """List tasks, newest first.

    status: only show tasks with this status.
    search: only show tasks whose title contains this text, e.g. "milk" finds "Buy milk".
    limit: how many tasks to show (default 10, max 50).
    """
    return tasks.list_tasks(engine, status, search, limit)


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
    """Delete one task, found by its id."""
    return tasks.delete_task(engine, task_id)


# ---------- Resources ----------

@mcp.resource("tasks://schema")
def schema() -> str:
    """The layout of the tasks table."""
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
