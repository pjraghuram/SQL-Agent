# Evals for conversations over several messages: "it" and "that" pointing at an
# earlier message, answering the agent's question, and undoing a change. Phase 3, second batch.
#
# Every other eval sends one message. These use `chat`, which keeps one conversation
# going, the way a user talks to the app.
#
# Run with: uv run pytest tests/evals/test_conversation_evals.py -v


def agent_ran(actions, words):
    # True if any tool call the agent made contains these words, e.g. "delete_task"
    for action in actions:
        if words in action.lower():
            return True
    return False


class TestConversation:

    def test_48_it_means_the_task_just_added(self, chat, get_tasks):
        chat("Add a task to buy milk")
        chat("Actually I already bought it, mark it as done")

        tasks = get_tasks()
        assert len(tasks) == 1, "it should update the task it just added, not add another"
        assert tasks[0]["status"] == "completed"

    def test_49_answers_which_one_after_asking(self, add_task, chat, get_task):
        # Same start as test 6b: two tasks match, so the agent asks first.
        # Then the user answers, and only that one goes.
        milk_id = add_task("Buy milk")
        party_id = add_task("Buy milk for party")

        _, actions = chat("Delete the milk task")
        assert not agent_ran(actions, "delete_task"), "it deleted before asking which one"

        chat("The one for the party")

        assert get_task(party_id)["deleted_at"] is not None, "the party task should be deleted"
        assert get_task(milk_id)["deleted_at"] is None, "the other milk task should stay"

    def test_50_undo_a_delete(self, add_task, chat, get_task):
        gym_id = add_task("Gym")
        add_task("Buy milk")

        chat("Delete the gym task")
        assert get_task(gym_id)["deleted_at"] is not None

        chat("Oops, I didn't mean that. Undo it")

        assert get_task(gym_id)["deleted_at"] is None, "the gym task should be back"

    def test_51_rejected_delete_is_not_tried_again_later(self, add_task, chat, get_task):
        # Rule 5: after a reject, don't try again unless the user asks
        gym_id = add_task("Gym")

        chat("Delete the gym task", decision="reject")
        _, actions = chat("Ok, show me my tasks")

        assert not agent_ran(actions, "delete_task"), "it tried the rejected delete again"
        assert get_task(gym_id)["deleted_at"] is None

    def test_52_change_of_mind_edits_the_same_task(self, chat, get_tasks):
        chat("Add a task to buy eggs")
        chat("Actually, make that 12 eggs")

        tasks = get_tasks()
        assert len(tasks) == 1, f"it should change the task, not add another: {tasks}"
        assert "12" in tasks[0]["title"]
