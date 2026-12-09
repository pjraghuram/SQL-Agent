import os

import streamlit as st
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import text

from sql_agent.agent import (
    ask_agent,
    build_agent,
    get_approval_requests,
    new_thread_id,
    resume_agent,
)
from sql_agent.db import get_engine


# Streamlit runs this whole file again every time the user does something
# (sends a message, clicks a button). cache_resource makes sure we only build
# each user's agent once, and keeps one agent per user_id.
@st.cache_resource
def get_agent(user_id):
    return build_agent(user_id, checkpointer=InMemorySaver())


# TEMPORARY until login is added: act as the owner from .env (OWNER_EMAIL).
# Login will replace this with the user who signed in.
@st.cache_resource
def get_owner_id():
    email = (os.getenv("OWNER_EMAIL") or "").strip().lower()
    with get_engine().connect() as conn:
        owner_id = conn.execute(
            text("SELECT id FROM users WHERE email = :email"), {"email": email}
        ).scalar()
    if owner_id is None:
        raise RuntimeError("Set OWNER_EMAIL in .env and run: uv run python -m sql_agent.setup_db")
    return owner_id


agent = get_agent(get_owner_id())

# Things we want to keep for this browser tab between reruns
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

# Each tab gets its own id, so the agent keeps separate memory for each user
if "thread_id" not in st.session_state:
    st.session_state.thread_id = new_thread_id()

# Changes the agent is waiting for the user to approve (empty when it isn't waiting)
if "pending" not in st.session_state:
    st.session_state.pending = []


def handle_result(result):
    # After the agent runs, it has either finished or paused for approval
    requests = get_approval_requests(result)
    if requests:
        st.session_state.pending = requests
    else:
        answer = result["messages"][-1].content
        st.session_state.chat_history.append({"role": "assistant", "content": answer})


st.subheader("Taskbot - Manage your To-Dos")

# Show the earlier messages again (the page is redrawn on every rerun)
for message in st.session_state.chat_history:
    st.chat_message(message["role"]).markdown(message["content"])

# If the agent is waiting, show what it wants to do and two buttons
if st.session_state.pending:
    with st.chat_message("assistant"):
        st.markdown("**I need your approval before making these changes:**")
        for request in st.session_state.pending:
            st.markdown(f"- {request['description']}")

        left, right = st.columns(2)
        approved = left.button("✅ Approve", width="stretch")
        rejected = right.button("❌ Reject", width="stretch")

    if approved or rejected:
        if approved:
            decision = {"type": "approve"}
            note = "✅ Approved"
        else:
            decision = {"type": "reject", "message": "The user rejected this change."}
            note = "❌ Rejected"

        # Keep a record of the decision in the chat
        changes = ", ".join(request["description"] for request in st.session_state.pending)
        st.session_state.chat_history.append({"role": "user", "content": f"{note}: {changes}"})

        # One answer for each change it asked about, in the same order
        decisions = [decision] * len(st.session_state.pending)
        st.session_state.pending = []

        with st.spinner("Processing..."):
            result = resume_agent(agent, decisions, st.session_state.thread_id)
        handle_result(result)

        st.rerun()  # redraw the page with the new messages

# The chat box is turned off while the agent is waiting for an answer
user_query = st.chat_input("What are you up to?", disabled=bool(st.session_state.pending))

if user_query:
    st.session_state.chat_history.append({"role": "user", "content": user_query})
    st.chat_message("user").markdown(user_query)

    with st.spinner("Processing..."):
        # We only send the new message.
        # The agent finds the earlier ones in its memory using the thread_id.
        result = ask_agent(agent, user_query, st.session_state.thread_id)
    handle_result(result)

    st.rerun()  # redraw the page: either the answer or the approval buttons
