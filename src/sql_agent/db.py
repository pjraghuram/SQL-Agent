from sqlalchemy import create_engine, text

from sql_agent.config import get_db_url

# The tasks table. The tests use this too, so keep it in one place.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS daily_tasks(
    id          SERIAL PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT CHECK(status IN ('pending','in_progress','completed')) DEFAULT 'pending',
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def get_engine(db_name=None):
    # Connect to the database and make sure the tasks table exists
    engine = create_engine(get_db_url(db_name))

    with engine.begin() as conn:
        conn.execute(text(SCHEMA_SQL))

    return engine
