# The agent's chat memory, kept in Postgres instead of in the app's RAM, so an
# update or restart of the app doesn't forget open conversations (including a
# change that is waiting for approval).
#
# LangGraph saves each chat (by its thread id) in its own tables: checkpoints,
# checkpoint_blobs, checkpoint_writes (and checkpoint_migrations for its version).
# setup_db.py creates them as the admin user; the app only reads, adds and changes rows.

import asyncio

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from sql_agent.config import get_db_url

# The settings LangGraph's Postgres saver needs on every connection
CONNECTION_SETTINGS = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}


def conninfo(db_name=None, admin=False):
    # The same database and user as the rest of the app, written the way psycopg wants it
    url = get_db_url(db_name, admin).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


class PostgresMemory(PostgresSaver):
    # The app runs the agent with ainvoke inside asyncio.run (the MCP tools are async),
    # and every asyncio.run starts a new event loop. LangGraph's async saver keeps its
    # connections tied to one loop, so it would break on the second message. Instead we
    # use the normal saver, whose connection pool works from any thread, and run its
    # methods in a worker thread when the agent asks for them asynchronously.

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        found = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for checkpoint in found:
            yield checkpoint

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        return await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)


def open_memory(db_name=None):
    # Connects as the limited user. A few connections are shared by everyone using the app.
    pool = ConnectionPool(
        conninfo(db_name), min_size=1, max_size=5, kwargs=CONNECTION_SETTINGS, open=True
    )
    return PostgresMemory(pool)


def create_memory_tables(db_name):
    # Run by setup_db.py as the admin user: the limited user can't create tables.
    # Safe to run again; it also upgrades the tables after a LangGraph update.
    with psycopg.connect(conninfo(db_name, admin=True), **CONNECTION_SETTINGS) as conn:
        PostgresSaver(conn).setup()
