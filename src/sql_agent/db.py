from sqlalchemy import create_engine

from sql_agent.config import get_db_url, safe_timezone

# The tables. setup_db.py creates them, and the tests use them too.
#
# users        - one row per person who can log in. Tasks point to users.id,
#                not to the email, because emails can change and get reused.
# daily_tasks  - the tasks as they are right now
# task_history - every version of every task (SCD Type 2 style):
#                a full copy of the task each time it changes, with the time
#                range it was valid for. The current version has valid_to = NULL.
#
# The "IF NOT EXISTS" parts mean this can be run again safely, and it also
# upgrades an older database that doesn't have deleted_at or task_history yet.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users(
    id          SERIAL PRIMARY KEY,
    -- The login provider's permanent id for this person. Empty until their
    -- first login, so setup_db.py can create the owner of existing tasks early.
    cognito_sub TEXT UNIQUE,
    -- Stored in lowercase only, so Raghu@x.com and raghu@x.com can't be two accounts
    email       TEXT UNIQUE NOT NULL CHECK (email = lower(email)),
    created_at  TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_tasks(
    id          SERIAL PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT CHECK(status IN ('pending','in_progress','completed')) DEFAULT 'pending',
    created_at  TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    deleted_at  TIMESTAMPTZ
);

-- deleted_at: NULL means the task is active, a date means it was deleted (soft delete)
ALTER TABLE daily_tasks ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

-- user_id: who the task belongs to. setup_db.py makes it required (NOT NULL)
-- after giving tasks from before users existed an owner.
ALTER TABLE daily_tasks ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id);
CREATE INDEX IF NOT EXISTS daily_tasks_user_id ON daily_tasks (user_id);

CREATE TABLE IF NOT EXISTS task_history(
    history_id  SERIAL PRIMARY KEY,
    task_id     INTEGER NOT NULL REFERENCES daily_tasks(id),
    version     INTEGER NOT NULL,

    -- a full copy of the task at that moment
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT,
    deleted_at  TIMESTAMPTZ,

    change_type TEXT NOT NULL CHECK(change_type IN ('created','updated','deleted','restored')),
    valid_from  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    valid_to    TIMESTAMPTZ,
    is_current  BOOLEAN NOT NULL DEFAULT TRUE,

    UNIQUE (task_id, version)
);

-- Each task can only have one current version
CREATE UNIQUE INDEX IF NOT EXISTS one_current_version ON task_history (task_id) WHERE is_current;

-- Times are stored with their time zone (TIMESTAMPTZ), so each user can be shown
-- them in their own. Older databases stored the clock time without one: convert those
-- columns, reading the old times in the database's own time zone (New York on a
-- laptop, UTC on AWS). A column that is already converted is left alone.
DO $$
DECLARE col RECORD;
BEGIN
    FOR col IN
        SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN ('users', 'daily_tasks', 'task_history')
          AND data_type = 'timestamp without time zone'
    LOOP
        EXECUTE format('ALTER TABLE %I ALTER COLUMN %I TYPE TIMESTAMPTZ', col.table_name, col.column_name);
    END LOOP;
END $$;
"""

# The trigger that fills in task_history.
# Postgres runs it by itself after every INSERT or UPDATE on daily_tasks,
# so history can't be skipped, even by someone typing SQL by hand.
#
# SECURITY DEFINER means the function runs with the rights of the user who
# created it (the admin), so it can write to task_history even though the
# app's user is only allowed to read it.
HISTORY_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION record_task_history() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    change       TEXT;
    next_version INTEGER;
BEGIN
    -- An UPDATE that didn't change any of the copied columns doesn't need a new version
    -- (giving an old task an owner changes user_id, but nothing the history shows)
    IF TG_OP = 'UPDATE'
       AND (OLD.title, OLD.description, OLD.status, OLD.deleted_at)
           IS NOT DISTINCT FROM (NEW.title, NEW.description, NEW.status, NEW.deleted_at) THEN
        RETURN NEW;
    END IF;

    -- Work out what kind of change this was
    IF TG_OP = 'INSERT' THEN
        change := 'created';
    ELSIF OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL THEN
        change := 'deleted';
    ELSIF OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS NULL THEN
        change := 'restored';
    ELSE
        change := 'updated';
    END IF;

    -- Close the old version: it was valid until now
    UPDATE task_history
    SET valid_to = NOW(), is_current = FALSE
    WHERE task_id = NEW.id AND is_current;

    -- Add the new version
    SELECT COALESCE(MAX(version), 0) + 1 INTO next_version
    FROM task_history WHERE task_id = NEW.id;

    INSERT INTO task_history (task_id, version, title, description, status, deleted_at, change_type, valid_from)
    VALUES (NEW.id, next_version, NEW.title, NEW.description, NEW.status, NEW.deleted_at, change, NOW());

    RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER task_history_trigger
AFTER INSERT OR UPDATE ON daily_tasks
FOR EACH ROW EXECUTE FUNCTION record_task_history();

-- Tasks that existed before history was added get a first version,
-- so every task has a history to show
INSERT INTO task_history (task_id, version, title, description, status, deleted_at, change_type, valid_from)
SELECT id, 1, title, description, status, deleted_at, 'created', COALESCE(created_at, NOW())
FROM daily_tasks
WHERE id NOT IN (SELECT task_id FROM task_history);
"""


def get_engine(db_name=None, admin=False, timezone=None):
    # Connect to the database. The app always uses the limited user (admin=False).
    # The tables aren't created here, because the limited user isn't
    # allowed to create tables. Run setup_db.py once to create them.
    url = get_db_url(db_name, admin)
    if timezone is None:
        return create_engine(url)

    # Ask Postgres to give every time in this time zone (the MCP server passes the user's).
    # The name goes into the connection settings, so only a real time zone is allowed.
    if safe_timezone(timezone) != timezone:
        raise ValueError(f"Not a time zone: {timezone!r}")
    return create_engine(url, connect_args={"options": f"-c timezone={timezone}"})
