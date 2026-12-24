import logging
import time
from pathlib import Path
from urllib.parse import urlencode

import streamlit as st
import streamlit.web.server.starlette.starlette_auth_routes as streamlit_auth
from langchain_core.callbacks import BaseCallbackHandler

from sql_agent.agent import (
    ask_agent,
    build_agent,
    chat_belongs_to,
    get_approval_requests,
    load_chat,
    log,
    resume_agent,
    user_thread_id,
)
from sql_agent.config import GROQ_MODEL, safe_timezone
from sql_agent.db import get_engine
from sql_agent.memory import open_memory
from sql_agent.users import LoginError, get_or_create_user

# The Groq models that can call tools, for the sidebar picker.
# The default (GROQ_MODEL from .env, or gpt-oss-120b) is always in the list.
MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
if GROQ_MODEL not in MODELS:
    MODELS.insert(0, GROQ_MODEL)


# The agents' chat memory, saved in Postgres so a restart doesn't forget chats.
# One for the whole app (a few shared connections), as the limited user.
@st.cache_resource
def get_memory():
    return open_memory()


# Streamlit runs this whole file again every time the user does something
# (sends a message, clicks a button). cache_resource makes sure we only build
# each agent once, and keeps one agent per user, model and time zone.
# While it builds, show a friendly line instead of Streamlit's "Running get_agent(...)".
@st.cache_resource(show_spinner="Getting Taskbot ready...")
def get_agent(user_id, model, timezone):
    return build_agent(user_id, checkpointer=get_memory(), model=model, timezone=timezone)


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

# Colors and fonts are in .streamlit/config.toml. This CSS does what the theme can't.
# The names are Streamlit's own (data-testid); recheck them after upgrading Streamlit.
st.html("""<style>
/* Hide the "running" icon in the top right: the spinner in the chat shows work */
[data-testid='stStatusWidget'] {display: none}
/* The user's messages sit on the right, like in other chat apps */
[data-testid='stChatMessage']:has([data-testid='stChatMessageAvatarUser']) {
  flex-direction: row-reverse; background: #F4F3F0;
}
[data-testid='stChatMessage']:has([data-testid='stChatMessageAvatarUser'])
  [data-testid='stChatMessageContent'] {text-align: right}
/* Less empty space above the top bar */
[data-testid='stMainBlockContainer'] {padding-top: 2rem}
</style>""")

# Chat bubbles: the app's check mark for Taskbot, a person for the user
AVATARS = {"assistant": ":material/task_alt:", "user": ":material/person:"}


def bubble(role):
    return st.chat_message(role, avatar=AVATARS[role])


def welcome(title, text):
    # The big centered heading on the login page and the empty chat
    st.title(title, text_alignment="center")
    st.markdown(text, text_alignment="center")

# ---------- Login ----------
# Nothing below this runs until someone has logged in. st.login sends them to
# Cognito's login page (email + password) and back. The settings are in
# .streamlit/secrets.toml, which is never committed.
if not st.user.get("is_logged_in", False):  # missing = not logged in
    # Forget everything from a previous login in this tab (user id, chat, pending
    # approvals), so the next person to log in can never inherit it
    st.session_state.clear()
    welcome(":material/task_alt: Taskbot", "Manage your to-dos in plain words. Log in or sign up with your email.")
    _, middle, _ = st.columns([2, 1, 2])
    middle.button("Log in", on_click=st.login, args=["cognito"], type="primary", width="stretch")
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
    # Runs on "New chat"
    st.session_state.chat_history = []
    st.session_state.pending = []
    st.session_state.thread_id = user_thread_id(st.session_state.user_id)
    st.query_params["chat"] = st.session_state.thread_id
    log.info(
        "user %s started a new chat (%s)",
        st.session_state.user_id,
        st.session_state.model,
    )


def switch_model():
    # The chat is saved in the database, not in one model's agent, so the newly
    # picked model carries on with the same chat
    log.info("user %s switched to %s", st.session_state.user_id, st.session_state.model)


# ---------- Top bar: name, model, new chat, account ----------
# Model and New chat are off while a change waits for approval: that pause belongs to this chat
waiting = bool(st.session_state.get("pending"))
name, model, new_chat, account = st.columns([4, 3, 2, 1], vertical_alignment="center")
name.markdown("#### :material/task_alt: Taskbot")
model.selectbox(
    "Model",
    MODELS,
    index=MODELS.index(GROQ_MODEL),
    key="model",
    on_change=switch_model,
    disabled=waiting,
    label_visibility="collapsed",
    help="The new model carries on with this chat.",
)
new_chat.button("New chat", icon=":material/add:", on_click=start_new_chat, disabled=waiting)
with account.popover("", icon=":material/account_circle:", help="Account"):
    # st.text, not st.markdown: Markdown turns an email address into a "send mail" link
    st.caption("Logged in as")
    st.text(st.user.get("email"))
    st.button("Log out", on_click=st.logout)

