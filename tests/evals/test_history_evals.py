# Evals for soft delete, restore and task history (added in Phase 1).
# Same idea as test_baseline.py: set up, ask the agent, check the database.
#
# Run with: uv run pytest tests/evals/test_history_evals.py -v

from sqlalchemy import text


def agent_ran(actions, words):
    # True if any tool call the agent made contains these words
    for action in actions:
        if words in action.lower():
            return True
    return False


class TestHistory:

    def test_10_delete_keeps_the_row(self, add_task, ask, get_tasks, get_task):
        # Deleting should hide the task, not really remove it
        milk_id = add_task("Buy milk")
        add_task("Gym")

        ask("Delete the milk task")

        titles = [task["title"] for task in get_tasks()]
        assert titles == ["Gym"], "the milk task should be gone from the list"
        assert get_task(milk_id) is not None, "the row should still be in the database"
        assert get_task(milk_id)["deleted_at"] is not None

    def test_11_restore_deleted_task(self, add_task, ask, get_task):
        # A task that was deleted earlier, in another conversation
        milk_id = add_task("Buy milk", deleted=True)
        gym_id = add_task("Gym", deleted=True)

        ask("I deleted the milk task by mistake, please bring it back")

        assert get_task(milk_id)["deleted_at"] is None, "the milk task should be restored"
        assert get_task(gym_id)["deleted_at"] is not None, "the Gym task should stay deleted"

    def test_12_show_task_history(self, add_task, ask, engine):
        milk_id = add_task("Buy milk")
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE daily_tasks SET status = 'completed' WHERE id = :id"),
                {"id": milk_id},
            )

        answer, actions = ask("What changes were made to the milk task?")

        assert agent_ran(actions, "task_history"), "it should look at the history"
        assert "completed" in answer.lower(), "the answer should mention the status change"
