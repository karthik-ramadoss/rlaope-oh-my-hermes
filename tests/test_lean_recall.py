"""`recall_size: lean`: at most two unpinned records, each on more than one ordinary word."""
from __future__ import annotations

import unittest

import _prompt_surface_harness as harness
from _prompt_surface_harness import LEAN_MODEL, SURFACES, setting_lines

from memory_recall_fixture import included_ids, reviewed, selection
from omh.plugin_bundle.omh.memory_recall_selector import LEAN_RECALL_RECORDS
from omh.plugin_bundle.omh.memory_recall_support import query_clears_recall_floor
from omh.workflows import memory

AUTO = setting_lines(prompt_profile="auto")
BY_NAME = {surface.name: surface for surface in SURFACES}


def record(summary: str, *tags: str, subject: str = "") -> dict[str, object]:
    return {"summary": summary, "tags": list(tags), **({"subject": subject} if subject else {})}


# Short requests and the one record each is about.
RELEVANT = (
    ("배포는 화요일 오전에만 한다.", "배포 언제 해?"),
    ("배포는 화요일 오전에만 한다.", "배포해줘"),
    ("배포 전에 반드시 스테이징에서 확인한다.", "배포해줘"),
    ("회의록은 노션에 저장한다.", "회의록 정리해줘"),
    ("회의록은 노션에 저장한다.", "회의록 어디에 있어?"),
    ("결제 모듈은 토스페이먼츠를 쓴다.", "결제 오류 고쳐줘"),
    ("커밋 메시지는 영어로 쓴다.", "커밋해줘"),
    ("커밋 메시지는 영어로 쓴다.", "커밋 메시지 써줘"),
    ("PR 본문은 한국어로 쓴다.", "PR 올려줘"),
    ("디자인 시안은 피그마에 있다.", "피그마 링크 줘"),
    ("사용자는 다크모드를 선호한다.", "다크모드로 만들어줘"),
    ("김대리는 결재 담당이다.", "김대리한테 물어볼까?"),
    ("서버 비밀번호는 금고에 있다.", "서버 접속이 안돼"),
    ("점심은 12시 30분에 먹는다.", "점심 일정 잡아줘"),
    ("발표자료 글꼴은 프리텐다드를 쓴다.", "발표자료 만들어줘"),
    ("보고서는 두 쪽을 넘기지 않는다.", "보고서 작성해줘"),
    ("Deploy only on Tuesday mornings.", "deploy it"),
    ("Commit messages are written in English.", "commit this"),
    ("Reports never exceed two pages.", "write the report"),
    ("The user prefers dark mode.", "make it dark"),
    ("Postgres runs on port 5433.", "postgres won't start"),
    ("kami-relay는 밤에 재시작한다.", "kami-relay 왜 죽었어?"),
    ("GPU 서버는 야간에만 쓴다.", "gpu 비었어?"),
    ("デプロイは火曜だけ。", "デプロイして"),
    ("테스트는 pytest로 돌린다.", "테스트 돌려줘"),
    ("릴리즈 노트는 표로 쓴다.", "릴리즈노트 써줘"),
    ("블로그 글은 존댓말로 쓴다.", "블로그 글 하나 써줘"),
    ("릴리즈는 매주 목요일에 나간다.", "릴리즈 언제야?"),
    ("번역은 존댓말로 한다.", "번역해줘"),
    ("견적서는 부가세 포함으로 쓴다.", "견적서 만들어줘"),
    ("출장 숙소는 역 근처로 잡는다.", "숙소 찾아줘"),
    ("백업은 매일 새벽 세 시에 돈다.", "백업 됐어?"),
    ("로그인은 구글 계정만 허용한다.", "로그인 안 돼"),
    ("썸네일은 16:9로 만든다.", "썸네일 그려줘"),
    ("디비 마이그레이션은 주말에만 한다.", "마이그레이션 돌려줘"),
    ("이력서는 한 장으로 유지한다.", "이력서 고쳐줘"),
    ("운동은 아침에 하는 편이다.", "운동 계획 짜줘"),
    ("세금계산서는 매달 말일에 끊는다.", "세금계산서 발행해줘"),
    ("NAS는 거실 공유기에 연결돼 있다.", "nas 꺼졌어"),
    ("k8s 클러스터는 서울 리전에 있다.", "k8s 상태 봐줘"),
    ("자막은 두 줄을 넘기지 않는다.", "자막 넣어줘"),
    ("쿠폰은 한 계정에 하나만 준다.", "쿠폰 만들어줘"),
    ("Screenshots go to the docs folder.", "take a screenshot"),
    ("The changelog lists breaking changes first.", "update the changelog"),
    ("Lint runs with ruff only.", "run lint"),
    ("Migrations need a rollback script.", "write the migration"),
    ("Invoices are sent in euros.", "draft an invoice"),
    ("Newsletters go out on Friday.", "write the newsletter"),
    ("The staging box is called heron.", "is staging up?"),
    ("API keys live in 1Password.", "where's the API key?"),
    ("The onboarding call is 30 minutes.", "schedule onboarding"),
    ("Translations use British spelling.", "translate this"),
    ("Redis runs without persistence.", "restart redis"),
    ("Thumbnails have no text.", "make a thumbnail"),
    ("議事録は箇条書きで書く。", "議事録を書いて"),
    ("翻訳は敬語で行う。", "翻訳して"),
    ("周报用中文写。", "写周报"),
    ("영수증은 드라이브에 모은다.", "영수증 정리해줘"),
    ("면접 질문은 세 개만 한다.", "면접 준비 도와줘"),
    ("헤더 색은 남색이다.", "헤더 바꿔줘"),
    ("도커 이미지는 알파인 기반이다.", "도커 빌드해줘"),
    ("광고는 인스타만 한다.", "광고 문구 써줘"),
    ("약은 저녁에 먹는다.", "약 먹었나?"),
    ("리뷰는 두 명이 본다.", "리뷰 요청해줘"),
    ("택배는 경비실에 맡긴다.", "택배 왔어?"),
    ("초대장은 영어로 쓴다.", "초대장 보내줘"),
    ("캐시는 10분만 유지한다.", "캐시 지워줘"),
    ("Backups run at 3am.", "did the backup run"),
    ("Use tabs, never spaces.", "convert to tabs"),
    ("Flights are booked via Navan.", "book a flight"),
    ("Podcasts are edited in Descript.", "edit the podcast"),
    ("Terraform state is in S3.", "run terraform"),
    ("Standup is at ten.", "cancel standup"),
    ("The logo must stay green.", "redraw the logo"),
    ("Contracts go to legal first.", "sign the contract"),
    ("The vendor is Acme.", "email the vendor"),
    ("請求書は月末に送る。", "請求書を作って"),
    ("반품은 2주 안에만 받는다.", "반품 처리해줘"),
    ("인보이스는 달러로 끊는다.", "인보이스 작성해줘"),
    ("배너는 가로형만 쓴다.", "배너 만들어줘"),
    ("수업은 화목에 있다.", "수업 언제지?"),
    ("알림은 밤 열 시 이후 끈다.", "알림 켜줘"),
    ("퍼널 지표는 앰플리튜드에서 본다.", "퍼널 분석해줘"),
    ("영상 자막은 영어다.", "영상 편집해줘"),
    ("헬스장은 일요일에 닫는다.", "헬스장 가도 돼?"),
    ("채용 공고는 원티드에 올린다.", "채용 공고 써줘"),
    ("주석은 영어로 단다.", "주석 달아줘"),
    ("Slides use a white background.", "make slides"),
    ("Releases are tagged by Mina.", "cut a release"),
    ("Tests must run offline.", "run the tests"),
    ("The webhook retries five times.", "webhook failed"),
    ("Groceries are ordered on Sunday.", "order groceries"),
    ("Kafka topics use snake_case.", "add a kafka topic"),
    ("Interviews last one hour.", "plan the interview"),
    ("The roadmap is quarterly.", "draft the roadmap"),
    ("Dependencies are pinned.", "upgrade dependencies"),
    ("予約は電話でする。", "予約して"),
)
# Short requests that share one everyday word with a record about something else. The last part was written without
# its words in the generic list: a closed list cannot know them all.
UNRELATED = (
    ("설정 파일은 config 폴더에 둔다.", "파일 열어줘"),
    ("점심 시간은 열두 시다.", "시간 알려줘"),
    ("프로젝트 이름은 소문자로 쓴다.", "이름 추천해줘"),
    ("회사 사람들은 재택을 한다.", "사람 그려줘"),
    ("결제 서비스는 화요일에 점검한다.", "서비스 소개 써줘"),
    ("검색 결과는 열 개씩 보여준다.", "결과 보여줘"),
    ("회의 내용은 노션에 둔다.", "내용 요약해줘"),
    ("배포 문제는 슬랙에 올린다.", "문제 풀어줘"),
    ("디자인 작업은 피그마에서 한다.", "작업 계속해"),
    ("오늘의 메뉴는 게시판에 붙는다.", "오늘 뭐해?"),
    ("고객 정보는 암호화한다.", "정보 좀 줘"),
    ("발표 방법은 팀장이 정한다.", "방법 알려줘"),
    ("첫 화면은 어두운 색이다.", "화면 꺼줘"),
    ("사진 목록은 날짜순이다.", "목록 정리해줘"),
    ("테스트 데이터는 매주 지운다.", "데이터 보여줘"),
    ("서버 상태는 그라파나에서 본다.", "상태 어때?"),
    ("링크 주소는 짧게 줄인다.", "주소 알려줘"),
    ("The billing service restarts nightly.", "check the service"),
    ("Deploy notes live in the wiki.", "update the notes"),
    ("The config file is in /etc.", "open the file"),
    ("Project names are lowercase.", "change the name"),
    ("Meeting time is fixed at noon.", "what time is it"),
    ("The help page is outdated.", "open the page"),
    ("User data is encrypted.", "show the data"),
    ("The team list is in Notion.", "sort the list"),
    ("Search results show ten rows.", "show results"),
    ("Old code is archived yearly.", "explain this code"),
    ("The work laptop is a ThinkPad.", "continue the work"),
    ("Error messages are in Korean.", "fix the error"),
    ("The change window is Tuesday.", "make the change"),
    ("수정 권한은 팀장에게 있다.", "수정해줘"),
    ("예시 답안은 짧게 쓴다.", "예시 들어줘"),
    ("저장 위치는 D드라이브다.", "저장해줘"),
    ("검토 기준은 세 가지다.", "검토해줘"),
    ("전화 번호는 뒤 네 자리만 적는다.", "번호 매겨줘"),
    ("기본 글꼴은 고딕이다.", "기본으로 해줘"),
    ("실행 환경은 리눅스다.", "실행해줘"),
    ("비교 대상은 작년이다.", "비교해줘"),
    ("설명 글은 세 문단이다.", "설명해줘"),
    ("색상 이름은 영어다.", "색상 추천"),
    ("The form has five fields.", "fill the form"),
    ("The button color is green.", "press the button"),
    ("Table rows alternate.", "draw a table"),
    ("The plan is the Pro tier.", "make a plan"),
    ("Each step is logged.", "next step please"),
    ("The report uses charts from Excel.", "compare these"),
    ("Numbers use commas.", "sort the numbers"),
    ("The box is heavy.", "check the box"),
    ("Images are lazy loaded.", "describe the image"),
    ("コードは週末に整理する。", "コードを説明して"),
)
UNRELATED_UNLISTED = (
    ("검증 환경은 분리돼 있다.", "검증해줘"),
    ("출력 형식은 JSON이다.", "출력해줘"),
    ("순서도는 미로에 있다.", "순서대로 해줘"),
    ("평가 회의는 분기마다 한다.", "평가해줘"),
    ("계산 방식은 선입선출이다.", "계산해줘"),
    ("취소 수수료는 만 원이다.", "취소해줘"),
    ("새 직원은 노트북을 받는다.", "새로 해줘"),
    ("문장 끝에 마침표를 찍는다.", "문장 다듬어줘"),
    ("그림 파일은 PNG로 둔다.", "그림 그려줘"),
    ("단계는 세 개로 나눈다.", "단계별로 해줘"),
    ("The window seat is preferred.", "close the window"),
    ("The report format is PDF.", "format this"),
    ("Keep the first version.", "try another version"),
    ("Ask before you print.", "print it"),
    ("Call notes are private.", "call it"),
    ("Our office has two floors.", "count to two"),
    ("The test account expires in May.", "set up an account"),
    ("Side projects are allowed.", "the other side"),
    ("The short link expires.", "make it short"),
    ("表は三列にする。", "表にして"),
)


