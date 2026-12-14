"""V5.1: fixes found by checking every calendar event against its original posting
on 2026-12-09 (closed Incruit postings shown open, undated postings on past dates,
duplicates, art internships, missing company names, dropped closing times)."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
import pytest
from src.classifier import analyze, deadline, posting_explicitly_closed, page_company
from src.collector import Lead
from src.calendar_feed import make_ics, review_day
from src.monitor import merge_duplicates, reclassify_stored

KST = ZoneInfo('Asia/Seoul')
NOW = datetime(2026, 12, 9, 13, 0, tzinfo=KST)
TODAY = NOW.date()

INCRUIT_CLOSED = ('<html><body><header>진행중 이벤트 마감된 이벤트</header><main>'
                  '<h1>Gameplay Software Engineer - Unannounced Project</h1>'
                  '<div>스크랩 <span>마감된 공고</span></div><p>본 채용정보는 마감 되었습니다.</p>'
                  '<p>접수기간 및 방법 마감되었습니다. 시작 2026.10.12 (월) 00:00 마감 2026.10.19 (월) 11:11</p>'
                  '</main><footer>게시중단 요청 6. 마감된 채용정보</footer></body></html>')
INCRUIT_OPEN = ('<html><body><header>진행중 이벤트 마감된 이벤트</header><main>'
                '<h1>AI엔지니어 모집 - 게임 에이전트(VLM)</h1><div>스크랩 D-22 홈페이지 지원</div>'
                '<p>경력<br>경력무관</p><p>근무지역<br>서울</p>'
                '<p>접수기간 및 방법 남은기간 시작 2026.12.01 (화) 00:00 마감 2026.12.31 (목) 23:59</p>'
                '</main><footer>게시중단 요청 6. 마감된 채용정보</footer></body></html>')


def test_incruit_closed_banner_is_detected():
    assert posting_explicitly_closed(INCRUIT_CLOSED)


def test_open_incruit_page_is_not_closed_by_its_footer_or_menu():
    assert not posting_explicitly_closed(INCRUIT_OPEN)


def test_incruit_closed_posting_is_rejected_as_closed():
    lead = Lead('Gameplay Software Engineer - Unannounced Project',
                'https://job.incruit.com/jobdb_info/jobpost.asp?job=2609230000090', 'EA KOREA', 'incruit', {})
    job, reason = analyze(lead, INCRUIT_CLOSED, TODAY)
    assert job is None and reason == 'closed'


@pytest.mark.parametrize('raw,day,at', [
    ('마감일 2026.12.21(월) 11시 00분 접수방법 홈페이지 지원', '2026-12-21', '2026-12-21T11:00:00+09:00'),
    ('마감일 2026.12.21(월) 18시', '2026-12-21', '2026-12-21T18:00:00+09:00'),
    ('접수기간 및 방법 시작 2026.12.01 (화) 00:00 마감 2027.01.03 (일) 23:59', '2027-01-03', '2027-01-03T23:59:00+09:00'),
    ('마감일 2027-05-11(화) 17:00', '2027-05-11', '2027-05-11T17:00:00+09:00'),
    ('마감일 2026-12-21(월)', '2026-12-21', None),
])
def test_deadline_keeps_the_closing_time(raw, day, at):
    d = deadline(raw)
    assert d['deadline'] == day and d['deadline_at'] == at


@pytest.mark.parametrize('raw', ['마감일은 기업의 사정으로 인해 조기 마감 또는 변경될 수 있습니다',
                                 '남은기간 채용시 마감 시작일 2026-12-07(월)'])
def test_bare_marker_without_a_following_date_is_not_a_deadline(raw):
    assert deadline(raw)['deadline'] is None


GJ_PAGE = ('<html><body><main><h1>[웹젠] 서버 프로그래머 모집</h1><p>경력<br>신입</p>'
           '<p>근무지역<br>경기 > 성남시</p><p>마감일<br>채용시 마감</p><section>게임 개발</section></main>'
           '<div>기업정보 기업정보 상세보기 (주)웹젠 연봉정보 대표자명 김태영</div></body></html>')


def test_company_name_read_from_gamejob_company_box():
    assert page_company(GJ_PAGE) == '(주)웹젠'
    lead = Lead('[웹젠] 서버 프로그래머 모집', 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=1',
                '회사 원문 확인', 'gamejob', {})
    job, reason = analyze(lead, GJ_PAGE, TODAY)
    assert reason == 'matched' and job['company'] == '(주)웹젠'


def _page(title):
    return (f'<html><body><main><h1>{title}</h1><p>경력<br>신입</p><p>고용형태<br>인턴</p>'
            f'<p>근무지역<br>서울</p><p>마감일<br>채용시 마감</p><section>게임 개발 스튜디오</section></main></body></html>')


@pytest.mark.parametrize('title,kept', [
    ('채용 전환형 상시 인턴 (애니메이션)', False),
    ('채용 전환형 상시 인턴 (3D캐릭터)', False),
    ('채용 전환형 상시 인턴 (2D캐릭터)', False),
    ('[OliveTree Games] 게임 아트 AI 인턴', False),
    ('[하이페라] 채용 연계형 인턴십 - AI 애니메이션 크리에이터', False),
    ('채용 전환형 상시 인턴 (클라이언트)', True),
    ('애니메이션 프로그래머 (신입)', True),
])
def test_art_and_content_titles_leave_the_feeds(title, kept):
    lead = Lead(title, 'https://www.kog.co.kr/recruit/apply?uid=1', 'KOG', 'kog',
                {'_source_class': 'official_careers'})
    job, reason = analyze(lead, _page(title), TODAY)
    assert (job is not None) == kept, reason


def test_reclassify_removes_stored_art_internship():
    state = {'jobs': {'u1': {'title': '채용 전환형 상시 인턴 (애니메이션)', 'company': 'KOG', 'status': 'open'},
                      'u2': {'title': '채용 전환형 상시 인턴 (클라이언트)', 'company': 'KOG', 'status': 'open',
                             'type': 'program'}},
             'rejected': {}}
    reclassify_stored(state, NOW)
    assert 'u1' not in state['jobs'] and 'u2' in state['jobs']


def _job(url, title='[신입] 모바일 RTS 서버 프로그래머', company='㈜이스트게임즈', status='open',
         first_seen='2026-10-12T17:46:01+09:00', dl=None, verified='2026-12-09T12:49:15+09:00', tier='primary'):
    return dict(url=url, title=title, company=company, status=status, first_seen=first_seen, deadline=dl,
                deadline_at=None, last_verified=verified, tier=tier, revision=0, updated_at=first_seen,
                source='gamejob', notice='')


def test_open_undated_posting_is_on_todays_date():
    # 2026-12-14: postings without a deadline (채용 완료 시) are shown on the
    # scan's date and the next day, so they are always on the current date.
    j = _job('u')
    day, moved = review_day(j, NOW)
    assert day == TODAY and moved == (TODAY - date(2026, 10, 12)).days
    ics = make_ics([j], NOW).replace('\r\n ', '')
    assert f'DTSTART;VALUE=DATE:{TODAY:%Y%m%d}' in ics and 'DTEND;VALUE=DATE:20261211' in ics
    assert '오늘 날짜로 옮겨 표시' in ics and 'BEGIN:VALARM' not in ics
    # The next day's scan moves it again, with a higher SEQUENCE so calendars update.
    later = make_ics([j], NOW.replace(day=10))
    assert 'DTSTART;VALUE=DATE:20261210' in later
    seq = lambda text: int(text.split('SEQUENCE:')[1].split('\r\n')[0])
    assert seq(later) == seq(make_ics([j], NOW)) + 1


def test_closed_postings_keep_their_dates_and_new_ones_alert_once():
    closed = _job('c', status='closed')
    assert review_day(closed, NOW) == (date(2026, 10, 14), 0)
    assert 'DTEND;VALUE=DATE:20261015' in make_ics([closed], NOW)
    fresh = _job('f', first_seen='2026-12-09T12:00:00+09:00')
    assert review_day(fresh, NOW) == (TODAY, 0)
    ics = make_ics([fresh], NOW)
    # One alarm, 09:00 KST the next morning (00:00 UTC).
    assert ics.count('BEGIN:VALARM') == 1 and 'TRIGGER;VALUE=DATE-TIME:20261210T000000Z' in ics


def test_dated_posting_is_unchanged():
    ics = make_ics([_job('d', dl='2026-12-21')], NOW)
    assert 'DTSTART;VALUE=DATE:20261221' in ics


def test_same_job_on_several_boards_becomes_one_event():
    a = _job('https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=287511',
             title='[PC 던전앤파이터] 프로그래밍/기획/AI엔지니어 (근무지 제주)', company='네오플', dl='2026-12-21')
    b = _job('https://www.jobkorea.co.kr/Recruit/GI_Read/50465798',
             title='[PC 던전앤파이터] 프로그래밍/기획/AI엔지니어 (근무지 제주)', company='㈜네오플', dl='2026-12-21',
             verified='2026-12-09T00:27:39+09:00')
    out = merge_duplicates([a, b], NOW)
    assert len(out) == 1 and out[0]['url'] == a['url']
    assert b['url'] in out[0]['notice']
    # The JobKorea copy states the closing time (11:00), so it wins the tie.
    b['deadline_at'] = '2026-12-21T11:00:00+09:00'
    out = merge_duplicates([a, b], NOW)
    assert out[0]['url'] == b['url'] and a['url'] in out[0]['notice']


def test_open_copy_beats_closed_repost_and_spacing_is_ignored():
    old = _job('old', title='[신입] MMORPG 온라인/모바일 게임 클라이언트 프로그래머', status='closed')
    new = _job('new', title='[신입]  MMORPG 온라인 / 모바일 게임 클라이언트 프로그래머')
    out = merge_duplicates([old, new], NOW)
    assert [j['url'] for j in out] == ['new']


def test_short_title_merges_when_company_is_exactly_the_same():
    a = _job('a', title='[부산] 게임 서버 프로그래머', company='㈜마상소프트', dl='2026-12-30')
    b = _job('b', title='[부산] 게임 서버 프로그래머', company='마상소프트', dl='2026-12-30')
    old = _job('o', title='DevOps 엔지니어', company='㈜위메이드', status='closed')
    new = _job('n', title='DevOps 엔지니어', company='㈜위메이드', dl='2026-12-15')
    out = merge_duplicates([a, b, old, new], NOW)
    assert sorted(j['url'] for j in out) == ['a', 'n']


def _jobkorea(text, valid_through):
    return ('<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting",'
            f'"title":"[빈딕투스: 디파잉 페이트] 서버 프로그래머","validThrough":"{valid_through}",'
            '"hiringOrganization":{"name":"㈜넥슨"}}</script></head><body><main><h1>[빈딕투스: 디파잉 페이트] 서버 프로그래머</h1>'
            '<p>경력<br>경력무관</p><p>근무지역<br>경기 > 성남시</p><section>게임 개발</section></main>'
            f'<div>접수기간 · 방법 시작일 2026.11.02(월) {text}</div></body></html>')


def test_jobkorea_rolling_posting_ignores_placeholder_valid_through():
    lead = Lead('[빈딕투스: 디파잉 페이트] 서버 프로그래머', 'https://www.jobkorea.co.kr/Recruit/GI_Read/50280920',
                '㈜넥슨', 'jobkorea', {})
    job, reason = analyze(lead, _jobkorea('마감일 상시채용', '2027-11-01T15:00'), TODAY)
    assert reason == 'matched' and job['deadline'] is None and job['until_filled'] is True


def test_jobkorea_real_valid_through_is_kept():
    lead = Lead('[빈딕투스: 디파잉 페이트] 서버 프로그래머', 'https://www.jobkorea.co.kr/Recruit/GI_Read/50280921',
                '㈜넥슨', 'jobkorea', {})
    job, reason = analyze(lead, _jobkorea('', '2026-12-31T23:59'), TODAY)
    assert reason == 'matched' and job['deadline'] == '2026-12-31'


def test_different_jobs_are_not_merged():
    jobs = [_job('a', title='서버 프로그래머', company='넥슨'),
            _job('b', title='서버 프로그래머', company='엔씨'),
            _job('c', title='[프로젝트DL] 서버 프로그래머 (근무지 서울지사)', company='네오플'),
            _job('d', title='[프로젝트DL] 서버 프로그래머 (근무지 서울지사)', company='컴투스')]
    assert len(merge_duplicates(jobs, NOW)) == 4


def test_dated_and_rolling_postings_go_to_separate_calendars(tmp_path):
    from src.monitor import publish
    dated = _job('https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=1', dl='2026-12-21')
    rolling = _job('https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=2', title='[넥슨] 서버 프로그래머', company='넥슨')
    state = {'jobs': {j['url']: j for j in (dated, rolling)}, 'rejected': {}}
    publish({'sources': []}, state, {'sources': []}, NOW, tmp_path)
    read = lambda name: (tmp_path / 'site' / name).read_text('utf-8')
    assert 'GI_No=1' in read('deadline.ics') and 'GI_No=2' not in read('deadline.ics')
    assert 'GI_No=2' in read('rolling.ics') and 'GI_No=1' not in read('rolling.ics')
    assert '상시 채용' in read('rolling.ics') and '넥슨 · 상시 · ' in read('rolling.ics')
