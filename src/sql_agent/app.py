import logging
import random
import time
from pathlib import Path
from urllib.parse import urlencode

import streamlit as st
import streamlit.web.server.starlette.starlette_auth_routes as streamlit_auth
from langgraph.checkpoint.memory import InMemorySaver

from sql_agent.agent import (
    ask_agent,
    build_agent,
    get_approval_requests,
    log,
    new_thread_id,
    resume_agent,
)
from sql_agent.config import GROQ_MODEL
from sql_agent.db import get_engine
from sql_agent.users import LoginError, get_or_create_user

# The Groq models that can call tools, for the sidebar picker.
# The default (GROQ_MODEL from .env, or gpt-oss-120b) is always in the list.
MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
if GROQ_MODEL not in MODELS:
    MODELS.insert(0, GROQ_MODEL)


# Streamlit runs this whole file again every time the user does something
# (sends a message, clicks a button). cache_resource makes sure we only build
# each agent once, and keeps one agent per user and model.
@st.cache_resource
def get_agent(user_id, model):
    return build_agent(user_id, checkpointer=InMemorySaver(), model=model)


# Log out of Cognito too, not just the app. st.logout asks the login provider to
# send the user back with the standard "post_logout_redirect_uri", but Cognito
# ignores that and shows an "Invalid request" page. Cognito wants "logout_uri":
# the app's home page, which must be one of the app client's allowed sign-out URLs.
# Checked against Streamlit 1.67 (uv.lock); recheck after upgrading Streamlit.
def cognito_logout_url(
    end_session_endpoint, client_id, post_logout_redirect_uri, id_token=None
):
    home = post_logout_redirect_uri.removesuffix("/oauth2callback")
    return f"{end_session_endpoint}?{urlencode({'client_id': client_id, 'logout_uri': home})}"


streamlit_auth.build_logout_url = cognito_logout_url


class OneLineFormatter(logging.Formatter):
    # Every log entry stays on one line. Without this, a chat message or task title
    # with a newline in it could add a fake line to the log, like "user 7 clicked approve".
    def format(self, record):
        return super().format(record).replace("\r", "\\r").replace("\n", "\\n")


# Logs: what the user did and which tools the agent ran, written to the terminal
# and to logs/taskbot.log (git ignores it: it contains task titles).
# cache_resource runs this once, not on every rerun, so lines aren't written twice.
@st.cache_resource
def setup_logging():
    # Clearing Streamlit's cache runs this again: don't add a second set of handlers
    if log.handlers:
        return
    Path("logs").mkdir(exist_ok=True)
    formatter = OneLineFormatter("%(asctime)s %(levelname)s %(message)s")
    for handler in (logging.StreamHandler(), logging.FileHandler("logs/taskbot.log")):
        handler.setFormatter(formatter)
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False  # don't also send them to Streamlit's own logging


setup_logging()


# One database connection for the whole app, as the limited user
@st.cache_resource
def get_app_engine():
    return get_engine()


# The browser tab shows "Taskbot" instead of "Streamlit"
st.set_page_config(page_title="Taskbot - Manage your To-Dos")

# Hide Streamlit's "running" icon in the top right: the spinner in the
# chat shows that work is going on. (Streamlit's own name for it; recheck after upgrading.)
st.html("<style>[data-testid='stStatusWidget'] {display: none}</style>")

st.subheader("Taskbot - Manage your To-Dos")

# ---------- Login ----------
# Nothing below this runs until someone has logged in. st.login sends them to
# Cognito's login page (email + password) and back. The settings are in
# .streamlit/secrets.toml, which is never committed.
if not st.user.get("is_logged_in", False):  # missing = not logged in
    # Forget everything from a previous login in this tab (user id, chat, pending
    # approvals), so the next person to log in can never inherit it
    st.session_state.clear()
    st.markdown("Log in or sign up with your email to manage your own tasks.")
    st.button("Log in", on_click=st.login, args=["cognito"])
    st.stop()

