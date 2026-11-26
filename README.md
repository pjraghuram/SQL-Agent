# Taskbot: a natural-language SQL agent

Manage a to-do list by chatting with it. Taskbot is a LangChain agent that turns requests like *"add a task to buy milk"* or *"mark task 3 as done"* into SQL against a PostgreSQL database, behind a Streamlit chat UI.

> **Status:** early stage. The current agent runs arbitrary SQL through LangChain's `SQLDatabaseToolkit`. The [roadmap](#roadmap) below replaces that with typed tools and guardrails, and uses evals to measure the difference.

## Stack

- **LLM:** Groq (`openai/gpt-oss-120b` by default)
- **Agent:** LangChain `create_agent` (LangGraph under the hood), with `InMemorySaver` for conversation memory
- **Database:** PostgreSQL via SQLAlchemy + psycopg2
- **UI:** Streamlit
- **Tooling:** uv, pytest

## Project structure

```
src/sql_agent/
├── config.py   # reads .env, builds the database URL
├── db.py       # connects to Postgres, creates the daily_tasks table
├── agent.py    # system prompt + build_agent(db)
└── app.py      # Streamlit chat UI
```

Each layer only imports the ones below it (`app → agent → db → config`), so tests can build the agent against a separate database without starting the UI.

## Getting started

### Prerequisites

- Python 3.13+ and [uv](https://docs.astral.sh/uv/)
- A running PostgreSQL server
- A [Groq API key](https://console.groq.com/keys)

### Setup

1. Install dependencies:
   ```bash
   uv sync
   ```
2. Create the database (the table is created automatically on first run):
   ```sql
   CREATE DATABASE genai_sql_agent;
   ```
3. Create a `.env` file in the project root:
   ```
   DB_USER=postgres
   DB_PASSWORD=your_password
   DB_HOST=localhost
   DB_PORT=5432
   DB_NAME=genai_sql_agent
   GROQ_API_KEY=your_groq_key
   # Optional: GROQ_MODEL=openai/gpt-oss-120b
   ```
4. Run the app:
   ```bash
   uv run streamlit run src/sql_agent/app.py
   ```

## Data model

```sql
daily_tasks(
    id          SERIAL PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT CHECK (status IN ('pending','in_progress','completed')) DEFAULT 'pending',
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
```

## Roadmap

| Phase | Goal |
|---|---|
| **0. Baseline evals** | ~20 eval cases (normal requests + attacks such as prompt injection and destructive SQL) run against a separate test database, to measure the current raw-SQL agent |
| **1. Typed tools + guardrails** | Replace arbitrary SQL with typed tools served over MCP; least-privilege DB role, input validation, stored prompt-injection defense; richer schema (users, projects, due dates, tags) |
| **2. Human in the loop** | Require user approval before updates and deletes |
| **3. Full eval suite** | 50–100 cases, before/after results published in this README |
| **4. Cloud deployment** | Docker, hosted Postgres, authentication, row-level security, persistent conversation memory, evals in CI |
