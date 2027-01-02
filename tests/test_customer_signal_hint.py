"""A defect word alone is coding work; the customer-signal hint needs a reported signal.

"bug", "issue", "버그" and "이슈" used to be cues of the `customer_signal` route
hint by themselves, so "fix this bug in parser.py" was told to load
feedback-triage while the router dispatched it as coding work.
"""

from __future__ import annotations

import unittest

from _local_package import load_local_package

load_local_package()

from omh.plugin_bundle.omh.awareness import awareness_route_hint  # noqa: E402
from omh.routing.chat import route_chat_message  # noqa: E402

NOT_CUSTOMER_SIGNALS = (
    "fix this bug in parser.py",
    "there is a bug in the parser",
    "bug in parser.py: off by one",
    "why does this bug happen in the cache layer?",
    "fix the issue with the login test",
    "look at issue 4312 and implement it",
    "fix the bug reported in issue 4312",
    "fix the bug in the users table migration",
    "이 버그 고쳐줘",
    "버그 수정해줘",
    "버그 원인 찾아줘",
    "파서에 버그가 있어 고쳐줘",
    "이 이슈 해결해줘",
    "이슈 4312 확인해줘",
    "사용자 목록 버그 고쳐줘",
    "지라 이슈가 나한테 배정되면 알려줘",
    "find the bug in the http client",
    "why does the client retry bug only show up in CI?",
    "유저 테이블 이슈 원인 찾아줘",
    "회원 가입 버그 고쳐줘",
    "버그 신고 버튼 고쳐줘",
    "버그 신고 기능 구현해줘",
    "버그 접수 폼 고쳐줘",
    "유저 모델 버그 고쳐줘",
    "the http client sent a bad header, fix the bug",
)
# The router still scores these for feedback-triage; only the hint is checked.
NOT_HINTED = (
    "the user table has a bug",
    "the users table has a bug",
    "fix the issue on the user report page",
)
CUSTOMER_SIGNALS = (
    "users report a bug in the checkout page",
    "customers complain about a bug",
    "our users keep hitting this issue",
    "this issue keeps happening for our customers",
    "customer feedback says checkout is broken",
    "triage these bug reports from users",
    "issue triage for this week",
    "고객이 버그를 제보했어",
    "고객들이 결제 실패 이슈를 계속 제보해요",
    "버그 제보 분류해줘",
    "사용자 피드백 정리해줘",
    "用户一直反馈这个 bug",
    "a user reported a bug in export",
    "client reported an issue with invoices",
    "bug reported by a user yesterday",
    "회원이 로그인 버그 신고함",
    "유저가 버그 신고했어",
    "버그 신고 들어왔어 분류해줘",
    "버그리포트 정리해줘",
    "이슈 트리아지 해줘",
    "user bug: export fails",
    "clients keep reporting this issue",
    "a client sent us a bug",
    "유저가 버그 있대",
    "버그 접수된 거 정리해줘",
)


def _workflows(message: str) -> list[str]:
    return [str(hint["workflow"]) for hint in awareness_route_hint(message)["hints"]]


class CustomerSignalHintTests(unittest.TestCase):
    def test_a_coding_request_is_not_sent_to_feedback_triage(self) -> None:
        for message in (*NOT_CUSTOMER_SIGNALS, *NOT_HINTED):
            with self.subTest(message=message):
                self.assertNotIn("feedback-triage", _workflows(message))

    def test_the_router_agrees_on_coding_requests(self) -> None:
        for message in NOT_CUSTOMER_SIGNALS:
            with self.subTest(message=message):
                self.assertNotEqual(route_chat_message(message)["selected_skill"], "feedback-triage")

    def test_a_reported_signal_keeps_feedback_triage(self) -> None:
        for message in CUSTOMER_SIGNALS:
            with self.subTest(message=message):
                self.assertIn("feedback-triage", _workflows(message))


if __name__ == "__main__":
    unittest.main()
