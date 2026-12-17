# Checks that the app can reach its database, as the limited user.
# Useful after setup, or when a tool suddenly fails ("is the database still there?").
# It only reads, so it's safe to run any time.
#
# Run with:  uv run python -m sql_agent.check_db

import sys

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from sql_agent.db import get_engine


def check(engine):
    # Gives back (ok, message). One query per table the tools need: if the
    # connection, the password, the database or the tables are wrong, this fails.
    try:
        with engine.connect() as conn:
            users = conn.execute(text("SELECT COUNT(*) FROM users")).scalar()
            tasks = conn.execute(text("SELECT COUNT(*) FROM daily_tasks")).scalar()
    except SQLAlchemyError as error:
        # Only the first line of the database's error: the rest is long technical detail
        reason = str(error.orig or error).strip().splitlines()[0]
        return False, (
            f"Can't use the database: {reason}\n"
            "Is PostgreSQL running, are the DB_ values in .env right, "
            "and has `uv run python -m sql_agent.setup_db` been run?"
        )

    return True, (
        f"Connected to {engine.url.database} as {engine.url.username}: "
        f"{users} user(s), {tasks} task(s)."
    )


if __name__ == "__main__":
    engine = get_engine()  # the database in .env, as the limited user, same as the app
    ok, message = check(engine)
    engine.dispose()
    print(message)
    # A non-zero exit code tells a script or an agent that the check failed
    sys.exit(0 if ok else 1)
