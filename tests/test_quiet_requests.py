"""Which requests name no project change: asking why, and asking for a text or picture about something."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

import _run_temp  # noqa: F401  (private temp directory for this run)

from omh.plugin_bundle.omh import engagement_nudges, main_session


class RoutineRequestTests(unittest.TestCase):
    def test_asking_why_something_failed_is_routine(self) -> None:
        for words in ("Explain why the tests failed.", "Explique por que os testes falharam."):
            with self.subTest(words=words):
                self.assertTrue(main_session._routine(words))
        for words in ("Explain the bug and fix it", "Explique o erro e corrija"):
            with self.subTest(words=words):
                self.assertFalse(main_session._routine(words))

    def test_explain_and_mend_is_still_a_change(self) -> None:
        for text in ("Explain why login failed and repair it", "Explique por que o login falhou e resolva",
                     "Explique o erro e arrume"):
            with self.subTest(text=text):
                self.assertFalse(main_session._routine(text))
        self.assertTrue(main_session._routine("Tell me why the tests failed."))

    def test_a_second_request_is_a_change_and_a_question_is_not(self) -> None:
        for text in ("Tell me why login failed and patch it.", "Tell me why CI failed and revert that commit",
                     "Explique por que o login falhou e pode resolver?", "Explain why it failed. Rewrite the check."):
            with self.subTest(text=text):
                self.assertFalse(main_session._routine(text))
        for text in ("How does OMH resolve model chains?", "Como o OMH resolve a cadeia de modelos?",
                     "Show me repair_json_text", "Me diga por que os testes falharam."):
            with self.subTest(text=text):
                self.assertTrue(main_session._routine(text))

    def test_resolve_as_a_request_is_a_change(self) -> None:
        for text in ("Can you resolve the merge conflicts?", "Explique os conflitos de merge e resolva-os."):
            with self.subTest(text=text):
                self.assertFalse(main_session._routine(text))

    def test_a_document_request_is_not_a_project_change(self) -> None:
        for words in ("Make a diagram explaining this work", "write me an email about the delay", "cria um resumo disso",
                      "Write me a summary of what is in the README"):
            with self.subTest(words=words):
                self.assertTrue(main_session._routine(words))
        for words in ("create a diagram component in the app", "fix the header",
                      "Write a note about the API change in the README.", "escreve um resumo disso no docs"):
            with self.subTest(words=words):
                self.assertFalse(main_session._routine(words))

    def test_a_change_beside_a_document_is_still_a_change(self) -> None:
        self.assertTrue(main_session._routine("Create a diagram of the app"))
        self.assertFalse(main_session._routine("Create a diagram and rename the login form"))
        self.assertFalse(main_session._routine("Create a diagram: add a reusable diagram component to Settings"))
        self.assertFalse(main_session._routine("Create a diagram showing the graph in the settings page's diagram component"))

    def test_a_document_word_does_not_hide_a_change_request(self) -> None:
        for words in ("Create a diagram but fix the login bug", "Crie um diagrama mas corrija o bug de login",
                      "Add a button to generate a report", "Fix the endpoint to generate a report",
                      "Write tests for the email sender", "Create a component for the diagram",
                      "Crie um botão para gerar relatório", "Crie um componente de diagrama",
                      "Create a diagram and rename the login form"):
            with self.subTest(words=words):
                self.assertFalse(main_session._routine(words))
        for words in ("Create an image upload", "Create a report table in the database",
                      "Create an error message for the login form", "Cria uma mensagem de erro no login",
                      "Create a diagram and wire it into the settings page",
                      "Create a diagram of the app and wire it into the settings page",
                      "Draw a diagram of the app. Wire it in."):
            with self.subTest(words=words):
                self.assertFalse(main_session._routine(words))
        for words in ("Create a diagram of the app", "Make a diagram explaining this work", "draft a reply to Ana",
                      "cria um resumo da reunião", "write me an e-mail about the delay"):
            with self.subTest(words=words):
                self.assertTrue(main_session._routine(words))

    def test_work_on_a_product_screen_or_an_automation_keeps_the_note(self) -> None:
        for words in ("Create a chart showing monthly sales at the top of the report page",
                      "Crie uma mensagem explicando as regras da senha abaixo do campo de senha na tela de cadastro",
                      "Generate an email to the account owner automatically whenever an invoice becomes overdue",
                      "Could you generate a chart and embed it in the dashboard?",
                      "Generate an email to the account owner when an invoice becomes overdue.",
                      "Generate a chart showing daily revenue on the home tab.",
                      "Generate a chart for the homepage.",
                      "Generate a receipt email after each purchase."):
            with self.subTest(words=words):
                self.assertFalse(main_session._routine(words))
        for words in ("Create a diagram of the checkout page.", "cria um resumo da tela de cadastro"):
            with self.subTest(words=words):
                self.assertTrue(main_session._routine(words))

    def test_a_question_or_document_can_mention_multiple_subjects(self) -> None:
        for text in ("Why did the build fail?", "Por que o build falhou?",
                     "Can you write a summary of the authentication flow and token refresh?"):
            with self.subTest(text=text):
                self.assertTrue(main_session._routine(text))
        self.assertFalse(main_session._routine("Why did the build fail? Please fix it."))

    def test_portuguese_refactoring_topic_is_not_an_edit_request(self) -> None:
        self.assertTrue(main_session._routine("Escreva um resumo sobre testes e refatoração."))
        self.assertFalse(main_session._routine("Escreva um resumo sobre testes e refatore o login."))

    def test_a_document_or_an_explanation_beside_other_work_keeps_the_note(self) -> None:
        for words in ("Draw a diagram of the flow and deploy the app", "Draw a diagram of the flow, then push it",
                      "Write a summary of the release and tag a version", "Make a diagram of the app and turn off the cron",
                      "Write a report of daily sales to the database", "Explain the architecture and deploy the app",
                      "Desenha um diagrama do fluxo e faz o deploy do app", "Cria um resumo disso e sobe a branch"):
            with self.subTest(words=words):
                self.assertFalse(main_session._routine(words))
        for words in ("Write a summary of the flow and the database", "Write a summary of what is in the database",
                      "Explain the login flow and how the tokens work", "Explain the architecture and show me the files",
                      "Write a summary of our plan and explain the risks", "Cria um resumo do app e do servidor"):
            with self.subTest(words=words):
                self.assertTrue(main_session._routine(words))

    def test_a_very_long_message_keeps_the_note_and_is_read_quickly(self) -> None:
        started = time.process_time()
        self.assertFalse(main_session._routine("explain the flow " + "and the " * 40_000))
        for blanks in ("\n" * 3_900, "\n" * 300_000, " \t" * 1_900):
            self.assertTrue(main_session._routine("draw a diagram of " + blanks + "the app"))
            self.assertFalse(main_session._routine("draw a diagram of the app" + blanks + "\nDeploy the app"))
        self.assertLess(time.process_time() - started, 2)


class DocumentOutsideAProjectTests(unittest.TestCase):
    def effect(self, path: Path | str, **result: object) -> str:
        data = {"bytes_written": 5, **result}
        event = engagement_nudges.observe_engagement_outcome(
            tool_name="write_file", result=json.dumps(data), args={"path": str(path)}, session_id="s",
            omh_home=str(self.home / "omh"), hermes_home=str(self.home / "hermes"),
            tool_call_id=f"c{next(self.calls)}", turn_id="t", status="ok")
        assert event is not None
        return event["effect"]

    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.calls = iter(range(99))

    def test_a_note_where_no_repository_is_does_not_count_as_a_project_edit(self) -> None:
        notes = self.home / "notes"
        notes.mkdir()
        self.assertEqual(self.effect(notes / "page.html"), "none")
        self.assertEqual(self.effect("page.html", resolved_path=str(notes / "page.html")), "none")
        self.assertEqual(self.effect("page.html"), "landed")  # where it went is not known
        self.assertEqual(self.effect(notes / "app.py"), "landed")
        (notes / ".git").mkdir()
        self.assertEqual(self.effect(notes / "page.html"), "landed")

    def test_a_write_that_went_wrong_is_still_recorded(self) -> None:
        self.assertEqual(self.effect(self.home / "page.md", error="disk full"), "partial")


if __name__ == "__main__":
    unittest.main()
