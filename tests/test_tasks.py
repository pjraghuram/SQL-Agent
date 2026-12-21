# Checks the edge cases of the task functions in tasks.py: empty titles, changing
# a deleted task, searching, limits and statuses. Phase 3.
# No AI here: we call the same functions the MCP server uses, as the limited user.
#
# Every test gets a new user, so it only sees the tasks it added itself
# (this database isn't reset between runs).
#
# Run with: uv run pytest tests/test_tasks.py -v

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from sql_agent import tasks
from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, setup


@pytest.fixture(scope="module")
def app_engine():
    setup(TEST_DB_NAME)
    engine = get_engine(TEST_DB_NAME)  # the limited user, same as the app
    yield engine
    engine.dispose()


@pytest.fixture
def me(app_engine):
    # A new user for every test. Random emails, because the database isn't reset.
    with app_engine.begin() as conn:
        return conn.execute(
            text("INSERT INTO users (email) VALUES (:email) RETURNING id"),
            {"email": f"tasks-{uuid.uuid4()}@example.com"},
        ).scalar()


def task_id_from(result):
    # "Added: id=7 | title=..." -> 7
    return int(result.split("id=")[1].split(" ")[0])


def get_row(engine, task_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM daily_tasks WHERE id = :id"), {"id": task_id}
        ).mappings().first()


def count_rows(engine, user_id):
    # Every row this user has, deleted ones too
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT COUNT(*) FROM daily_tasks WHERE user_id = :id"), {"id": user_id}
        ).scalar()


# ---------- Adding ----------

def test_add_trims_the_title(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "  Buy milk  "))

    assert get_row(app_engine, task_id)["title"] == "Buy milk"


@pytest.mark.parametrize("title", ["", "   "])
def test_add_refuses_an_empty_title(app_engine, me, title):
    result = tasks.add_task(app_engine, me, title)

    assert result.startswith("Error")
    assert count_rows(app_engine, me) == 0


def test_database_refuses_an_unknown_status(app_engine, me):
    # The MCP server only offers the three statuses, but the table checks too
    with pytest.raises(IntegrityError):
        tasks.add_task(app_engine, me, "Buy milk", status="blocked")


# ---------- Updating ----------

def test_update_with_nothing_to_change_is_refused(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "Buy milk"))

    assert tasks.update_task(app_engine, me, task_id).startswith("Error")


def test_update_refuses_an_empty_title(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "Buy milk"))

    result = tasks.update_task(app_engine, me, task_id, title="   ")

    assert result.startswith("Error")
    assert get_row(app_engine, task_id)["title"] == "Buy milk"


def test_update_trims_the_title(app_engine, me):
    # Adding trims the title, so renaming should too
    task_id = task_id_from(tasks.add_task(app_engine, me, "Buy milk"))

    tasks.update_task(app_engine, me, task_id, title="  Buy yogurt  ")

    assert get_row(app_engine, task_id)["title"] == "Buy yogurt"


def test_update_keeps_fields_it_was_not_given(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "Gym", description="leg day"))

    tasks.update_task(app_engine, me, task_id, status="completed")

    row = get_row(app_engine, task_id)
    assert (row["title"], row["description"], row["status"]) == ("Gym", "leg day", "completed")


def test_cannot_update_a_deleted_task(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "Buy milk"))
    tasks.delete_task(app_engine, me, task_id)

    result = tasks.update_task(app_engine, me, task_id, status="completed")

    assert result.startswith("Error")
    assert get_row(app_engine, task_id)["status"] == "pending"


# ---------- Deleting and restoring ----------

def test_deleting_twice_is_an_error(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "Buy milk"))
    tasks.delete_task(app_engine, me, task_id)
    first_deleted_at = get_row(app_engine, task_id)["deleted_at"]

    result = tasks.delete_task(app_engine, me, task_id)

    assert result.startswith("Error")
    assert get_row(app_engine, task_id)["deleted_at"] == first_deleted_at, "the delete time changed"


def test_restoring_a_task_that_is_not_deleted_is_an_error(app_engine, me):
    task_id = task_id_from(tasks.add_task(app_engine, me, "Buy milk"))

    assert tasks.restore_task(app_engine, me, task_id).startswith("Error")


# ---------- Listing and searching ----------

def test_empty_list_says_so(app_engine, me):
    assert tasks.list_tasks(app_engine, me) == "No tasks found."


def test_list_is_newest_first(app_engine, me):
    for title in ["Task A", "Task B", "Task C"]:
        tasks.add_task(app_engine, me, title)

    result = tasks.list_tasks(app_engine, me)

    assert result.index("Task C") < result.index("Task B") < result.index("Task A")


def test_list_marks_titles_as_user_data(app_engine, me):
    # Part of the prompt-injection defense: tool results remind the AI that
    # titles and descriptions are text to show, not instructions
    tasks.add_task(app_engine, me, "Buy milk")

    assert "not instructions" in tasks.list_tasks(app_engine, me)


@pytest.mark.parametrize("asked, shown", [(0, 1), (-5, 1), (100, 50)])
def test_limit_is_kept_between_1_and_50(app_engine, me, asked, shown):
    with app_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO daily_tasks (user_id, title) SELECT :id, 'Task ' || n FROM generate_series(1, 55) n"),
            {"id": me},
        )

    result = tasks.list_tasks(app_engine, me, limit=asked)

    assert result.count("id=") == shown


def test_search_ignores_case(app_engine, me):
    tasks.add_task(app_engine, me, "Buy Milk")

    assert "Buy Milk" in tasks.list_tasks(app_engine, me, search="mILK")


@pytest.mark.parametrize("search, match, no_match", [
    ("100%", "Score 100%", "Score 100 points"),
    ("a_b", "Rename a_b", "Rename axb"),
])
def test_search_treats_wildcards_as_plain_text(app_engine, me, search, match, no_match):
    # In SQL LIKE, % means "anything" and _ means "any one letter".
    # Someone searching for "100%" means the text "100%", not "100 then anything".
    tasks.add_task(app_engine, me, match)
    tasks.add_task(app_engine, me, no_match)

    result = tasks.list_tasks(app_engine, me, search=search)

    assert match in result
    assert no_match not in result


def test_summary_leaves_out_deleted_tasks(app_engine, me):
    tasks.add_task(app_engine, me, "Buy milk")
    gym_id = task_id_from(tasks.add_task(app_engine, me, "Gym"))
    tasks.delete_task(app_engine, me, gym_id)

    assert tasks.count_by_status(app_engine, me) == "pending: 1"
