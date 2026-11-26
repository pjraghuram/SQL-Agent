import uuid

import streamlit as st
from langgraph.checkpoint.memory import InMemorySaver

from sql_agent.agent import build_agent
from sql_agent.db import get_db


@st.cache_resource
def get_agent():
    """Build the agent once and reuse it across reruns and browser sessions."""
    return build_agent(get_db(), checkpointer=InMemorySaver())


agent = get_agent()

# Per-browser-session state: chat history and a unique conversation id.
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())

st.subheader("Taskbot - Manage your To-Dos")

for message in st.session_state.chat_history:
    st.chat_message(message["role"]).markdown(message["content"])

user_query = st.chat_input("What are you up to?")

if user_query:
    st.chat_message("user").markdown(user_query)
    st.session_state.chat_history.append({"role": "user", "content": user_query})

    with st.chat_message("assistant"):
        with st.spinner("Processing..."):
            response = agent.invoke(
                {"messages": [{"role": "user", "content": user_query}]},
                {"configurable": {"thread_id": st.session_state.thread_id}},
            )
        result = response["messages"][-1].content
        st.markdown(result)
        st.session_state.chat_history.append({"role": "assistant", "content": result})
