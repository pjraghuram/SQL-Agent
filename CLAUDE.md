# CLAUDE.md

Taskbot: a LangChain agent that manages a to-do list in PostgreSQL through six
typed MCP tools, with human approval before changes. See README.md for the full picture.

## How we work
- Claude writes most of the code. The user is learning from it, so after each
  change explain **what** changed and **why** (the concept, the design reason,
  what else was considered). The user should be able to defend every line.
- Keep diffs small: one idea per change, easy to read in one sitting.
- Every changed line should trace to the request. Don't refactor, reformat, or
  "improve" nearby code. Mention dead code or problems you notice; don't fix them unasked.
- No speculative features, config options, or abstractions for single-use code.
- If a request has more than one reasonable reading, say which you picked and why.
  Ask only when the choice really matters.

## Commands
- Install: `uv sync`
- One-time DB setup: `uv run python -m sql_agent.setup_db`
- App: `uv run streamlit run src/sql_agent/app.py`
- MCP inspector: `uv run mcp dev src/sql_agent/server.py`
- DB checks (no LLM, fast): `uv run pytest tests/test_db_permissions.py tests/test_task_history.py -v`
- Evals (uses Groq tokens): `uv run pytest tests/evals/<file>.py -v`

**Token budget:** a full eval run uses about 60–70k of Groq's 200k free tokens a day.
Run only the eval file for the area you changed. Run the full suite only when asked
or before a phase is done.

## Rules that must never break
1. **The agent never writes SQL.** It only calls the tools in `server.py`. All SQL
   lives in `tasks.py`, with values passed as parameters (no string formatting).
2. **Human approval:** `update_task` and `delete_task` always pause for approval.
   The approval card shows the task title read from the database, never the model's version.
3. **Limited DB user:** the app connects as `taskbot` (no DELETE/DROP/CREATE/ALTER/TRUNCATE).
   Only `setup_db.py` and the test fixtures use the admin user.
4. **Soft delete + history:** deletes set `deleted_at`, and the trigger writes every
   change to `task_history`. Never add a real `DELETE`.
5. **Tests never touch the real database** (guard in `tests/evals/conftest.py`).
6. Don't weaken an eval or a DB check to make it pass. If one looks wrong, say so and explain.

## Definition of done
- Write the check before the change: an eval for agent behavior, a DB test for
  database behavior.
- The relevant tests pass. Report actual results, including failures.
- Update README.md when behavior, commands, or eval counts change.

## Project status
Phases 0–2 done (baseline evals → MCP + guardrails → HITL). Multiple users and
Cognito login (planned for Phase 4) were done early: every query is scoped to the
logged-in user, and task ids are hidden from users. 71 tests (28 evals, 43 DB checks)
all pass. Next is Phase 3 (larger eval suite), then the rest of Phase 4 (cloud).
