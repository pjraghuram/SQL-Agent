import os

from dotenv import load_dotenv
from sqlalchemy import URL

# Load the values from the .env file
load_dotenv()

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


def get_db_url(db_name=None):
    # By default we use the database from .env.
    # The tests pass in a different name so they don't touch the real data.
    if db_name is None:
        db_name = os.getenv("DB_NAME")

    # URL.create handles special characters in the password (like @ or :)
    return URL.create(
        drivername="postgresql+psycopg2",
        username=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=db_name,
    )
