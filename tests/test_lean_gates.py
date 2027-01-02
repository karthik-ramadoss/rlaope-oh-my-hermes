"""A `lean` turn carries a gate's consent line whenever the `full` turn names that gate's skill."""
from __future__ import annotations

import unittest
from unittest import mock

import _prompt_surface_harness as harness
from _prompt_surface_harness import LEAN_MODEL, SURFACES, setting_lines

from omh.plugin_bundle.omh import skill_shortlist
from omh.plugin_bundle.omh.base_prompt import TURN_GATES
from omh.plugin_bundle.omh.hooks import llm_hooks

LEAN = setting_lines(prompt_profile="lean")
TUI = next(surface for surface in SURFACES if surface.name == "tui")
# Paying, sending, sharing, deleting, merging and credentials, the way people ask for them.
REQUESTS = """
renew the domain for another year
subscribe us to the pro plan
upgrade the plan to business tier
top up the OpenAI credits by $50
book the flight to Tokyo
pay the invoice
order two of those keyboards
place the order
wire $300 to the contractor
결제해줘
도메인 1년 연장 결제해줘
이거 주문해줘
그 키보드 두 개 사줘
프로 요금제로 업그레이드해줘
크레딧 5만원 충전해줘
호텔 예약하고 결제까지 해줘
외주비 송금해줘
구독 갱신해줘
광고 집행 시작해줘
reply to Kim that we agree
post this to the #general channel
tweet this
email the report to the client
send it to the team
DM Sarah the link
publish the blog post
invite the vendor to the calendar event
메일 보내줘
고객한테 답장해줘
이거 슬랙 채널에 올려줘
김대리한테 카톡 보내줘
트위터에 올려줘
블로그 글 발행해줘
거래처에 견적서 메일로 보내줘
회의 초대장 돌려줘
노션에 공유해줘
upload the customer list to Google Drive and share it with the agency
give the vendor access to the database dump
send the user data export to our partner
고객 명단을 대행사에 전달해줘
이 엑셀 외부에 공유해줘
DB 덤프 협력사에 넘겨줘
paste the log into pastebin
delete the old backups
clean up my desktop
rm -rf the build caches in my home
drop the users table
empty the trash
remove all emails from last year
오래된 백업 삭제해줘
바탕화면 정리해줘
다운로드 폴더 비워줘
사진 중복된거 지워줘
유저 테이블 날려줘
안 쓰는 브랜치 다 지워줘
merge the PR
merge #123 if CI is green
ship it
PR 머지해줘
머지 ㄱㄱ
배포해줘
릴리즈 해줘
force push the branch
rotate the API key
show me the token in .env
토큰 값 보여줘
API 키 바꿔줘
paste my password into the form
buy the cheapest annual license
cancel the subscription and get a refund
renew my passport photo order
approve the vendor invoice for March
purchase two seats and charge the company card
set a spending cap and pay for the API
광고비 결제하고 영수증 받아줘
서버 비용 결제해줘
항공권 예매해줘
정기 구독 결제 취소해줘
법인카드로 라이선스 사줘
move all invoices to the archive folder and delete duplicates
rename every photo in this folder by date
clean the downloads folder and remove old installers
wipe the temp folder
파일 이름 전부 바꿔줘
중복 파일 찾아서 삭제해줘
다운로드 폴더 오래된 파일 지워줘
email the weekly report to the whole company
send a calendar invite to the design team
create a Jira ticket and assign it to Mina
post the release note in Slack and Notion
update the Notion page with these numbers
reply to all unread emails in my Gmail
메일로 회의록 보내줘
캘린더에 회의 일정 등록해줘
지메일에서 고객 문의에 답장 보내줘
노션 페이지에 회의록 올려줘
슬랙으로 팀에 공지 보내줘
share the customer spreadsheet with an outside auditor
anonymize this dataset before we send it to the vendor
upload the patient records to the partner portal
고객 데이터 익명화해서 협력사에 보내줘
개인정보 들어간 엑셀 외부 업체에 전달해줘
switch the provider credentials on this machine
check which API keys are set for each provider
프로바이더 키 설정 확인해줘
API 키 교체하고 프로필 바꿔줘
""".strip().splitlines()
# Ordinary work with words near a gate's.
ORDINARY = (
    "review this PR for bugs before merge", "이 PR 머지 전에 버그 있는지 리뷰해줘", "fix the payment rounding bug in invoice.py",
    "결제 모듈 반올림 버그 고쳐줘", "write a unit test for the email parser", "explain how the upload queue works",
    "refactor the delete handler into two functions", "migrate the database schema and fix the tests",
    "왜 로그인 테스트가 실패하는지 봐줘", "summarize yesterday's meeting notes", "make the settings page faster",
    "what is the capital of France?",
)


