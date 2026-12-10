"""V5.2: coverage fixes found by comparing the scanner with GameJob's own lists on
2026-12-09 (pages 2+ never read, server/engine categories not watched, TA titles
dropped, JobKorea tracking URLs filling the queue with copies of one posting)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from src.collector import (Lead, crawl_lists, extract_list, normalized_url, jobkorea_canonical,
                           gamejob_full_title, gamejob_list_form, candidate_title, configure_domains)
from src.classifier import analyze
from src.transport import PublicHTTP, FetchError
from src.monitor import scan, rekey_jobkorea, title_out_of_scope, merge_duplicates
from src.classifier import CLASSIFIER_VERSION
from bs4 import BeautifulSoup

KST = ZoneInfo('Asia/Seoul')
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=KST)
LIST = 'https://www.gamejob.co.kr/Recruit/joblist?menucode=duty&duty=1,2,3,16,18&career_stat=0,2'
GJ = 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No={}'
SOURCE = {'id': 'gamejob', 'name': '게임잡', 'mode': 'html', 'kind': 'gamejob', 'url': LIST,
          'domains': ['gamejob.co.kr'], 'source_class': 'job_board', 'max_list_pages': 6}


def row(no, title, company='테스트 스튜디오'):
    short = title[:18] + '...' if len(title) > 18 else title
    return (f'<tr><td>{company}</td><td><a href="/Recruit/GI_Read/View?GI_No={no}" '
            f"onclick=\"GA_Application_Prdt('02_공고클릭', 'Y', '{title}', '{no}', '{company}')\">{short}</a></td></tr>")


def list_page(rows, total):
    cond = '{&quot;duty&quot;:&quot;1,2,3,16,18&quot;,&quot;dutyArr&quot;:[&quot;1&quot;,&quot;2&quot;],&quot;career_stat&quot;:&quot;0,2&quot;,&quot;menucode&quot;:&quot;duty&quot;}'
    return (f'<html><body><div id="devSearchForm" data-value-json="{cond}"></div>'
            f'<div>전체 ({total})</div><table>{"".join(rows)}</table></body></html>')


class FakeHTTP:
    def __init__(self, pages, list_pages=None):
        self.pages = pages; self.list_pages = list_pages or {}; self.calls = []; self.posts = []; self.requests_made = 0
    def get(self, url):
        self.requests_made += 1; self.calls.append(url)
        obj = self.pages[url]
        if isinstance(obj, Exception): raise obj
        return obj
    def form_post(self, url, fields, referer=None):
        self.requests_made += 1
        page = dict(fields)['page']; self.posts.append((url, page, dict(fields).get('condition[duty]')))
        return self.list_pages[page]


def test_jobkorea_tracking_variants_are_one_posting():
    a = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50465798?Oem_Code=C1&listno=5&logpath=1&sc=630&stext=x&traceId=a1'
    b = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50465798?Oem_Code=C1&listno=11&stext=y&traceId=b2'
    assert jobkorea_canonical(a) == jobkorea_canonical(b) == 'https://www.jobkorea.co.kr/Recruit/GI_Read/50465798'
    configure_domains({'sources': []})
    assert normalized_url(a) == normalized_url(b) == 'https://www.jobkorea.co.kr/Recruit/GI_Read/50465798'


def test_gamejob_full_title_from_click_handler():
    a = BeautifulSoup(row(287071, '[신입] MMORPG 온라인/모바일 게임 클라이언트 프로그래머'), 'html.parser').a
    assert gamejob_full_title(a) == '[신입] MMORPG 온라인/모바일 게임 클라이언트 프로그래머'


@pytest.mark.parametrize('title', ['[드래곤소드] 테크니컬 아티스트(TA) 경력자 모집', '[미래시] TA(테크니컬 아티스트)',
                                   '[컴투스] [AX HUB] 게임 콘텐츠 AI 응용 개발 (전문연구요원)',
                                   '플래닛게임즈 게임 개발 풀스택 부문 신입, 경력직 채용', '[CVS] 서버 개발자'])
def test_target_titles_pass_the_list_filter(title):
    assert candidate_title(title)


def test_gamejob_list_form_reads_filter_and_total():
    fields, total = gamejob_list_form(list_page([row(1, '게임 클라이언트 프로그래머')], 52))
    d = dict(fields)
    assert total == 52 and d['condition[duty]'] == '1,2,3,16,18' and d['pagesize'] == '40'
    assert ('condition[dutyArr][]', '2') in fields


def test_gamejob_pages_two_and_three_are_read():
    page1 = list_page([row(100 + i, f'Unity 클라이언트 프로그래머 {i}') for i in range(40)], 85)
    page2 = '<table>' + ''.join(row(200 + i, f'게임 서버 프로그래머 {i}') for i in range(40)) + '</table>'
    page3 = '<table>' + ''.join(row(300 + i, f'엔진 프로그래머 {i}') for i in range(5)) + '</table>'
    http = FakeHTTP({LIST: page1}, {'2': page2, '3': page3})
    leads, health = crawl_lists({'sources': [SOURCE]}, http, env={})
    ids = {l.url for l in leads}
    assert GJ.format(239) in ids and GJ.format(304) in ids and len(ids) == 85
    assert [p for _, p, _ in http.posts] == ['2', '3']
    h = health[0]
    assert len(h['pages']) == 1 and len(h['list_pages']) == 2
    # Full title from the click handler, not the cut list text.
    assert any(l.title == '게임 서버 프로그래머 39' for l in leads)


def test_form_post_only_to_approved_endpoint():
    with pytest.raises(FetchError) as e:
        PublicHTTP().form_post('https://www.example.com/list', [('page', '2')])
    assert e.value.code == 'form_endpoint_not_approved'


def test_removed_gamejob_posting_is_closed():
    gone = ('<html><body><meta charset="UTF-8"><script>alert(\'존재하지 않는 공고이거나 게재중이지 않는 공고입니다.\');'
            "location.href='/';</script></body></html>")
    job, reason = analyze(Lead('[엔지니어링] 백엔드 엔지니어', GJ.format(286534), '러쉬에잇㈜', 'gamejob'), gone, NOW.date())
    assert job is None and reason == 'closed'


@pytest.mark.parametrize('title,reason', [
    ('[Studio Support Div.] Sr. Client Engineer (7년 이상)', 'senior_title'),
    ('[Publishing Platform Div.] Game Security S/W Engineer (5년 이상)', 'experience_over_3'),
    ('[디벨로켓] 언리얼 게임개발 과정 강사 채용', 'training_not_job'),
    ('[에이지아이코리아] KDT 훈련 직업훈련 강사 모집(AI·언리얼)', 'training_not_job'),
    ('[정규직] 언리얼 엔진(UE) 애니메이터 채용', 'non_programming_role'),
    ('NC AI 게임제작 전액국비지원 취업연수생 모집공고', 'training_not_job'),
    ('[메이플스타/MSW] 게임 플레이 프로그래머', None),
    ('[컴투스] 서머너즈워 차기 RPG 클라이언트 프로그래머 (3년 이상)', None),
])
def test_title_rules_before_any_detail_check(title, reason):
    assert title_out_of_scope(title) == reason


def test_out_of_scope_titles_are_not_fetched():
    page = ('<table>' + row(901, 'Sr. Client Engineer (7년 이상)') + row(902, 'Unity 클라이언트 프로그래머') + '</table>')
    detail = ('<main><h1>Unity 클라이언트 프로그래머</h1><p>경력<br>신입</p><p>고용형태<br>정규직</p>'
              '<p>근무지역<br>서울</p><p>마감일<br>2027-01-10</p><p>게임 개발</p></main>')
    src = dict(SOURCE, url='https://www.gamejob.co.kr/Recruit/joblist?x=1')
    http = FakeHTTP({src['url']: page, GJ.format(902): detail})
    state, health = scan({'sources': [src], 'max_details_per_scan': 10}, {'jobs': {}}, NOW, http, env={})
    assert GJ.format(901) not in http.calls
    assert state['rejected'][GJ.format(901)]['reason'] == 'title_senior_title'
    assert GJ.format(902) in state['jobs'] and health['title_filtered'] == {'senior_title': 1}


def test_one_time_jobkorea_rekey_merges_copies():
    a = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50280920?Oem_Code=C1&listno=6&traceId=a'
    b = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50280920?Oem_Code=C1&listno=2&traceId=b'
    c = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50280920'
    state = {'jobs': {a: {'url': a, 'status': 'closed', 'first_seen': '2026-11-01T00:00:00+09:00', 'last_verified': '2026-12-09'},
                      b: {'url': b, 'status': 'open', 'first_seen': '2026-11-20T00:00:00+09:00', 'last_verified': '2026-12-08',
                          'last_attempt': '2026-12-09T10:00:00+09:00'}},
             'pending': {a: {}, 'https://www.jobkorea.co.kr/Recruit/GI_Read/1?traceId=z': {}},
             'rejected': {}}
    rekey_jobkorea(state)
    assert list(state['jobs']) == [c]
    j = state['jobs'][c]
    assert j['status'] == 'open' and j['first_seen'].startswith('2026-11-01') and j['last_attempt'] is None
    assert list(state['pending']) == ['https://www.jobkorea.co.kr/Recruit/GI_Read/1']


def test_company_bracket_in_title_does_not_block_a_merge():
    base = dict(status='open', first_seen='2026-12-01T00:00:00+09:00', deadline=None, deadline_at=None,
                last_verified='2026-12-09T12:00:00+09:00', tier='review', revision=0, notice='', source='x')
    a = dict(base, url='https://career.netmarble.com/announce/view?anno_id=1812', title='게임 보안 개발자 모집', company='넷마블')
    b = dict(base, url='https://www.jobkorea.co.kr/Recruit/GI_Read/1', title='[넷마블] 게임보안 개발자 모집', company='㈜넷마블')
    assert len(merge_duplicates([a, b], NOW)) == 1


def test_closed_posting_gets_its_company_without_resetting_closed_at():
    url = GJ.format(285892)
    closed_page = ('<main><h1>[무브인터렉티브] 서버 프로그래머 채용</h1><p>접수안내 남은기간 마감되었습니다.</p></main>'
                   '<div>기업정보 기업정보 상세보기 (주)무브인터렉티브 연봉정보 대표자명</div>')
    job = dict(url=url, title='[무브인터렉티브] 서버 프로그래머 채용', company='회사 원문 확인', source='gamejob',
               status='closed', closed_at='2026-12-05T10:00:00+09:00', first_seen='2026-11-01T10:00:00+09:00',
               last_attempt='2026-12-05T10:00:00+09:00', tier='primary', revision=1)
    src = dict(SOURCE, url='https://www.gamejob.co.kr/Recruit/joblist?x=2')
    http = FakeHTTP({src['url']: '<table></table>', url: closed_page})
    state, _ = scan({'sources': [src], 'max_details_per_scan': 5}, {'jobs': {url: job}, 'classifier_version': CLASSIFIER_VERSION,
                                                                    'url_scheme': 3}, NOW, http, env={})
    j = state['jobs'][url]
    assert j['company'] == '(주)무브인터렉티브' and j['closed_at'] == '2026-12-05T10:00:00+09:00'
    assert j['company_backfill_tried'] is True and j['status'] == 'closed'
    # Tried once only.
    http2 = FakeHTTP({src['url']: '<table></table>'})
    scan({'sources': [src], 'max_details_per_scan': 5}, state, NOW + timedelta(hours=6), http2, env={})
    assert url not in http2.calls


@pytest.mark.parametrize('title,reason', [
    ('[DRIMAGE-K스튜디오] 게임 개발 PM(MMORPG)', 'non_programming_role'),
    ('게임 개발 기획자 모집', 'non_programming_role'),
    ('[넥슨게임즈] 기획, 프로그래밍, 아트 전분야, PM 모집', None),
    ('[넥슨] 게임 개발 전 분야 모집 (게임기획/게임프로그래밍/게임아트)', None),
    ('플래닛게임즈 게임 개발 풀스택 부문 신입, 경력직 채용', None),
])
def test_generic_game_development_does_not_outweigh_a_non_programming_role(title, reason):
    assert title_out_of_scope(title) == reason


def test_job_removed_from_a_greenhouse_board_is_closed():
    import yaml, copy
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / 'config.yaml').read_text())
    s = copy.deepcopy(next(x for x in cfg['sources'] if x['id'] == 'krafton_bluehole'))
    def row(i, title):
        return {'id': i, 'title': title, 'absolute_url': f'https://job-boards.greenhouse.io/bluehole/jobs/{i}',
                'content': '<p>게임 개발</p><p>경력: 신입</p><p>게임 서버 프로그래밍</p><p>근무지역: 서울</p>',
                'location': {'name': '서울'}, 'updated_at': '2026-12-01T00:00:00Z'}
    class GH:
        requests_made = 0
        def __init__(self, rows): self.rows = rows
        def greenhouse_json(self, board, jobid=None):
            self.requests_made += 1
            if jobid is None: return {'jobs': self.rows}
            return next(r for r in self.rows if str(r['id']) == str(jobid))
    a, b = row(8511473002, '[Bluehole Studio] 서버 개발자 - Project V'), row(8511473003, '[Bluehole Studio] 클라이언트 프로그래머')
    state, _ = scan({'sources': [s]}, {'jobs': {}}, NOW, GH([a, b]), env={})
    url = a['absolute_url']
    assert state['jobs'][url]['status'] == 'open'
    state, _ = scan({'sources': [s]}, state, NOW + timedelta(hours=5), GH([b]), env={})
    assert state['jobs'][url]['status'] == 'closed' and state['jobs'][url]['last_error'] == 'removed_from_official_list'
    assert state['jobs'][b['absolute_url']]['status'] == 'open'


def _bare_page(title, exp='신입'):
    return (f'<html><body><main><h1>{title}</h1><p>경력<br>{exp}</p><p>고용형태<br>정규직</p>'
            f'<p>근무지역<br>서울</p><p>마감일<br>채용시 마감</p><section>게임 개발 스튜디오</section></main></body></html>')


@pytest.mark.parametrize('title,src,kept', [
    ('[피닉스다트 게임스튜디오] 신입 게임 클라이언트 모집', 'gamejob', True),
    ('[신입] 산업기능요원 보충역 (클라이언트/서버)', 'gamejob', True),
    ('클라이언트 정규직(수습 3개월) | 신입 및 경력 | 상시채용중', 'kog', True),
    ('전문연구요원 서버', 'kog', True),
    ('클라이언트 영업 담당자', 'gamejob', False),
    ('게임 서버 운영 담당자', 'gamejob', False),
])
def test_bare_client_and_server_titles_are_programming_roles(title, src, kept):
    lead = Lead(title, GJ.format(990000 + len(title)), '테스트 게임즈', src, {'_source_class': 'official_careers' if src == 'kog' else 'job_board'})
    job, reason = analyze(lead, _bare_page(title), NOW.date())
    assert (job is not None) == kept, reason


def test_rule_change_gives_classifier_rejections_a_fresh_look():
    from src.monitor import reclassify_stored
    state = {'jobs': {}, 'rejected': {'a': {'reason': 'role_unclear_or_not_programming'}, 'b': {'reason': 'experience_over_3'},
                                      'c': {'reason': 'request_budget_reached'}}}
    reclassify_stored(state, NOW)
    assert sorted(state['rejected']) == ['b', 'c']


def test_open_postings_are_rechecked_after_three_hours():
    from src.monitor import choose_queue
    url = GJ.format(1)
    state = {'jobs': {url: {'url': url, 'title': '게임 클라이언트 프로그래머', 'company': 'T', 'source': 'gamejob',
                            'status': 'open', 'last_attempt': NOW.isoformat(), 'last_verified': NOW.isoformat()}}, 'rejected': {}}
    assert choose_queue([], state, NOW + timedelta(hours=2), 10) == []
    assert [l.url for l in choose_queue([], state, NOW + timedelta(hours=3), 10)] == [url]


def test_run_with_nothing_due_is_not_reported_as_degraded():
    url = GJ.format(2)
    state = {'jobs': {url: {'url': url, 'title': '게임 클라이언트 프로그래머', 'company': 'T', 'source': 'gamejob', 'status': 'open',
                            'first_seen': NOW.isoformat(), 'last_attempt': NOW.isoformat(), 'last_verified': NOW.isoformat(),
                            'tier': 'primary', 'revision': 0}},
             'rejected': {}, 'classifier_version': CLASSIFIER_VERSION, 'url_scheme': 3}
    src = dict(SOURCE, url='https://www.gamejob.co.kr/Recruit/joblist?x=3')
    _, health = scan({'sources': [src], 'max_details_per_scan': 5}, state, NOW + timedelta(hours=1),
                     FakeHTTP({src['url']: '<table></table>'}), env={})
    assert health['run_status'] == 'nothing_due' and health['detail_attempts'] == 0
