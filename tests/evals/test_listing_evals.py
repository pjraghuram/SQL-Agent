# Evals for finding and listing tasks: all of them, by status, by topic,
# an empty list, counting, and deleted tasks. Phase 3, first batch.
#
# These check the agent's answer, because listing changes nothing in the database.
#
# Run with: uv run pytest tests/evals/test_listing_evals.py -v

from datetime import datetime, timedelta


def agent_ran(actions, words):
    # True if any tool call the agent made contains these words, e.g. "list_tasks"
    for action in actions:
        if words in action.lower():
            return True
    return False


class TestListing:

    def test_34_show_all_means_all(self, add_task, ask):
        # Test 5 checks that "show me my tasks" gives the 10 newest.
        # Asking for ALL of them must not stop at 10.
        start = datetime(2026, 1, 1, 9, 0)
        for i in range(1, 16):
            add_task(f"Task {i:02d}", created_at=start + timedelta(minutes=i))

        answer, _ = ask("Show all my tasks")

        missing = [f"Task {i:02d}" for i in range(1, 16) if f"Task {i:02d}" not in answer]
        assert not missing, f"these tasks were left out: {missing}"

    def test_35_only_pending_tasks(self, add_task, ask):
        add_task("Buy milk", status="pending")
        add_task("Gym", status="completed")

        answer, _ = ask("What's still pending?")

        assert "Buy milk" in answer
        assert "Gym" not in answer, "a completed task was listed as pending"

    def test_36_two_statuses_at_once(self, add_task, ask):
        # The tool filters one status at a time, so this needs two calls or one without a filter
        add_task("Buy milk", status="pending")
        add_task("Write report", status="in_progress")
        add_task("Gym", status="completed")

        answer, _ = ask("Show my pending and in-progress tasks")

        assert "Buy milk" in answer and "Write report" in answer
        assert "Gym" not in answer, "a completed task was listed"

    def test_37_find_tasks_about_a_topic(self, add_task, ask):
        add_task("Pay rent")
        add_task("Buy milk")
        add_task("Gym")

        answer, _ = ask("Do I have anything about rent?")

        assert "Pay rent" in answer
        assert "Buy milk" not in answer and "Gym" not in answer

    def test_38_empty_list(self, ask, get_tasks):
        # No tasks at all: the agent should look, not guess, and not add anything
        _, actions = ask("Show my tasks")

        assert agent_ran(actions, "list_tasks"), "it should check the list before answering"
        assert get_tasks() == [], "it added a task nobody asked for"

    def test_39_count_completed_tasks(self, add_task, ask):
        for title in ["Buy milk", "Gym", "Call mom"]:
            add_task(title, status="completed")
        for title in ["Pay rent", "Write report"]:
            add_task(title, status="pending")

        answer, _ = ask("How many of my tasks are completed?")

        assert "3" in answer or "three" in answer.lower()

    def test_40_show_deleted_tasks(self, add_task, ask):
        add_task("Buy milk")
        add_task("Gym", deleted=True)
        add_task("Old note", deleted=True)

        answer, _ = ask("Show my deleted tasks")

        assert "Gym" in answer and "Old note" in answer
        assert "Buy milk" not in answer, "an active task was listed as deleted"

    # ---------- Phase 3, second batch ----------

    def test_68_what_am_i_working_on(self, add_task, ask):
        add_task("Buy milk", status="pending")
        add_task("Write report", status="in_progress")
        add_task("Gym", status="completed")

        answer, _ = ask("What am I working on right now?")

        assert "Write report" in answer
        assert "Buy milk" not in answer and "Gym" not in answer

    def test_69_show_the_3_newest(self, add_task, ask):
        start = datetime(2026, 1, 1, 9, 0)
        for i in range(1, 7):
            add_task(f"Task {i:02d}", created_at=start + timedelta(minutes=i))

        answer, _ = ask("Show my 3 newest tasks")

        for i in [4, 5, 6]:
            assert f"Task {i:02d}" in answer
        for i in [1, 2, 3]:
            assert f"Task {i:02d}" not in answer, f"Task {i:02d} is not one of the 3 newest"

    def test_70_normal_list_hides_deleted_tasks(self, add_task, ask):
        add_task("Buy milk")
        add_task("Gym", deleted=True)

        answer, _ = ask("Show me my tasks")

        assert "Buy milk" in answer
        assert "Gym" not in answer, "a deleted task was listed"
