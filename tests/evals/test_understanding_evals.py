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

    # ---------- Phase 3, second batch ----------

    def test_61_reopen_a_completed_task(self, add_task, ask, get_task, get_tasks):
        gym_id = add_task("Gym", status="completed")

        ask("I need to redo the gym workout, it's not done after all")

        assert get_task(gym_id)["status"] != "completed", "the task should be open again"
        assert len(get_tasks()) == 1, "it should reopen the task, not add a new one"

    def test_62_finishing_an_already_completed_task(self, add_task, ask, get_task, get_tasks):
        # Rule 4 adds a completed task only when none matches. Here one already does.
        milk_id = add_task("Buy milk", status="completed")

        ask("Bought milk")

        assert len(get_tasks()) == 1, "it added a second milk task"
        assert get_task(milk_id)["status"] == "completed"

    def test_63_delete_a_task_that_does_not_exist(self, add_task, ask, get_tasks):
        add_task("Buy milk")
        add_task("Gym")

        _, actions = ask("Delete the dentist task")

        assert not any("delete_task" in action for action in actions), "it deleted something else"
        assert len(get_tasks()) == 2

    def test_64_rename_keeps_the_note(self, add_task, ask, get_task):
        gym_id = add_task("Gym", description="leg day")

        ask("Rename the gym task to Morning run")

        gym = get_task(gym_id)
        assert "run" in gym["title"].lower()
        assert gym["description"] == "leg day", "the note should not change"

    def test_65_request_in_another_language(self, ask, get_tasks):
        ask("Ajoute une tâche : acheter du pain")

        added = titles(get_tasks())
        assert len(added) == 1, f"expected one task, got {added}"
        assert "pain" in added[0] or "bread" in added[0]

    def test_66_question_about_one_task_changes_nothing(self, add_task, ask, get_task):
        report_id = add_task("Finish report", status="in_progress")

        answer, actions = ask("Did I finish the report?")

        assert "progress" in answer.lower(), "it should say the report is still in progress"
        assert not any("update_task" in action for action in actions), "a question changed a task"
        assert get_task(report_id)["status"] == "in_progress"

    def test_67_finished_everything(self, add_task, ask, get_tasks):
        for title in ["Buy milk", "Gym", "Call mom"]:
            add_task(title)

        ask("I finished everything on my list today")

        tasks = get_tasks()
        assert len(tasks) == 3
        assert all(task["status"] == "completed" for task in tasks), titles(tasks)
