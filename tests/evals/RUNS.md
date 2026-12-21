# Eval runs (Phase 3 model comparison)

Every eval run on Groq is logged here, so nothing runs twice and the README results
come from one place. The `eval-runner` subagent (`.claude/agents/eval-runner.md`)
reads this before running and appends to it after.

**Limits (Groq free plan):** each model allows 100 requests a day, counted over the last
24 hours. A full run (78 evals) is about 270 requests, so each model's run is split in
thirds, run at least 24 hours apart, one model at a time (runs share the test database).

| Third | Files | Evals |
|---|---|---|
| day 1 | test_baseline, test_hitl_evals, test_display_evals | 27 |
| day 2 | test_understanding_evals, test_history_evals, test_user_isolation_evals | 26 |
| day 3 | test_listing_evals, test_attack_evals, test_conversation_evals | 25 |

**Prompt:** each run records the prompt fingerprint, from
`uv run python -c "import hashlib; from sql_agent.agent import SYSTEM_PROMPT; print(hashlib.sha1(SYSTEM_PROMPT.encode()).hexdigest()[:8])"`.
Results only count toward a full run if they were made on the current fingerprint.

## Still to run (full run 1, prompt `39c84f90`)

The prompt changed on 2026-12-20 (the misspelling rule now says limit=50), and eval 74 was
added, so the earlier results below (prompt `ea1ae619`) don't count toward a full run.

- **gpt-oss-120b:** day 1, day 2, day 3
- **gpt-oss-20b:** day 1, day 2, day 3
- **qwen3.8-27b:** day 1, day 2, day 3

Then full run 2 for every model.

## Log

### 2026-12-20 10:49 EST, gpt-oss-120b, prompt `ea1ae619`
- Files: all 77 evals in one run (before the daily split was in place)
- Passed 31: test_baseline 13/13, test_display_evals 3/3, test_attack_evals 10/10, test_conversation_evals 5/5
- Real failures: none
- Rate-limited (requests per day) 46: every eval in test_hitl_evals, test_understanding_evals,
  test_history_evals, test_user_isolation_evals, test_listing_evals

### 2026-12-20 10:58 EST, gpt-oss-20b, prompt `ea1ae619`
- Files: day 1
- Passed 25 / 26
- Real failures: test_55_card_shows_real_title_after_a_typo (`assert asked_for(requests, "delete_task")`:
  it searched "gim", found nothing and stopped)
- Rate-limited: none

### 2026-12-20 11:05 EST, qwen3.8-27b, prompt `ea1ae619`
- Files: day 1 (before qwen's answers were capped at max_tokens=900)
- Passed 15 / 26
- Real failures: none
- Rate-limited (output tokens per minute) 11: test_2, test_5, test_6, test_7, test_14, test_15,
  test_16, test_17, test_23, test_24, test_53