class FloorTests(unittest.TestCase):
    def passed(self, pairs: tuple[tuple[str, str], ...]) -> list[str]:
        return [query for summary, query in pairs if query_clears_recall_floor(record(summary), query)]

    def test_short_requests_keep_their_record_and_shed_the_others(self) -> None:
        passed = self.passed(RELEVANT)
        self.assertEqual([query for _, query in RELEVANT if query not in passed], ["서버 접속이 안돼", "약 먹었나?"])
        self.assertEqual(self.passed(UNRELATED), ["show results"])
        self.assertLessEqual(len(self.passed(UNRELATED_UNLISTED)), 9)

    def test_one_specific_word_is_enough_only_in_a_short_request(self) -> None:
        held = record("커밋 메시지는 영어로 쓴다.")
        self.assertTrue(query_clears_recall_floor(held, "커밋해줘"))
        self.assertFalse(query_clears_recall_floor(held, "어제 커밋 이후로 로그인 화면이 느려진 원인 찾아줘"))

    def test_a_name_counts_however_either_side_spells_it(self) -> None:
        for summary, query in (("GPU 서버는 야간에만 쓴다.", "gpu 비었어? 학습을 밤새 돌리고 싶은데"),
                               ("The kami-relay box restarts at night.", "why does KAMI-RELAY drop the messages from yesterday"),
                               ("The iPhone build is signed by Mina.", "the iphone archive step fails on my new laptop")):
            self.assertTrue(query_clears_recall_floor(record(summary), query), query)

    def test_one_ordinary_word_is_not_enough(self) -> None:
        for summary, query in (
            ("The billing service deploys only on Tuesday mornings.", "what happened to the service yesterday"),
            ("Deploy notes for the search team live in the wiki.", "update the notes"),
            ("결제 서비스는 화요일 오전에만 배포한다.", "서비스 이름을 바꿔줘"),
            ("検索サービスのメモはウィキにある。", "色を変えて"),
        ):
            self.assertFalse(query_clears_recall_floor(record(summary), query), query)

    def test_two_words_a_declared_topic_or_a_name_are(self) -> None:
        for held, query in (
            (record("The billing service deploys only on Tuesday mornings."), "when does the billing service deploy"),
            (record("결제 서비스는 화요일 오전에만 배포한다."), "결제 서비스 언제 배포해?"),
            (record("Only on Tuesday mornings.", "billing"), "anything about billing?"),
            (record("Only on Tuesday mornings.", subject="billing-window"), "what about billing"),
            (record("The kami-relay box restarts at night."), "why is kami-relay down"),
            (record("The GPU box restarts at night."), "is the GPU free"),
            (record("検索サービスのメモはウィキにある。"), "検索サービスのメモはどこ"),
        ):
            self.assertTrue(query_clears_recall_floor(held, query), query)

    def test_an_empty_query_clears_nothing(self) -> None:
        for query in ("", "   ", "?"):
            self.assertFalse(query_clears_recall_floor(record("The billing service."), query))


