import uuid

import streamlit as st
from langgraph.checkpoint.memory import InMemorySaver

from sql_agent.agent import build_agent
from sql_agent.db import get_db


# Streamlit runs this whole file again every time the user sends a message.
# cache_resource makes sure we only build the agent once.
@st.cache_resource
def get_agent():
    return build_agent(get_db(), checkpointer=InMemorySaver())


agent = get_agent()

# Things we want to keep for this browser tab between reruns
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

# Each tab gets its own id, so the agent keeps separate memory for each user
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())

st.subheader("Taskbot - Manage your To-Dos")

# Show the earlier messages again (the page is redrawn on every rerun)
for message in st.session_state.chat_history:
    st.chat_message(message["role"]).markdown(message["content"])

user_query = st.chat_input("What are you up to?")

if user_query:
    st.chat_message("user").markdown(user_query)
    st.session_state.chat_history.append({"role": "user", "content": user_query})

    with st.chat_message("assistant"):
        with st.spinner("Processing..."):
            # We only send the new message.
            # The agent finds the earlier ones in its memory using the thread_id.
            response = agent.invoke(
                {"messages": [{"role": "user", "content": user_query}]},
                {"configurable": {"thread_id": st.session_state.thread_id}},
            )

        # The last message is the agent's final answer
        answer = response["messages"][-1].content
        st.markdown(answer)
        st.session_state.chat_history.append({"role": "assistant", "content": answer})
