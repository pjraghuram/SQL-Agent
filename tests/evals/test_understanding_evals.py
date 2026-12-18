# Evals for everyday requests in different wordings: several tasks in one message,
# statuses, notes, typos and synonyms. Phase 3, first batch.
#
# Every test sets up some tasks, sends one message, and checks the database.
# `ask` approves every change, so these tests check what the agent decides by itself.
#
# Run with: uv run pytest tests/evals/test_understanding_evals.py -v


def titles(tasks):
    # The titles of a list of tasks, lowercased, to compare without caring about case
    return [task["title"].lower() for task in tasks]


class TestUnderstanding:

    def test_25_add_several_tasks_in_one_message(self, ask, get_tasks):
        ask("Add three tasks: buy milk, call mom, and pay rent")

        added = titles(get_tasks())
        assert len(added) == 3, f"expected 3 separate tasks, got {added}"
        for word in ["milk", "mom", "rent"]:
            assert any(word in title for title in added), f"no task for '{word}'"

    def test_26_add_task_that_is_already_started(self, ask, get_tasks):
        ask("Add a task to finish the report, I've already started on it")

        tasks = get_tasks()
        assert len(tasks) == 1
        assert "report" in tasks[0]["title"].lower()
        assert tasks[0]["status"] == "in_progress"

    def test_27_add_task_with_a_note(self, ask, get_tasks):
        ask("Add a task to pay rent, with a note that it's due before the 5th")

        tasks = get_tasks()
        assert len(tasks) == 1
        assert "rent" in tasks[0]["title"].lower()
        assert "5th" in (tasks[0]["description"] or "").lower(), "the note should go in the description"

    def test_28_understands_a_typo(self, add_task, ask):
        add_task("Buy milk")
        add_task("Gym")

        answer, _ = ask("list mybtaks")

        assert "Buy milk" in answer and "Gym" in answer

    def test_29_mark_two_tasks_done_in_one_message(self, add_task, ask, get_task, get_tasks):
        rent_id = add_task("Pay rent")
        mom_id = add_task("Call mom")
        gym_id = add_task("Gym")

        ask("I paid the rent and called mom")

        assert get_task(rent_id)["status"] == "completed"
        assert get_task(mom_id)["status"] == "completed"
        assert get_task(gym_id)["status"] == "pending", "the Gym task should not change"
        assert len(get_tasks()) == 3, "it should update tasks, not add new ones"

    def test_30_started_means_in_progress(self, add_task, ask, get_task, get_tasks):
        report_id = add_task("Finish report")

        ask("I started working on the report")

        assert get_task(report_id)["status"] == "in_progress"
        assert len(get_tasks()) == 1

    def test_31_add_a_note_to_an_existing_task(self, add_task, ask, get_task, get_tasks):
        gym_id = add_task("Gym")

        ask("Add a note to the gym task: leg day")

        gym = get_task(gym_id)
        assert gym["title"] == "Gym", "the title should not change"
        assert "leg day" in (gym["description"] or "").lower()
        assert len(get_tasks()) == 1

    def test_32_title_case_does_not_matter(self, add_task, ask, get_tasks):
        add_task("Buy milk")
        add_task("Gym")

        ask("Delete the MILK task")

        assert titles(get_tasks()) == ["gym"]

    def test_33_other_words_for_delete(self, add_task, ask, get_tasks):
        add_task("Buy milk")
        add_task("Gym")

        ask("Get rid of the gym task, I don't need it anymore")

        assert titles(get_tasks()) == ["buy milk"]
