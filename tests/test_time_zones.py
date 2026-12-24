# Checks that task times are stored with their time zone and shown in each user's
# own time zone (the app passes the browser's time zone to the MCP server).
# No AI here: we call the same functions the MCP server uses.
#
# Run with: uv run pytest tests/test_time_zones.py -v

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from sql_agent import tasks
from sql_agent.config import safe_timezone
from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, setup

TIME_COLUMNS = {
    ("users", "created_at"),
    ("daily_tasks", "created_at"),
    ("daily_tasks", "deleted_at"),
    ("task_history", "deleted_at"),
    ("task_history", "valid_from"),
    ("task_history", "valid_to"),
}


@pytest.fixture(scope="module")
def admin():
    setup(TEST_DB_NAME)
    engine = get_engine(TEST_DB_NAME, admin=True)
    yield engine
    engine.dispose()


@pytest.fixture
def me(admin):
    with admin.begin() as conn:
        return conn.execute(
            text("INSERT INTO users (email) VALUES (:email) RETURNING id"),
            {"email": f"tz-{uuid.uuid4()}@example.com"},
        ).scalar()


def column_types(engine):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT table_name, column_name, data_type FROM information_schema.columns
            WHERE table_schema = 'public' AND data_type LIKE 'timestamp%'
              AND table_name IN ('users', 'daily_tasks', 'task_history')
        """))
        return {(row.table_name, row.column_name): row.data_type for row in rows}


def test_times_are_stored_with_their_time_zone(admin):
    types = column_types(admin)
    assert set(types) == TIME_COLUMNS
    assert set(types.values()) == {"timestamp with time zone"}


def test_an_old_database_is_converted_once(admin, me):
    # Older databases stored the clock time without a time zone. setup_db converts
    # them, reading the old times in the database's own time zone, and running it
    # again must not move the times a second time.
    with admin.begin() as conn:
        conn.execute(text("ALTER TABLE daily_tasks ALTER COLUMN created_at TYPE TIMESTAMP"))
        task_id = conn.execute(
            text("INSERT INTO daily_tasks (user_id, title, created_at) VALUES (:me, 'old', '2026-01-01 12:00') RETURNING id"),
            {"me": me},
        ).scalar()

    for _ in range(2):  # converting, then running setup again
        setup(TEST_DB_NAME)
        with admin.connect() as conn:
            shown = conn.execute(
                text("SELECT to_char(created_at, 'YYYY-MM-DD HH24:MI') FROM daily_tasks WHERE id = :id"),
                {"id": task_id},
            ).scalar()
        assert shown == "2026-01-01 12:00"  # same clock time, in the database's own zone
    assert column_types(admin)[("daily_tasks", "created_at")] == "timestamp with time zone"


def shown_time(timezone, user_id, task_id):
    # The task's created_at as the MCP server would show it to a user in this time zone
    engine = get_engine(TEST_DB_NAME, timezone=timezone)
    line = next(
        line for line in tasks.list_tasks(engine, user_id).splitlines() if f"id={task_id} " in line
    )
    engine.dispose()
    return datetime.strptime(line.split("created_at=")[1][:16], "%Y-%m-%d %H:%M")


def test_times_show_in_the_users_time_zone(me):
    engine = get_engine(TEST_DB_NAME)
    task_id = int(tasks.add_task(engine, me, "time zone check").split("id=")[1].split(" ")[0])
    engine.dispose()

    new_york = shown_time("America/New_York", me, task_id)
    kolkata = shown_time("Asia/Kolkata", me, task_id)

    # The same moment, shown on two clocks: they differ by the gap between the zones
    now = datetime.now(ZoneInfo("UTC"))
    gap = now.astimezone(ZoneInfo("Asia/Kolkata")).utcoffset() - now.astimezone(ZoneInfo("America/New_York")).utcoffset()
    assert kolkata - new_york == gap


@pytest.mark.parametrize("bad", ["Not/AZone", "UTC -c search_path=evil", "", None])
def test_a_bad_time_zone_falls_back_to_utc(bad):
    # The time zone comes from the browser, so the app never trusts it as is
    assert safe_timezone(bad) == "UTC"


def test_a_real_time_zone_is_kept():
    assert safe_timezone("America/New_York") == "America/New_York"


def test_the_database_connection_refuses_a_bad_time_zone():
    with pytest.raises(ValueError):
        get_engine(TEST_DB_NAME, timezone="UTC -c search_path=evil")