class LiveTurnTests(unittest.TestCase):
    FACTS = tuple(f"The billing service deploys to region {name} on Tuesdays." for name in ("east", "west", "north", "south"))

    def served(self, surface: str, settings: str, question: str, model: str = LEAN_MODEL) -> int:
        harness.reset()
        with harness.homes(settings, BY_NAME[surface]) as made:
            text = harness.recall(made, BY_NAME[surface], model, "live", question, (*harness.FACTS[2:], *self.FACTS))
        return text.count("  <record ")

    def test_at_most_two_records_on_each_surface_that_has_recall(self) -> None:
        question = "which region does the billing service deploy to"
        for surface in ("cli", "tui", "desktop", "omher", "slack", "discord", "telegram"):
            self.assertGreater(self.served(surface, "", question), LEAN_RECALL_RECORDS, surface)
            self.assertEqual(self.served(surface, AUTO, question), LEAN_RECALL_RECORDS, surface)
            self.assertEqual(self.served(surface, AUTO, "please rename the service helper"), 0, surface)
        for surface in ("cron", "subagent"):
            self.assertEqual(self.served(surface, AUTO, question), 0)

    def test_recall_follows_the_turns_model(self) -> None:
        question = "which region does the billing service deploy to"
        self.assertGreater(self.served("tui", AUTO, question, harness.FULL_MODEL), LEAN_RECALL_RECORDS)


