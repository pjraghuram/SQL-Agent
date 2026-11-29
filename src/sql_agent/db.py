from langchain_community.utilities import SQLDatabase
from sqlalchemy import create_engine, text

from sql_agent.config import get_db_url

# The tasks table. The agent's prompt also uses this, so keep it in one place.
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
    engine = create_engine(get_db_url(db_name))

    # Create the table before making the SQLDatabase.
    # SQLDatabase only checks which tables exist once, when it's created,
    # so if we did this the other way round it wouldn't see a new table.
    with engine.begin() as conn:
        conn.execute(text(SCHEMA_SQL))

    return SQLDatabase(engine)