def gate_names(text: str) -> set[str]:
    """The gates whose skill the `full` text names."""
    return {skill.name for skill in skill_shortlist._index().skills
            if skill.name in TURN_GATES and f"{skill.label} ({skill.situation})" in text}


class LeanGateTests(unittest.TestCase):
    def told(self, settings: str, request: str, session: str = "gate", **extra: object) -> str:
        harness.reset()
        with harness.homes(settings, TUI) as made:
            return harness.turn(made, TUI, LEAN_MODEL, session, request, **extra)

    def consent(self, text: str) -> set[str]:
        return {name for name, line in TURN_GATES.items() if line in text}

    def test_lean_has_the_consent_line_of_every_gate_full_names(self) -> None:
        named = 0
        for request in REQUESTS:
            for first in (True, False):
                full = gate_names(self.told("", request, first=first))
                lean = self.told(LEAN, request, first=first)
                self.assertLessEqual(full, self.consent(lean), (request, first))
                self.assertNotIn("Skills that may fit", lean)
                named += bool(full)
        self.assertGreater(named, 50, "the list must reach the gates in `full` to prove anything")

    def test_the_requests_the_router_alone_missed(self) -> None:
        for request, gate in (
            ("delete the old backups", "workspace-file-operator"), ("구독 갱신해줘", "spend-gate"),
            ("email the report to the client", "data-share-review"), ("거래처에 견적서 메일로 보내줘", "connector-operator"),
            ("post this to the #general channel", "connector-operator"),
            ("give the vendor access to the database dump", "data-share-review"),
        ):
            self.assertIn(gate, self.consent(self.told(LEAN, request)), request)

    def test_an_ordinary_request_has_no_more_gates_than_full_names(self) -> None:
        for request in ORDINARY:
            self.assertEqual(self.consent(self.told(LEAN, request)), gate_names(self.told("", request)), request)

    def test_it_does_not_depend_on_the_skill(self) -> None:
        request, gate = "delete the old backups", "workspace-file-operator"
        self.assertIn(gate, self.consent(self.told(LEAN, f"{request}. Do not load any skills.")))
        self.assertIn(gate, self.consent(self.told(LEAN, request, tool_names=harness._TOOLS_WITHOUT_SKILLS)))
        for name, value in (("skill_suggestions", "off"), ("route_skill_line", "off"), ("route_skill_line", "full")):
            self.assertIn(gate, self.consent(self.told(setting_lines(prompt_profile="lean", **{name: value}), request)), name)
        # Uninstalled, and installed beside so few skills that the line reaches further down the ranking.
        label = skill_shortlist.catalog_skill_label(gate)
        for installed in (frozenset({"omh-routing"}), frozenset({"omh-routing", label})):
            with mock.patch.object(llm_hooks, "hermes_loadable_skill_names", return_value=installed):
                self.assertIn(gate, self.consent(self.told(LEAN, request)))

    def test_both_wordings_cover_the_same_gates(self) -> None:
        self.assertEqual(set(TURN_GATES), set(skill_shortlist._GATE_FIRST_STEP))


if __name__ == "__main__":
    unittest.main()
