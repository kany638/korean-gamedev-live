"""V5.2 follow-up (2026-12-10): the remaining limits found by the full check —
robots.txt evaluated per RFC 9309, postings whose page keeps failing, KOG's two
links per opening, NC's link-less job cards, misread JobKorea headhunting rows,
non-game Unreal work, and GameJob rows without a company."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from bs4 import BeautifulSoup
from src.transport import Robots, UA, FetchError
from src.collector import (Lead, extract_list, normalized_url, canonical_posting_url, gamejob_company,
                           configure_domains, TITLE_TAIL)
from src.classifier import analyze, jobkorea_page_title, CLASSIFIER_VERSION
from src.monitor import scan, rekey_jobkorea, title_out_of_scope

KST = ZoneInfo('Asia/Seoul')
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=KST)

XL = ('User-agent: *\nDisallow: /\nAllow: /appsite/\nAllow: /bbs/appsite/\nAllow: /app/jobnotice/\n\n'
      'User-agent: Googlebot\nUser-agent: Yeti\nAllow: /\n')


@pytest.mark.parametrize('robots,path,allowed', [
    (XL, '/app/jobnotice/list', True),          # the longer Allow beats "Disallow: /"
    (XL, '/appsite/company/index', True),
    (XL, '/career/job', False),
    ('User-agent: *\nDisallow: /recruit?\n', '/recruit/10221', True),
    ('User-agent: *\nDisallow: /recruit?\n', '/recruit?corpCodes=AG', False),
    ('User-agent: *\nAllow: /\nDisallow: /*/attachFile\n', '/x/attachFile', False),
    ('User-agent: *\nDisallow: /*.pdf$\n', '/a.pdf', False),
    ('User-agent: *\nDisallow: /*.pdf$\n', '/a.pdf?x=1', True),
    ('User-agent: *\nAllow: /\n\nUser-agent: KoreanGameDevLiveCalendar\nDisallow: /\n', '/jobs', False),
    ('User-agent: *\nDisallow: /a\nAllow: /a\n', '/a', True),   # tie: Allow wins
    ('User-agent: Googlebot\nDisallow: /\n', '/jobs', True),     # no group for us
])
def test_robots_follows_rfc_9309(robots, path, allowed):
    assert Robots(robots, UA).can_fetch('https://example.com' + path) is allowed


def test_kog_application_form_and_posting_are_one_url():
    assert canonical_posting_url('https://www.kog.co.kr/recruit/apply?uid=138') == 'https://www.kog.co.kr/recruit/notice/138'
    configure_domains({'sources': []})
    assert normalized_url('https://www.kog.co.kr/recruit/apply?uid=224') == normalized_url('https://www.kog.co.kr/recruit/notice/224')


def test_one_time_rekey_merges_kog_duplicates():
    a, b = 'https://www.kog.co.kr/recruit/apply?uid=138', 'https://www.kog.co.kr/recruit/notice/138'
    state = {'jobs': {a: {'url': a, 'status': 'open', 'first_seen': '2026-10-12T00:00:00+09:00', 'last_verified': '2026-12-10'},
                      b: {'url': b, 'status': 'open', 'first_seen': '2026-12-09T00:00:00+09:00', 'last_verified': '2026-12-09'}},
             'pending': {}, 'rejected': {}}
    rekey_jobkorea(state)
    assert list(state['jobs']) == [b] and state['jobs'][b]['first_seen'].startswith('2026-10-12')


@pytest.mark.parametrize('raw,clean', [
    ('클라이언트 정규직(수습 3개월) | 신입 및 경력 | 상시채용중', '클라이언트'),
    ('채용 전환형 상시 인턴 (클라이언트) 인턴직 | 상시채용중', '채용 전환형 상시 인턴 (클라이언트)'),
    ('[신입] 게임 서버 프로그래머', '[신입] 게임 서버 프로그래머'),
])
def test_list_metadata_is_stripped_from_titles(raw, clean):
    assert TITLE_TAIL.sub('', raw).strip() == clean


def test_gamejob_company_from_click_handler():
    a = BeautifulSoup("<a href=\"/Recruit/GI_Read/View?GI_No=1\" onclick=\"GA_Application_Prdt('02_공고클릭', 'Y', "
                      "'[마비노기 모바일] 게임 로직 프로그래머 모집', '283339', '데브캣', 'Sword 채용관')\">x</a>", 'html.parser').a
    assert gamejob_company(a) == '데브캣'


NC_CARD = ('<ul class="apply-list applyListWrap"><li><a href="javascript:void(0)" class="panel slat-bttn applyDetailBtn" '
           'data-index="{id}" data-regopid="NCH"><span class="apply-company-name">NC</span><strong class="career">{career}</strong>'
           '<span class="field tcp">Development</span><p class="subject">{title}</p><div class="date">'
           '<strong class="d-day-count">D-40</strong><span class="term">2026.12.01 ~ 2027.01.19</span></div></a></li></ul>')


def nc_source():
    import yaml, copy
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / 'config.yaml').read_text())
    configure_domains(cfg)
    return copy.deepcopy(next(s for s in cfg['sources'] if s['id'] == 'nc'))


def test_nc_job_cards_become_posting_links_with_the_end_date():
    s = nc_source()
    html = NC_CARD.format(id=101600, career='신입', title='[AION2] 클라이언트 프로그래머 모집')
    leads = extract_list(html, s, 'https://careers.ncsoft.com/apply/list')
    assert [l.url for l in leads] == ['https://careers.ncsoft.com/apply/view/101600?companyId=NCH']
    hints = leads[0].metadata['_list_hints']
    assert hints['deadline'] == '2027.01.19' and hints['career'] == '신입'
    detail = ('<main><h1>[AION2] 클라이언트 프로그래머 모집</h1><p>Development > Programming > Client</p>'
              '<p>근무지역<br>경기 > 성남시</p><section>게임 클라이언트 개발 업무</section></main>')
    job, reason = analyze(leads[0], detail, NOW.date())
    assert reason == 'matched' and job['deadline'] == '2027-01-19' and job['tier'] == 'primary'


def test_jobkorea_headhunting_row_uses_the_page_title():
    page = ('<html><head><title>대기업 : 중견 게임사 신규 플젝 시니어부터 리더급까지(00명) | 잡코리아 헤드헌팅</title></head>'
            '<body><main><h1>500여명의 직원의 게임개발사</h1><p>신규 프로젝트 게임 클라이언트 및 서버 개발, 시니어부터 리더급까지 모집합니다.</p>'
            '<p>근무지역<br>서울</p><p>고용형태<br>정규직</p></main></body></html>')
    assert jobkorea_page_title(page) == ('중견 게임사 신규 플젝 시니어부터 리더급까지(00명)', '헤드헌팅 · 대기업')
    lead = Lead('500여명의 직원의 게임개발사', 'https://www.jobkorea.co.kr/Recruit/GI_Read/50102122', '중견 게임사 신규 플젝 시니어', 'jobkorea', {})
    job, reason = analyze(lead, page, NOW.date())
    assert job is None and reason == 'senior_title'


def test_regular_jobkorea_page_title():
    assert jobkorea_page_title('<title>㈜네오플 채용 - [PC 던전앤파이터] 프로그래밍/기획/AI엔지니어 (근무지 제주) | 잡코리아</title>') == \
        ('[PC 던전앤파이터] 프로그래밍/기획/AI엔지니어 (근무지 제주)', '㈜네오플')


@pytest.mark.parametrize('title', ['AI & 디지털트윈 공정 시뮬레이션 엔지니어', '[경력] 언리얼 엔진 개발자 (제조업 AI 시뮬레이션 개발)',
                                   '물리기반 센서 시뮬레이션 Integration Engineer (1년 계약직)', 'BIM 엔지니어(경력)를 모집합니다.'])
def test_unreal_work_outside_games_is_not_game_development(title):
    assert title_out_of_scope(title) == 'not_game_development'


def test_page_failing_for_three_days_is_closed():
    url = 'https://www.actoz.com/recruit/careers/200?cpage=1'
    job = dict(url=url, title='[기술지원본부] 인프라팀 시스템엔지니어 채용', company='액토즈소프트', source='actoz_test',
               status='open', first_seen='2026-10-13T00:00:00+09:00', last_verified='2026-11-12T21:38:39+09:00',
               last_attempt='2026-12-10T07:00:00+09:00', tier='review', revision=0)
    src = {'id': 'actoz_test', 'name': 'Actoz', 'mode': 'html', 'kind': 'official', 'url': 'https://www.actoz.com/recruit/careers',
           'domains': ['actoz.com'], 'source_class': 'official_careers', 'company': '액토즈소프트'}
    class H:
        requests_made = 0
        def get(self, u):
            self.requests_made += 1
            if u == src['url']: return '<main>no programming roles</main>'
            raise FetchError('http_500')
    state, _ = scan({'sources': [src], 'max_details_per_scan': 5}, {'jobs': {url: job}, 'classifier_version': CLASSIFIER_VERSION, 'url_scheme': 3},
                    NOW, H(), env={})
    assert state['jobs'][url]['status'] == 'closed' and state['jobs'][url]['last_error'] == 'page_error_for_3_days'


def test_recently_verified_page_with_one_error_stays_open():
    url = 'https://www.actoz.com/recruit/careers/219/korean'
    job = dict(url=url, title='게임 서버 프로그래머', company='액토즈소프트', source='actoz_test', status='open',
               first_seen='2026-12-01T00:00:00+09:00', last_verified='2026-12-10T07:00:00+09:00',
               last_attempt='2026-12-10T07:00:00+09:00', tier='primary', revision=0)
    src = {'id': 'actoz_test', 'name': 'Actoz', 'mode': 'html', 'kind': 'official', 'url': 'https://www.actoz.com/recruit/careers',
           'domains': ['actoz.com'], 'source_class': 'official_careers', 'company': '액토즈소프트'}
    class H:
        requests_made = 0
        def get(self, u):
            if u == src['url']: return '<main></main>'
            raise FetchError('http_500')
    state, _ = scan({'sources': [src], 'max_details_per_scan': 5}, {'jobs': {url: job}, 'classifier_version': CLASSIFIER_VERSION, 'url_scheme': 3},
                    NOW, H(), env={})
    assert state['jobs'][url]['status'] == 'open'


class _Resp:
    def __init__(self, text='', status=200, location=None):
        self.text = text; self.status_code = status; self.headers = {'Location': location} if location else {}
        self.encoding = 'utf-8'; self.apparent_encoding = 'utf-8'; self._content = text.encode()
    def iter_content(self, n): yield self._content


class _Session:
    def __init__(self, pages): self.pages = pages; self.headers = {}
    def get(self, url, **kw): return self.pages.get(url, _Resp('', 404))
    def post(self, url, **kw): return self.pages.get(url, _Resp('', 404))


def _http(pages):
    from src.transport import PublicHTTP
    return PublicHTTP(delay=0, session=_Session(pages))


def test_robots_redirect_to_bare_domain_is_followed():
    h = _http({'https://www.neptunecompany.kr/robots.txt': _Resp('', 301, 'https://neptunecompany.kr/robots.txt'),
               'https://neptunecompany.kr/robots.txt': _Resp('User-agent: *\nDisallow: /admin/\n')})
    h._robots_allowed('https://www.neptunecompany.kr/recruit')
    with pytest.raises(FetchError, match='robots_disallowed'):
        h._robots_allowed('https://www.neptunecompany.kr/admin/x')


def test_robots_that_is_a_web_page_means_no_rules():
    h = _http({'https://www.gravity.co.kr/robots.txt': _Resp('<!DOCTYPE html><html><body>Gravity</body></html>')})
    h._robots_allowed('https://www.gravity.co.kr/en/recruit/jobopening/list')
    assert h.robots['www.gravity.co.kr'] is None


def test_robots_redirect_to_plain_http_is_not_followed():
    h = _http({'https://www.haegin.kr/robots.txt': _Resp('', 302, 'http://errdoc.example.io/404.html')})
    with pytest.raises(FetchError, match='unsafe_url'):
        h._robots_allowed('https://www.haegin.kr/')


def test_robots_server_error_still_keeps_the_site_closed():
    h = _http({'https://www.example.com/robots.txt': _Resp('', 503)})
    with pytest.raises(FetchError, match='robots_unavailable'):
        h._robots_allowed('https://www.example.com/jobs')


def test_jobkorea_company_page_card_title():
    import yaml, copy
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / 'config.yaml').read_text())
    configure_domains(cfg)
    s = copy.deepcopy(next(x for x in cfg['sources'] if x['id'] == 'jobkorea_companies'))
    html = ('<a href="/Recruit/GI_Read/50442776?Oem_Code=C1&sc=225" class="AgiLink"><dl class="booth">'
            '<dt class="tit"> [넥슨] 게임 개발 전 분야 모집 (게임기획/게임프로그래밍/게임아트) </dt>'
            '<dd class="trm"><span class="cell add">경력</span><span class="cell">경기</span></dd>'
            '<dd class="func clear"><span class="day tahoma">상시채용</span></dd>'
            '<dd class="sub tahoma"><span class="cell">웹기획,게임개발자</span></dd></dl></a>')
    leads = extract_list(html, s, 'https://www.jobkorea.co.kr/company/1882711/Recruit')
    assert [(l.url, l.title) for l in leads] == [('https://www.jobkorea.co.kr/Recruit/GI_Read/50442776',
                                                  '[넥슨] 게임 개발 전 분야 모집 (게임기획/게임프로그래밍/게임아트)')]


def test_company_page_sources_are_configured():
    import yaml
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / 'config.yaml').read_text())
    srcs = {s['id']: s for s in cfg['sources']}
    jk = [srcs['jobkorea_companies']['url']] + srcs['jobkorea_companies']['entry_points']
    assert 'https://www.jobkorea.co.kr/company/1882711/Recruit' in jk      # 넥슨코리아
    assert 'https://www.jobkorea.co.kr/company/1926620/Recruit' in jk      # 엔씨
    gj = [srcs['gamejob_companies']['url']] + srcs['gamejob_companies']['entry_points']
    assert any('M=32636212' in u for u in gj)                                  # 데브캣


def test_company_page_postings_count_as_game_companies():
    page = ('<html><head><title>(주)넥슨코리아 채용 - [기술본부] 클라우드 시스템 엔지니어 | 잡코리아</title></head><body><main>'
            '<h1>[기술본부] 클라우드 시스템 엔지니어</h1><p>경력<br>경력무관</p><p>근무지역<br>경기 > 성남시</p>'
            '<p>클라우드 인프라 설계와 운영 자동화, 서비스 안정성 개선 업무를 담당합니다.</p></main></body></html>')
    url = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50400001'
    plain = Lead('[기술본부] 클라우드 시스템 엔지니어', url, '회사 원문 확인', 'jobkorea_companies', {})
    assert analyze(plain, page, NOW.date())[1] == 'not_game_development'
    curated = Lead('[기술본부] 클라우드 시스템 엔지니어', url, '회사 원문 확인', 'jobkorea_companies', {'_game_company_source': True})
    job, reason = analyze(curated, page, NOW.date())
    assert reason == 'matched' and job['tier'] == 'secondary' and job['company'] == '(주)넥슨코리아'


def test_latin_and_hangul_company_names_merge():
    from src.monitor import merge_duplicates
    base = dict(status='open', first_seen='2026-12-01T00:00:00+09:00', deadline='2026-12-26', deadline_at=None,
                last_verified='2026-12-10T12:00:00+09:00', tier='review', revision=0, notice='', source='x')
    a = dict(base, url='https://job.incruit.com/jobdb_info/jobpost.asp?job=2610270004514', title='[리니지 클래식] 서버 프로그래머 모집', company='엔씨')
    b = dict(base, url='https://www.jobkorea.co.kr/Recruit/GI_Read/50262160', title='[NC][리니지 클래식] 서버 프로그래머 모집', company='NC')
    assert len(merge_duplicates([a, b], NOW)) == 1


@pytest.mark.parametrize('title,role', [
    ('[그라비티] 시스템 엔지니어 채용', 'adjacent'),
    ('[웹젠] 네트워크엔지니어(경력)', 'adjacent'),
    ('[AION2] 게임 시스템 프로그래머', 'core'),
    ('게임 클라이언트 프로그래머', 'core'),
])
def test_infrastructure_engineers_are_adjacent_roles(title, role):
    from src.classifier import role_class
    assert role_class(title) == role


def test_gamejob_company_page_row_is_not_taken_as_company():
    import yaml, copy
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / 'config.yaml').read_text())
    configure_domains(cfg)
    s = copy.deepcopy(next(x for x in cfg['sources'] if x['id'] == 'gamejob_companies'))
    html = ('<table><tr><td>DevOps 엔지니어 채용공고 스크랩 경력3년↑ 학력무관 경기 > 성남시 온라인PC게임, 모바일게임</td>'
            '<td><a href="/Recruit/GI_Read/View?GI_No=287058">DevOps 엔지니어</a></td></tr></table>')
    leads = extract_list(html, s, 'https://www.gamejob.co.kr/Company/Detail?tabcode=3&M=11525585')
    assert leads[0].company == '회사 원문 확인'


def test_host_is_skipped_after_three_network_failures():
    import requests
    from src.transport import PublicHTTP
    class Down:
        headers = {}
        calls = 0
        def get(self, url, **kw):
            Down.calls += 1
            raise requests.ConnectionError('timeout')
    h = PublicHTTP(delay=0, session=Down())
    h.robots['www.gamejob.co.kr'] = None
    for _ in range(3):
        with pytest.raises(FetchError, match='network_error'):
            h.get('https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=1')
    with pytest.raises(FetchError, match='host_blocked_this_run'):
        h.get('https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=2')
    assert Down.calls == 3


def test_posting_text_stored_as_company_is_replaced_from_the_page():
    page = ('<main><h1>DevOps 엔지니어</h1><p>경력<br>경력무관</p><p>근무지역<br>경기 > 성남시</p>'
            '<p>게임 서비스 인프라 자동화와 배포 파이프라인 운영 업무를 맡습니다.</p></main>'
            '<div>기업정보 기업정보 상세보기 ㈜위메이드 연봉정보 대표자명</div>')
    junk = 'DevOps 엔지니어 채용공고 스크랩 경력3년↑ 학력무관 경기 > 성남시 온라인PC게임, 모바일게임'
    job, reason = analyze(Lead('DevOps 엔지니어', 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=287058', junk,
                               'gamejob_companies', {'_game_company_source': True}), page, NOW.date())
    assert reason == 'matched' and job['company'] == '㈜위메이드'


def test_posting_that_drops_off_a_complete_list_is_rechecked_at_once():
    from datetime import timedelta
    url = 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=287038'
    other = 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=287999'
    job = dict(url=url, title='[메이플스타/MSW] 플랫폼 엔지니어', company='스타픽시스튜디오', source='gamejob', status='open',
               deadline='2026-12-18', first_seen='2026-11-20T00:00:00+09:00', last_verified=NOW.isoformat(),
               last_attempt=NOW.isoformat(), tier='primary', revision=0)
    src = {'id': 'gamejob', 'name': '게임잡', 'mode': 'html', 'kind': 'gamejob', 'url': 'https://www.gamejob.co.kr/Recruit/joblist?x=9',
           'domains': ['gamejob.co.kr'], 'source_class': 'job_board', 'lists_all_open': True}
    listing = ('<table><tr><td>테스트</td><td><a href="/Recruit/GI_Read/View?GI_No=287999">게임 서버 프로그래머</a></td></tr></table>')
    closed_page = ('<main><h1>[메이플스타/MSW] 플랫폼 엔지니어</h1><p>접수안내 남은기간 마감되었습니다. 시작일 2026-11-18(수) '
                   '마감일 2026-12-10(목)</p></main>')
    open_page = ('<main><h1>게임 서버 프로그래머</h1><p>경력<br>신입</p><p>근무지역<br>서울</p><p>마감일<br>2027-01-10</p>'
                 '<p>게임 개발</p></main>')
    class H:
        requests_made = 0
        calls = []
        def get(self, u):
            H.calls.append(u)
            return {src['url']: listing, url: closed_page, other: open_page}[u]
    later = NOW + timedelta(hours=1)          # inside the 6 h re-check window
    state, _ = scan({'sources': [src], 'max_details_per_scan': 5, 'recheck_after_hours': 6},
                    {'jobs': {url: job}, 'classifier_version': CLASSIFIER_VERSION, 'url_scheme': 3}, later, H(), env={})
    assert url in H.calls and state['jobs'][url]['status'] == 'closed'


def test_open_copy_is_rechecked_when_another_copy_was_closed_later():
    from datetime import timedelta
    from src.monitor import choose_queue
    gj = 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=287135'
    jk = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50393457'
    state = {'jobs': {
        gj: dict(url=gj, title='[메이플스타/MSW] 게임 플레이 프로그래머', company='스타픽시스튜디오', source='gamejob', status='closed',
                 closed_at=(NOW + timedelta(hours=1)).isoformat(), last_attempt=(NOW + timedelta(hours=1)).isoformat()),
        jk: dict(url=jk, title='[메이플스타/MSW] 게임 플레이 프로그래머', company='㈜스타픽시스튜디오', source='jobkorea', status='open',
                 first_seen=NOW.isoformat(), last_attempt=NOW.isoformat(), last_verified=NOW.isoformat(), tier='primary', revision=0)},
        'rejected': {}, 'classifier_version': CLASSIFIER_VERSION, 'url_scheme': 3}
    page = ('<html><head><title>㈜스타픽시스튜디오 채용 - [메이플스타/MSW] 게임 플레이 프로그래머 | 잡코리아</title></head><body><main>'
            '<h1>[메이플스타/MSW] 게임 플레이 프로그래머</h1><p>접수기간 · 방법 마감되었습니다. 시작일 2026.11.18(수) 마감일 2026.12.18(금)</p>'
            '</main></body></html>')
    src = {'id': 'jobkorea', 'name': '잡코리아', 'mode': 'html', 'kind': 'jobkorea', 'url': 'https://www.jobkorea.co.kr/Search/?x=1',
           'domains': ['jobkorea.co.kr'], 'source_class': 'job_board'}
    class H:
        requests_made = 0
        def get(self, u):
            return {src['url']: '<main></main>', jk: page}[u]
    out, _ = scan({'sources': [src], 'max_details_per_scan': 5, 'recheck_after_hours': 6}, state, NOW + timedelta(hours=2), H(), env={})
    assert out['jobs'][jk]['status'] == 'closed'


def test_jobkorea_closed_status_outside_the_main_section_is_seen():
    page = ('<html><head><title>㈜스타픽시스튜디오 채용 - [메이플스타/MSW] 게임 플레이 프로그래머 | 잡코리아</title></head><body>'
            '<main><h1>[메이플스타/MSW] 게임 플레이 프로그래머</h1><p>지원자격 경력 신입 학력 학력무관 게임 개발</p><p>근무지역<br>서울</p></main>'
            '<section>접수기간 · 방법 마감일은 기업의 사정으로 인해 조기 마감 또는 변경될 수 있습니다 마감되었습니다. '
            '시작일 2026.11.18(수) 마감일 2026.12.18(금)</section></body></html>')
    job, reason = analyze(Lead('[메이플스타/MSW] 게임 플레이 프로그래머', 'https://www.jobkorea.co.kr/Recruit/GI_Read/50393457',
                               '㈜스타픽시스튜디오', 'jobkorea'), page, NOW.date())
    assert job is None and reason == 'closed'
    open_page = page.replace('마감되었습니다. ', '남은기간 D-7 ')
    assert analyze(Lead('[메이플스타/MSW] 게임 플레이 프로그래머', 'https://www.jobkorea.co.kr/Recruit/GI_Read/50393457',
                        '㈜스타픽시스튜디오', 'jobkorea'), open_page, NOW.date())[1] == 'matched'


def test_browser_keeps_pages_for_rechecking_postings():
    import pytest
    from src.browser import PublicRenderer
    from src.transport import FetchError
    r = PublicRenderer(None, {'enabled': True, 'max_pages_per_run': 32, 'detail_reserve': 8})
    r.used = 24
    with pytest.raises(FetchError) as e:
        r.render('https://www.kog.co.kr/recruit/info', {'domains': ['kog.co.kr']}, '', 'list')
    assert e.value.code == 'browser_page_budget_reached'
    # A posting re-check may still use the reserved pages (this one stops at the
    # domain check, after the budget check passed).
    with pytest.raises(FetchError) as e:
        r.render('https://elsewhere.example/1', {'domains': ['kog.co.kr']}, '', 'detail')
    assert e.value.code == 'browser_domain_not_approved'
    r.used = 32
    with pytest.raises(FetchError) as e:
        r.render('https://www.kog.co.kr/recruit/notice/1', {'domains': ['kog.co.kr']}, '', 'detail')
    assert e.value.code == 'browser_page_budget_reached'
