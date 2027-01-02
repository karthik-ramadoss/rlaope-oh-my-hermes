"""A request that says not to load or use skills gets no skill or workflow offer on any per-turn path."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid
from unittest.mock import patch

from _local_package import load_local_package

load_local_package()

from omh.plugin_bundle.omh import dag_define_gate, skill_shortlist  # noqa: E402
from omh.plugin_bundle.omh.awareness import SEARCH_HELPER_LOAD_SENTENCE  # noqa: E402
from omh.plugin_bundle.omh.hooks import llm_hooks  # noqa: E402
from omh.plugin_bundle.omh.hooks.nudge_budget import reset_nudge_budget  # noqa: E402

DECLINED = (
    "Do not load or use skills. Fix the failing test.",
    "Don't use or load any skills, just answer.",
    "Do not plan or load skills.",
    "never invoke skills for this",
    "Answer without using any skills.",
    "no skills please",
    "skill 쓰지 마",
    "skill은 쓰지 말고 고쳐줘",
    "스킬 로드하지 마",
    "스킬은 로드하지 말고 바로 해줘",
    "스킬 쓰거나 로드하지 마",
    "스킬 사용 금지",
    "스킬 없이 해줘",
    "Fix the failing test.\nDo not use skills.",
    "fix it but don't load any skills for this",
    "please answer with no skills",
    "스킬 로드하지 마세요",
    "스킬 쓰지 말아줘",
    "스킬 쓰지 않고 바로 고쳐줘",
    "스킬 추천하지 마",
    "스킬 로드 금지, 바로 고쳐줘",
    "Fix the bug do not use skills",
    "For this task do not use skills",
    "make sure you do not load skills",
    "don't use skills right now",
    "* do not use skills",
    "**Do not use skills**",
    "스킬 쓰지 않고 이 버그 고쳐줘",
    "스킬 사용하지 않고 답해 줘",
    "스킬 쓰지 않고 진행",
    "스킬 쓰지 마셈",
    "스킬 쓰지 말고요",
    "You must not use skills",
    "stop using skills",
    "do not use tools or skills",
    "dont use skills",
    "스킬 절대 쓰지 마",
    "스킬 안 쓰고 해줘",
    "스킬 하나도 쓰지 마",
    "스킬 로드하지 않고 바로 고쳐줘",
    "**Never use skills**",
    "You should never use skills",
    "Fix the bug, no skills",
    "Fix the bug no skills",
    "스킬 쓰지 않아도 돼",
    "스킬 없이도 해줘",
    "From now on never load skills",
    "I want you to never use skills",
    "let's never use skills",
    "For this repo never use skills",
    "Fix the bug never use skills",
    "Fix the bug avoid using skills",
    "Fix the tests never use skills",
    "스킬 로드는 하지 마",
    "make sure to never load any skills",
    "remind yourself to never load skills",
    "Tell the agent to never use skills",
    "I want to never use skills",
    "I'd really like to never use skills",
    "you are told to never use skills",
    "Fix it, and be sure to never load skills",
    "always avoid skills",
    "always avoid using skills",
    "this time avoid skills",
    "from now on avoid skills",
    "Fix the parser, for this task skip skills",
    "try to avoid skills",
    "can we skip skills today",
)
NOT_DECLINED = (
    "users want to never use skills",
    "I know users want to never use skills",
    "the agent seems to never load skills",
    "this bug causes the agent to never load skills",
    "the model decided to never use skills",
    "the router was configured to never suggest skills",
    "users always avoid skills",
    "people try to avoid skills",
    "load the omh-plan skill",
    "don't stop until the skills page renders",
    "why does the router not load skills?",
    "스킬 목록 보여줘",
    "스킬 써서 고쳐줘",
    "do not delete files; use the review skill",
    "왜 스킬 로드하지 않아?",
    "스킬 로드하지 않는 버그 고쳐줘",
    "스킬 사용 금지 목록 기능 추가해줘",
    "스킬 추천은 하지 말고 로드만 해",
    "fix the bug where users never open skills",
    "users never use skills",
    "we never use the skills page",
    "do not run skill tests, use the review skill",
    "use the review skill, do not open skill files directly",
    "there are no skills in the list, find out why",
)
RESEARCH = "find paper pdf on attention"
ALL_TOOLS = ["skill_view", "web_search", "terminal", "read_file"]


class SkillDeclineTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_nudge_budget()
        skill_shortlist.reset_candidate_line_state()
        dag_define_gate.reset_dag_define_gate()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = str(Path(tmp.name) / "omh")

    def _say(self, message: str, **kwargs: object) -> str:
        result = llm_hooks.pre_llm_call(
            omh_home=self.home, user_message=message, session_id=f"decline-{uuid.uuid4().hex}",
            tool_names=ALL_TOOLS, **{"is_first_turn": True, "conversation_history": [], **kwargs},
        ) or {}
        return str(result.get("context", ""))

    def test_every_wording_is_read_as_a_decline(self) -> None:
        for message in DECLINED:
            with self.subTest(message=message):
                self.assertTrue(skill_shortlist.declines_skills(message))

    def test_other_requests_are_not(self) -> None:
        for message in NOT_DECLINED:
            with self.subTest(message=message):
                self.assertFalse(skill_shortlist.declines_skills(message))

    def test_the_research_line_keeps_its_rules_but_not_the_skill(self) -> None:
        self.assertIn(SEARCH_HELPER_LOAD_SENTENCE, self._say(RESEARCH))
        declined = self._say(RESEARCH + ", 스킬 없이")
        self.assertIn("[OMH Search]", declined)
        self.assertNotIn(SEARCH_HELPER_LOAD_SENTENCE.strip(), declined)
        self.assertNotIn("Skills that may fit", declined)

    def test_a_declined_turn_is_not_held_to_a_dag_run(self) -> None:
        for prefix, expected in (("", True), ("Do not load or use skills. ", False)):
            with self.subTest(prefix=prefix), patch.object(llm_hooks, "note_dag_define_turn") as noted, patch.object(
                llm_hooks, "starts_dag_run", return_value=True
            ):
                self._say(prefix + "Rebase all open PRs in parallel.", turn_id="t1")
                self.assertIs(noted.call_args.kwargs["starts_run"], expected)

    def test_a_plan_is_not_offered_as_a_dag(self) -> None:
        with patch.object(llm_hooks, "acceptance_line", return_value="[OMH Plan Follow-on] offer"):
            self.assertIn("[OMH Plan Follow-on]", self._say("go ahead"))
            self.assertNotIn("[OMH Plan Follow-on]", self._say("go ahead, without skills"))


if __name__ == "__main__":
    unittest.main()
