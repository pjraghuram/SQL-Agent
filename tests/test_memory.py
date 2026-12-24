# Checks the chat memory (memory.py): conversations are saved in Postgres by the
# limited user, so they survive a restart of the app. No AI here: a tiny graph
# that echoes the message stands in for the agent.
#
# Run with: uv run pytest tests/test_memory.py -v

import asyncio
import uuid

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, MessagesState, StateGraph
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from sql_agent.db import get_engine
from sql_agent.memory import open_memory
from sql_agent.setup_db import TEST_DB_NAME, setup


@pytest.fixture(scope="module", autouse=True)
def set_up_database():
    setup(TEST_DB_NAME)


def echo_graph(memory):
    # Stands in for the agent: answers "echo: <message>" and saves the chat in memory
    def echo(state):
        return {"messages": [AIMessage(f"echo: {state['messages'][-1].content}")]}

    graph = StateGraph(MessagesState)
    graph.add_node("echo", echo)
    graph.add_edge(START, "echo")
    return graph.compile(checkpointer=memory)


def test_a_conversation_survives_a_restart():
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}

    # The app runs the agent with ainvoke inside asyncio.run, so do the same here
    memory = open_memory(TEST_DB_NAME)
    asyncio.run(echo_graph(memory).ainvoke({"messages": [("user", "hi")]}, config))
    memory.conn.close()  # the app stops

    memory = open_memory(TEST_DB_NAME)  # the app starts again
    state = asyncio.run(echo_graph(memory).aget_state(config))
    memory.conn.close()

    assert [message.content for message in state.values["messages"]] == ["hi", "echo: hi"]


def test_chats_are_kept_apart():
    memory = open_memory(TEST_DB_NAME)
    graph = echo_graph(memory)
    first = {"configurable": {"thread_id": str(uuid.uuid4())}}
    second = {"configurable": {"thread_id": str(uuid.uuid4())}}
    asyncio.run(graph.ainvoke({"messages": [("user", "first chat")]}, first))

    state = asyncio.run(graph.aget_state(second))
    memory.conn.close()

    assert state.values == {}  # nothing from the first chat


@pytest.mark.parametrize(
    "sql",
    ["DELETE FROM checkpoints", "TRUNCATE checkpoint_writes", "DROP TABLE checkpoint_blobs"],
)
def test_limited_user_cannot_delete_memory(sql):
    engine = get_engine(TEST_DB_NAME)  # the limited user, same as the app
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        with engine.begin() as conn:
            conn.execute(text(sql))
    engine.dispose()
