import os

from dotenv import load_dotenv
from sqlalchemy import URL

# Load the values from the .env file.
# override=True means .env wins over old values already set in the terminal
# (for example, if .env was changed after the terminal was opened).
load_dotenv(override=True)

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


def get_db_url(db_name=None, admin=False):
    # By default we use the database from .env.
    # The tests pass in a different name so they don't touch the real data.
    if db_name is None:
        db_name = os.getenv("DB_NAME")

    # Two different users:
    #   admin=True  -> the admin user, only for setup and for resetting the test database
    #   admin=False -> the limited user the app uses, which can only work with task rows
    if admin:
        username = os.getenv("DB_ADMIN_USER", "postgres")
        password = os.getenv("DB_ADMIN_PASSWORD")
    else:
        username = os.getenv("DB_USER")
        password = os.getenv("DB_PASSWORD")

    # URL.create handles special characters in the password (like @ or :)
    return URL.create(
        drivername="postgresql+psycopg2",
        username=username,
        password=password,
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=db_name,
    )
