import os

from dotenv import load_dotenv
from sqlalchemy import URL

load_dotenv()

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


def get_db_url(db_name: str | None = None) -> URL:
    """Build the Postgres URL from .env. Pass db_name to use a different database (e.g. for tests)."""
    return URL.create(
        drivername="postgresql+psycopg2",
        username=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=db_name or os.getenv("DB_NAME"),
    )
