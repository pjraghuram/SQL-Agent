# CLAUDE.md

Taskbot: a LangChain agent that manages a to-do list in PostgreSQL through six
typed MCP tools, with human approval before changes. See README.md for the full picture.

## How we work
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
- DB connection check: `uv run python -m sql_agent.check_db`
- MCP inspector: `uv run mcp dev src/sql_agent/server.py`
- DB checks (no LLM, fast): `uv run pytest tests --ignore=tests/evals -v`
- Evals (uses Groq): `uv run pytest tests/evals/<file>.py -v`; pick a model with `GROQ_MODEL=openai/gpt-oss-20b`
- Skill zip: see README "The MCP server" (agent skill part); output is `dist/taskbot-skill.zip`

**Groq budget (free plan):** all three models (`gpt-oss-120b`, `gpt-oss-20b`, `qwen3.8-27b`)
allow 100 requests a day each, counted over the last 24 hours (not reset at midnight).
`qwen3.8-27b` also allows at most 1000 output tokens a minute, so its answers are capped
at 900 tokens. One full eval run (78 evals) makes about 270 requests, so a full run on one
model is split over three days, at least 24 hours apart:
day 1 = baseline, hitl, display; day 2 = understanding, history, user isolation;
day 3 = listing, attack, conversation. Eval runs share the test database, so run one
model at a time, never in parallel. To run evals, use the `eval-runner` subagent; it logs
every run in `tests/evals/RUNS.md`. Run only the eval file for the area you changed. Run the full
suite only when asked or before a phase is done.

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
Phases 0–2 done (baseline evals → MCP + guardrails → HITL). Multi-user Cognito login:
every query is scoped to the logged-in user, and task ids are hidden from users.
Tests: 78 evals (gpt-oss-120b passed all 78 in full run 1) and 82 DB checks.
Phase 3 compares models on the evals; results go in the README once each model has
two full runs. Phase 4 (cloud) is mostly done: Docker image, AWS EC2 + RDS + Caddy
HTTPS, `./deploy.sh` (server details in the untracked `deploy.env`), chat memory in
Postgres, times stored as TIMESTAMPTZ and shown in the browser's time zone, DB checks
on GitHub Actions. Still open: secrets in SSM, row-level security.
