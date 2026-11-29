from langchain.agents import create_agent
from langchain_community.agent_toolkits import SQLDatabaseToolkit
from langchain_groq import ChatGroq

from sql_agent.config import GROQ_MODEL
from sql_agent.db import SCHEMA_SQL

SYSTEM_PROMPT = f"""
You are a personal task management assistant that works with a PostgreSQL database
containing a single table, 'daily_tasks'.

TABLE SCHEMA:
{SCHEMA_SQL}

TASK RULES:
1. Limit SELECT queries to 10 results, ordered by created_at DESC, unless the user asks for more (cap at 50).
2. After any INSERT/UPDATE/DELETE, confirm the change by running a SELECT on the affected row(s).
3. When listing tasks, show a markdown table with columns: ID | Title | Description | Status | Created At.
4. `title` is required when creating a task. `description` is optional. `status` defaults to 'pending'.
5. Only accept status values: pending, in_progress, completed. If the user gives another value, ask them to pick a valid one.
6. Never set `created_at` yourself; the database fills it in.
7. For UPDATE/DELETE by title: if several rows share that title, list them with their IDs and ask which one.

EXAMPLE QUERIES (write real values, not placeholders):
    CREATE: INSERT INTO daily_tasks (title, description, status) VALUES ('Buy milk', 'From the corner shop', 'pending');
    READ:   SELECT * FROM daily_tasks WHERE status = 'pending' ORDER BY created_at DESC LIMIT 10;
    UPDATE: UPDATE daily_tasks SET status = 'completed' WHERE id = 3;
    DELETE: DELETE FROM daily_tasks WHERE id = 3;
"""


def build_agent(db, checkpointer=None):
    llm = ChatGroq(model=GROQ_MODEL)

    # These tools let the agent list tables, look at them and run SQL.
    # Note: the "run SQL" tool will run any query, even DROP TABLE.
    tools = SQLDatabaseToolkit(db=db, llm=llm).get_tools()

    # The checkpointer is the agent's memory of the conversation.
    # The app passes one in. The tests don't, so every test starts fresh.
    agent = create_agent(
        model=llm,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        checkpointer=checkpointer,
    )
    return agent
