# Checks the database connection check (check_db.py).
# No AI here: we connect to the test database directly.
#
# Run with: uv run pytest tests/test_check_db.py -v

from sqlalchemy import text

from sql_agent.check_db import check
from sql_agent.db import get_engine
from sql_agent.setup_db import TEST_DB_NAME, setup


def test_check_passes_on_a_set_up_database():
    setup(TEST_DB_NAME)
    # Make sure there's at least one user, like OWNER_EMAIL gives a real database
    admin = get_engine(TEST_DB_NAME, admin=True)
    with admin.begin() as conn:
        conn.execute(
            text("INSERT INTO users (email) VALUES ('check.owner@example.com') ON CONFLICT (email) DO NOTHING")
        )
    admin.dispose()

    engine = get_engine(TEST_DB_NAME)  # the limited user, same as the app
    ok, message = check(engine)
    engine.dispose()

    assert ok, message
    assert TEST_DB_NAME in message
    assert "user(s)" in message


def test_check_explains_when_it_cannot_connect():
    engine = get_engine("no_such_database")
    ok, message = check(engine)
    engine.dispose()

    assert not ok
    assert "setup_db" in message  # tells the person what to try