# Task times are shown in the browser's time zone (checked first: it comes from the browser)
agent = get_agent(st.session_state.user_id, st.session_state.model, safe_timezone(st.context.timezone))

# The chat in this tab. Its id is kept in the page address (?chat=...), so after a
# refresh, or when the app restarts, the same chat is found in memory and shown again,
# with any change still waiting for approval. Only the logged-in user's own chat is
# opened: a link to someone else's chat starts a new one instead.
if "thread_id" not in st.session_state:
    saved_chat = st.query_params.get("chat")
    if chat_belongs_to(saved_chat, st.session_state.user_id):
        st.session_state.thread_id = saved_chat
        st.session_state.chat_history, st.session_state.pending = load_chat(agent, saved_chat)
        log.info("user %s reopened a saved chat", st.session_state.user_id)
    else:
        st.session_state.thread_id = user_thread_id(st.session_state.user_id)
    st.query_params["chat"] = st.session_state.thread_id

# Things we want to keep for this browser tab between reruns
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

# Changes the agent is waiting for the user to approve (empty when it isn't waiting)
if "pending" not in st.session_state:
    st.session_state.pending = []


# What the progress line says while the agent runs each tool
TOOL_STEPS = {
    "list_tasks": "Querying your tasks...",
    "add_task": "Adding your task...",
    "update_task": "Updating your task...",
    "delete_task": "Deleting your task...",
    "restore_task": "Restoring your task...",
    "task_history": "Checking the task's history...",
}


class ShowProgress(BaseCallbackHandler):
    # LangChain calls these while the agent runs, so the progress line can say
    # what it is really doing: which tool it runs, then that it's writing the answer.
    run_inline = True  # run in Streamlit's own thread, so it is allowed to update the page

    def __init__(self, status):
        self.status = status

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.status.update(label=TOOL_STEPS.get(serialized.get("name"), "Working on it..."))

    def on_tool_end(self, output, **kwargs):
        self.status.update(label="Writing the answer...")


def run_with_progress(first_step, run):
    # Show a progress line in a reply bubble while run(callbacks) works, then the answer
    with bubble("assistant"):
        progress = st.empty()
        with progress.status(first_step) as status:
            result = run([ShowProgress(status)])
        progress.empty()  # the line goes away once the agent is done
        handle_result(result)


# Ready-made questions on the empty chat. Clicking one asks it, as if typed.
STARTERS = ["List my tasks", "What's still pending?", "What did I finish this week?"]


def ask_starter(question):
    st.session_state.starter = question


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
    bubble(message["role"]).markdown(message["content"])

# A new chat starts with a welcome and the ready-made questions.
# It's drawn in a placeholder, so it can be cleared once a question is asked.
intro = st.empty()
if not st.session_state.chat_history and not st.session_state.pending:
    with intro.container():
        st.write("")
        welcome("What's on your list today?", "Add, find, update or finish to-dos in plain words. Nothing changes until you approve it.")
        for column, question in zip(st.columns(len(STARTERS)), STARTERS):
            column.button(question, on_click=ask_starter, args=[question], width="stretch")

# If the agent is waiting, show what it wants to do and two buttons
if st.session_state.pending:
    with bubble("assistant"):
        st.markdown("**I need your approval before making these changes:**")
        for request in st.session_state.pending:
            st.markdown(f"- {request['description']}")

        left, right = st.columns(2)
        approved = left.button("✅ Approve", type="primary", width="stretch")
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

        run_with_progress(
            "Working on it...",
            lambda callbacks: resume_agent(agent, decisions, st.session_state.thread_id, callbacks),
        )

        st.rerun()  # redraw the page with the new messages

# The chat box is turned off while the agent is waiting for an answer
user_query = st.chat_input(
    "What are you up to?", disabled=bool(st.session_state.pending)
) or st.session_state.pop("starter", None)

if user_query:
    intro.empty()
    st.session_state.chat_history.append({"role": "user", "content": user_query})
    bubble("user").markdown(user_query)
    log.info(
        "user %s asked (%s): %s",
        st.session_state.user_id,
        st.session_state.model,
        user_query,
    )

    # We only send the new message.
    # The agent finds the earlier ones in its memory using the thread_id.
    run_with_progress(
        "Reading your question...",
        lambda callbacks: ask_agent(agent, user_query, st.session_state.thread_id, callbacks),
    )

    st.rerun()  # redraw the page: either the answer or the approval buttons
