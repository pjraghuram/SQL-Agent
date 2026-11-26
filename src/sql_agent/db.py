from langchain_community.utilities import SQLDatabase
from sqlalchemy import create_engine, text

from sql_agent.config import get_db_url

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS daily_tasks(
    id          SERIAL PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT CHECK(status IN ('pending','in_progress','completed')) DEFAULT 'pending',
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db(db_name=None):
    """Connect to the database and make sure the table exists."""
    engine = create_engine(get_db_url(db_name))

    # Create the table first, so SQLDatabase sees it when it looks up tables.
    with engine.begin() as conn:  # commits automatically at the end of the block
        conn.execute(text(SCHEMA_SQL))

    return SQLDatabase(engine)