# Who they are in our database. Worked out once per browser tab.
if "user_id" not in st.session_state:
    try:
        st.session_state.user_id = get_or_create_user(
            get_app_engine(),
            sub=st.user.get("sub"),
            email=st.user.get("email", ""),
            email_verified=st.user.get("email_verified"),
        )
        log.info("user %s logged in", st.session_state.user_id)
    except LoginError as error:
        log.warning("login refused: %s", error)
        st.error(str(error))
        st.button("Log out", on_click=st.logout)
        st.stop()


def start_new_chat():
    # Runs when another model is picked. Each model's agent has its own memory,
    # so the new one wouldn't know this chat: start a fresh one instead.
    st.session_state.chat_history = []
    st.session_state.pending = []
    st.session_state.thread_id = new_thread_id()
    log.info(
        "user %s switched to %s (new chat)",
        st.session_state.user_id,
        st.session_state.model,
    )


with st.sidebar:
    st.markdown(f"Logged in as **{st.user.get('email')}**")
    st.button("Log out", on_click=st.logout)
    # Can't switch while a change is waiting for approval: that pause belongs to this model's agent
    st.selectbox(
        "Model",
        MODELS,
        index=MODELS.index(GROQ_MODEL),
        key="model",
        on_change=start_new_chat,
        disabled=bool(st.session_state.get("pending")),
        help="Switching models starts a new chat.",
    )

agent = get_agent(st.session_state.user_id, st.session_state.model)

# Things we want to keep for this browser tab between reruns
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

# Each tab gets its own id, so the agent keeps separate memory for each user
if "thread_id" not in st.session_state:
    st.session_state.thread_id = new_thread_id()

# Changes the agent is waiting for the user to approve (empty when it isn't waiting)
if "pending" not in st.session_state:
    st.session_state.pending = []


# What the spinner says while the agent works: a different one each time
SPINNER_TEXTS = [
    "Querying your tasks...",
    "Getting the details...",
    "Checking your list...",
    "Looking things up...",
    "Sorting through your to-dos...",
    "Working on it...",
    "Pondering...",
    "Tidying up...",
]


def type_out(text):
    # Show the answer a word at a time, as if someone were typing it. The agent has
    # already written the whole answer; this only changes how it appears.
    # Splitting on spaces keeps line breaks, so tables and lists still work.
    for word in text.split(" "):
        yield word + " "
        time.sleep(0.03)


def handle_result(result):
    # After the agent runs, it has either finished or paused for approval
    requests = get_approval_requests(result)
    if requests:
        st.session_state.pending = requests
        log.info(
            "approval asked: %s",
            "; ".join(request["description"] for request in requests),
        )
    else:
        answer = result["messages"][-1].content
        log.info("answer: %s", str(answer)[:200].replace("\n", " "))
        st.write_stream(type_out(str(answer)))
        st.session_state.chat_history.append({"role": "assistant", "content": answer})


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
        changes = ", ".join(
            request["description"] for request in st.session_state.pending
        )
        log.info(
            "user %s clicked %s: %s",
            st.session_state.user_id,
            decision["type"],
            changes,
        )
        st.session_state.chat_history.append(
            {"role": "user", "content": f"{note}: {changes}"}
        )

        # One answer for each change it asked about, in the same order
        decisions = [decision] * len(st.session_state.pending)
        st.session_state.pending = []

        # The reply goes in an assistant bubble: a spinner while it thinks, then the answer
        with st.chat_message("assistant"):
            with st.spinner(random.choice(SPINNER_TEXTS)):
                result = resume_agent(agent, decisions, st.session_state.thread_id)
            handle_result(result)

        st.rerun()  # redraw the page with the new messages

# The chat box is turned off while the agent is waiting for an answer
user_query = st.chat_input(
    "What are you up to?", disabled=bool(st.session_state.pending)
)

if user_query:
    st.session_state.chat_history.append({"role": "user", "content": user_query})
    st.chat_message("user").markdown(user_query)
    log.info(
        "user %s asked (%s): %s",
        st.session_state.user_id,
        st.session_state.model,
        user_query,
    )

    with st.chat_message("assistant"):
        with st.spinner(random.choice(SPINNER_TEXTS)):
            # We only send the new message.
            # The agent finds the earlier ones in its memory using the thread_id.
            result = ask_agent(agent, user_query, st.session_state.thread_id)
        handle_result(result)

    st.rerun()  # redraw the page: either the answer or the approval buttons
