"""V5: experience-first feeds, title markers beat page boilerplate, and
non-programming 'engineer' titles stay out of the entry feed."""
from datetime import date
import pytest
from src.classifier import classify, analyze, experience, role_class
from src.collector import Lead

TODAY = date(2026, 12, 9)
GJ = 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No={}'


def page(title, exp='', extra=''):
    exp_line = f'<p>경력<br>{exp}</p>' if exp else ''
    return (f'<html><body><nav>신입·경력·경력무관</nav><main><h1>{title}</h1>{exp_line}'
            f'<p>고용형태<br>정규직</p><p>근무지역<br>서울</p><p>마감일<br>채용시 마감</p>'
            f'<section>게임 개발 스튜디오. {extra}</section></main></body></html>')


def run(title, exp='', source='gamejob', company='테스트 게임사', extra='', meta=None, n=1):
    lead = Lead(title, GJ.format(900000 + n), company, source, meta or {})
    return analyze(lead, page(title, exp, extra), TODAY)


@pytest.mark.parametrize('title,feed', [
    ('[신입] MMORPG 온라인/모바일 게임 클라이언트 프로그래머', 'primary'),
    ('[신입] 모바일 RTS 서버 프로그래머', 'primary'),
    ('Unity 게임 클라이언트 프로그래머 (신입)', 'primary'),
    ('[겨울 인턴십] 엔지니어링_게임 개발 엔지니어', 'primary'),
    ('채용 전환형 상시 인턴 (클라이언트)', 'primary'),
    ('테크니컬 아티스트 (신입)', 'primary'),
])
def test_entry_level_target_roles_reach_entry_feed(title, feed):
    job, reason = run(title, '신입')
    assert reason == 'matched', reason
    assert job['tier'] == feed


@pytest.mark.parametrize('title', [
    '[샌드박스] Test Engineer 담당 (계약직) 모집',
    '[경력] Voice Recording Engineer / Game Voice Editor',
    'AI 사운드 엔지니어 (계약직)',
    '[Infra Div.] IT Engineer (경력 무관 / 계약직)',
    '[체험형 인턴] 글로벌 사업 인턴 채용',
    '[체험형 인턴] 게임 퍼블리싱 지원 인턴 채용',
    '[AI본부] 게임 아트 어시스턴트 (인턴)',
    'Unreal 캐릭터 아티스트',
])
def test_non_programming_engineer_and_business_titles_excluded(title):
    job, reason = run(title, '신입')
    assert job is None and reason == 'non_programming_role'


@pytest.mark.parametrize('title', [
    '[Publishing Platform Div.] Game Security S/W Engineer (5년 이상 / 계약직)',
    '글로벌 캐주얼 게임 클라이언트 개발 (5년 이상)',
    '[Studio Support Div.] Sr. Client Engineer (7년 이상)',
])
def test_title_years_over_three_beat_page_boilerplate(title):
    job, reason = run(title, '', extra='신입 환영')
    assert job is None


def test_three_years_in_title_is_stretch_not_entry():
    job, _ = run('[컴투스] [야구 프로젝트] Unity 클라이언트 프로그래머 (3년 이상)', '신입')
    assert job and job['tier'] == 'stretch' and job['min_years'] == 3


def test_bracket_kyeongryeok_without_years_goes_to_review():
    job, _ = run('[경력] MMORPG 온라인/모바일 게임 클라이언트 프로그래머')
    assert job and job['tier'] == 'review'
    assert job['experience_bucket'] == 'experienced_unspecified'


def test_filter_chips_do_not_create_kyeongryeok_mugwan():
    xp = experience('신입·경력·경력무관\n게임 클라이언트 개발', '게임 클라이언트 프로그래머')
    assert xp['experience_bucket'] == 'unknown'


@pytest.mark.parametrize('title', ['[LOST ARK] 게임 데이터엔지니어 담당 모집', '[AI본부] 웹 프론트엔드 엔지니어 (인턴)', '[기어세컨드] 게임 플랫폼 개발자'])
def test_adjacent_roles_go_to_secondary_feed(title):
    job, reason = run(title, '경력무관')
    assert reason == 'matched' and job['tier'] == 'secondary'


@pytest.mark.parametrize('title,company', [
    ('[KT공식/채용시마감] 2026 신입/경력 공채-판매사 & CS', '㈜준텔레콤'),
    ('2026년 12월 캐논코리아 신입사원 채용 인턴전형(채용연계형)', '캐논코리아(주)'),
    ('반도체 장비 물류관리사 신입사원 공채모집', '㈜엔에프티한국'),
])
def test_general_board_non_game_programs_excluded(title, company):
    job, reason = run(title, '신입', source='incruit', company=company)
    assert job is None


def test_general_board_game_company_internship_programme_kept_for_review():
    from src import classifier
    classifier.KNOWN_GAME_COMPANIES.clear()
    job, reason = run('2027 크래프톤 채용연계형 인턴십', '신입', source='incruit', company='(주)크래프톤')
    assert job is None  # unknown company + no game word on a general board
    classifier.register_game_companies(['크래프톤'])
    job2, _ = run('2027 크래프톤 채용연계형 인턴십', '신입', source='incruit', company='(주)크래프톤', n=2)
    assert job2 and job2['tier'] == 'review' and job2['type'] == 'program'
    classifier.KNOWN_GAME_COMPANIES.clear()


def test_official_list_hints_are_used_and_qa_category_excluded():
    hints = {'career': '신입', 'category': 'QA', 'company': '스마일게이트'}
    job, reason = run('[샌드박스] 게임 테스트 담당', meta={'_list_hints': hints})
    assert job is None and reason == 'non_programming_role'
    hints2 = {'career': '경력무관', 'category': '프로그래밍'}
    job2, _ = run('[LOST ARK] 클라이언트 프로그래머', meta={'_list_hints': hints2}, n=2)
    assert job2 and job2['experience_bucket'] == 'no_experience_requirement' and job2['tier'] == 'primary'