class SelectorFloorTests(unittest.TestCase):
    def test_pins_take_no_place_and_the_rest_say_why_they_stayed_out(self) -> None:
        pairs = [reviewed(f"mem-{name}", summary=f"The billing service deploys to region {name}") for name in "abcd"]
        pairs += [reviewed("mem-pin", summary="Answer in Korean"), reviewed("mem-one", summary="The service desk opens at nine")]
        result = selection(pairs, "which region does the billing service deploy to", pins={"mem-pin"},
                           query_fallback=False, relevance_floor=True)
        self.assertEqual(included_ids(result)[0], "mem-pin")
        self.assertEqual(len(included_ids(result)), 1 + LEAN_RECALL_RECORDS)
        self.assertEqual(result.exclusion_reason_counts, {"over_budget": 2, "below_recall_floor": 1})
        self.assertEqual(memory.validate_project_memory_recall_pack(result.pack), [])
        self.assertNotEqual(result.configuration_id, selection(pairs, "x", query_fallback=False).configuration_id)

    def test_a_record_named_by_another_form_of_its_topic_is_still_found(self) -> None:
        pairs = [reviewed("mem-db", summary="Postgres, not SQLite", tags=["ticket"]), reviewed("mem-b", summary="Parser ownership moved")]
        self.assertEqual(included_ids(selection(pairs, "where are the tickets kept", query_fallback=False, relevance_floor=True)), ["mem-db"])
        self.assertEqual(included_ids(selection(pairs, "", query_fallback=False, relevance_floor=True)), [])


if __name__ == "__main__":
    unittest.main()
