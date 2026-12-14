# Evals for what the user sees: task ids are internal and never shown.
# The agent still uses ids to call its tools; users refer to tasks by title.
#
# Run with: uv run pytest tests/evals/test_display_evals.py -v

import pytest
from sqlalchemy import text

# An id that can't be mistaken for a date, a time or a count in the answer
ODD_ID = 4711


@pytest.fixture(autouse=True)
def odd_ids(engine, reset_db):
    # Start task ids at ODD_ID, so finding "4711" in the answer means an id leaked
    with engine.begin() as conn:
        conn.execute(text(f"ALTER SEQUENCE daily_tasks_id_seq RESTART WITH {ODD_ID}"))


class TestNoIds:

    def test_22_list_hides_ids(self, add_task, ask):
        add_task("Buy milk")
        add_task("Gym")

        answer, _ = ask("Show me my tasks")

        assert "Buy milk" in answer and "Gym" in answer
        assert str(ODD_ID) not in answer and str(ODD_ID + 1) not in answer

    def test_23_add_reply_hides_id(self, ask, get_tasks):
        answer, _ = ask("Add a task: buy milk")

        assert get_tasks()[0]["id"] == ODD_ID
        assert str(ODD_ID) not in answer

    def test_24_approval_card_hides_id(self, add_task, ask_with_approval, get_task):
        gym_id = add_task("Go to gym")

        _, _, requests = ask_with_approval("Delete the gym task", decision="approve")

        assert len(requests) == 1
        assert "Go to gym" in requests[0]["description"]
        assert str(gym_id) not in requests[0]["description"]
        assert get_task(gym_id)["deleted_at"] is not None, "it should still delete by title"
