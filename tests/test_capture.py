"""Owner capture route (2026-12-11): the "캘린더로 보내기" bookmarklet sends the job
cards of a careers page that opens only in a person's browser (Nexon, NC, Neople,
Gravity) as a GitHub issue; tools/capture_issues.py turns the owner's issues into
data/capture_leads.json and the scanner publishes the postings from the cards."""
import base64, html, importlib.util, json, re, urllib.parse, zlib
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from src.collector import Lead, capture_records, capture_url, crawl_lists
from src.classifier import analyze
from src.monitor import scan, published_jobs

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('capture_issues', ROOT / 'tools' / 'capture_issues.py')
ci = importlib.util.module_from_spec(spec); spec.loader.exec_module(ci)
spec2 = importlib.util.spec_from_file_location('build_capture_page', ROOT / 'tools' / 'build_capture_page.py')
bp = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(bp)
KST = ZoneInfo('Asia/Seoul')
NOW = datetime(2026, 12, 11, 15, 0, tzinfo=KST)
SRC = {'id': 'owner_captures', 'name': '직접 보낸 채용 페이지', 'mode': 'capture_relay', 'kind': 'capture_relay',
       'url': 'https://kany638.github.io/korean-gamedev-live/capture.html', 'domains': [], 'source_class': 'job_board'}

# Real cards from careers.ncsoft.com/apply/list (2026-12-11), as the bookmarklet read them.
NC_CARDS = [
    ['https://careers.ncsoft.com/apply/view/101410?companyId=NCH', '[리니지 클래식] 서버 프로그래머 모집', 'NC 경력 Development D-15 2026.10.27 ~ 2026.12.26'],
    ['https://careers.ncsoft.com/apply/view/101441?companyId=FSG', '[프로젝트 SC] Technical Artist 모집', '퍼스트스파크게임즈 경력 Development D-20 2026.11.11 ~ 2026.12.31'],
    ['https://careers.ncsoft.com/apply/view/101509?companyId=FSG', '[프로젝트 SC] VFX 아티스트 모집 (Unreal Engine 5)', '퍼스트스파크게임즈 경력 Development D-51 2026.11.20 ~ 2027.01.31'],
    ['https://careers.ncsoft.com/apply/view/101415?companyId=NCAI', '투자유치·IR 경력직 모집 (채용시 마감)', 'NC AI 경력 Management Supporting D-20 2026.10.29 ~ 2026.12.31'],
]


def issue_body(cards, at='2026-12-11T05:41:17.315Z', compress=True):
    data = json.dumps({'v': 1, 'page': 'https://careers.ncsoft.com/apply/list', 'site': 'NC Careers | 공고보기', 'at': at, 'p': cards},
                      ensure_ascii=False).encode()
    if compress:
        c = zlib.compressobj(9, zlib.DEFLATED, -15); data = c.compress(data) + c.flush(); kind = 'z'
    else:
        kind = 'b'
    blob = base64.urlsafe_b64encode(data).decode().rstrip('=')
    return f'calendar-capture v1 · careers.ncsoft.com · {len(cards)}개 공고\n\n{kind}:{blob}'


def issue(number, body, login='kany638', assoc='OWNER'):
    return {'number': number, 'state': 'open', 'body': body, 'user': {'login': login}, 'author_association': assoc,
            'created_at': '2026-12-11T05:42:00Z'}


def test_payload_round_trip_both_encodings():
    for compress in (True, False):
        rows = ci.rows_from_issue(issue(7, issue_body(NC_CARDS, compress=compress)), NOW)
        assert [r['url'] for r in rows] == [c[0] for c in NC_CARDS]
        assert rows[0]['title'] == '[리니지 클래식] 서버 프로그래머 모집' and rows[0]['issue'] == 7
        assert rows[0]['last_seen'].startswith('2026-12-11T14:41:17') and rows[0]['last_seen'].endswith('+09:00')


def test_only_the_owners_capture_issues_are_read():
    body = issue_body(NC_CARDS)
    picked = ci.owner_issues([issue(1, body), issue(2, body, login='someone', assoc='NONE'),
                              issue(3, body, login='kany638', assoc='CONTRIBUTOR'), issue(4, 'a normal issue'),
                              {**issue(5, body), 'pull_request': {}}], 'kany638')
    assert [i['number'] for i in picked] == [1]


def test_bad_payloads_are_ignored():
    assert ci.decode_payload('calendar-capture v1\n\nz:!!!!notbase64') is None
    assert ci.decode_payload('no marker z:' + 'A' * 40) is None
    bomb = zlib.compressobj(9, zlib.DEFLATED, -15); raw = bomb.compress(b'[' + b' ' * 5_000_000 + b']') + bomb.flush()
    assert ci.decode_payload('calendar-capture v1 z:' + base64.urlsafe_b64encode(raw).decode().rstrip('=')) is None
    odd = issue(9, issue_body([['javascript:alert(1)', 'x x x', ''], ['http://insecure.example/1', 'title', ''], ['https://ok.example/jobs/12345', 'ok title', 1]]))
    assert ci.rows_from_issue(odd, NOW) == []


def test_capture_url_keeps_only_posting_ids():
    assert capture_url('https://careers.nexon.com/recruit/12345?utm_source=x&session=abc#top') == 'https://careers.nexon.com/recruit/12345'
    assert capture_url('https://careers.ncsoft.com/apply/view/101410?companyId=NCH&token=secret') == 'https://careers.ncsoft.com/apply/view/101410?companyId=NCH'
    assert capture_url('http://careers.nexon.com/recruit/1') == '' and capture_url('https://user:pw@x.example/1') == ''


def test_merge_keeps_newest_and_drops_after_30_days():
    old = {'url': 'https://a.example/jobs/1', 'title': 'a', 'last_seen': (NOW - timedelta(days=31)).isoformat()}
    keep = {'url': 'https://a.example/jobs/2', 'title': 'b', 'last_seen': (NOW - timedelta(days=3)).isoformat(), 'first_seen': (NOW - timedelta(days=9)).isoformat()}
    newer = {'url': 'https://a.example/jobs/2', 'title': 'b2', 'last_seen': NOW.isoformat()}
    out = ci.merge([old, keep], [newer], NOW)
    assert [r['title'] for r in out] == ['b2'] and out[0]['first_seen'] == keep['first_seen']


def test_cards_become_leads_with_company_and_deadline():
    rows = [dict(url=u, title=t, text=x, site='NC Careers | 공고보기', last_seen=NOW.isoformat()) for u, t, x in NC_CARDS]
    rows.append(dict(url='https://careers.nexon.com/recruit/55501', title='[NEXON GAMES] 클라이언트 프로그래머 (신입)',
                     text='넥슨게임즈 신입 정규직 ~2026.12.31', last_seen=NOW.isoformat()))
    rows.append(dict(url='https://www.jobkorea.co.kr/Recruit/GI_Read/50465798', title='[던파] 서버 프로그래머', text='', last_seen=NOW.isoformat()))
    leads = {l.url: l for l in capture_records(rows, SRC)}
    nc = leads[NC_CARDS[0][0]]
    assert nc.company == 'NC' and nc.metadata['capture_deadline'] == '2026-12-26' and nc.metadata['_game_company_source']
    assert leads[NC_CARDS[3][0]].company == 'NC AI' and not leads[NC_CARDS[3][0]].metadata['_game_company_source']
    assert leads['https://careers.nexon.com/recruit/55501'].company == '넥슨게임즈'
    # A board the scanner can open keeps the normal detail check.
    assert leads['https://www.jobkorea.co.kr/Recruit/GI_Read/50465798'].metadata == {}


def test_cards_are_classified_by_the_usual_rules():
    rows = [dict(url=u, title=t, text=x, last_seen=NOW.isoformat()) for u, t, x in NC_CARDS]
    rows.append(dict(url='https://careers.ncsoft.com/apply/view/101600?companyId=NCAI', title='[NC AI] AI 엔지니어 모집',
                     text='NC AI 경력 Development D-20 2026.12.03 ~ 2026.12.31', last_seen=NOW.isoformat()))
    rows.append(dict(url='https://careers.nexon.com/recruit/55501', title='[NEXON GAMES] 클라이언트 프로그래머 (신입)',
                     text='넥슨게임즈 신입 정규직 ~2026.12.31', last_seen=NOW.isoformat()))
    got = {l.title: analyze(l, None, NOW.date()) for l in capture_records(rows, SRC)}
    job, reason = got['[리니지 클래식] 서버 프로그래머 모집']
    assert reason == 'matched' and job['deadline'] == '2026-12-26' and job['verification'] == 'owner_capture_metadata'
    assert got['[프로젝트 SC] VFX 아티스트 모집 (Unreal Engine 5)'][1] == 'non_programming_role'
    assert got['투자유치·IR 경력직 모집 (채용시 마감)'][1] != 'matched'
    assert got['[NC AI] AI 엔지니어 모집'][1] == 'not_game_development'
    job, reason = got['[NEXON GAMES] 클라이언트 프로그래머 (신입)']
    assert reason == 'matched' and job['tier'] == 'primary' and job['deadline'] == '2026-12-31'


def test_scan_publishes_captures_without_opening_the_pages(tmp_path):
    path = tmp_path / 'capture_leads.json'
    seen = (NOW - timedelta(days=2)).isoformat()
    path.write_text(json.dumps([dict(url=u, title=t, text=x, last_seen=seen) for u, t, x in NC_CARDS[:2]], ensure_ascii=False))

    class H:
        requests_made = 0
        def get(self, u):
            raise AssertionError('a captured careers page must not be fetched: ' + u)
    out, health = scan({'sources': [{**SRC, 'path': str(path)}], 'max_details_per_scan': 10}, {'jobs': {}, 'rejected': {}},
                       NOW, H(), env={})
    job = out['jobs'][NC_CARDS[0][0]]
    assert job['status'] == 'open' and job['last_verified'] == seen and job['source_class'] == 'official_careers'
    assert next(h for h in health['sources'] if h['id'] == 'owner_captures')['status'] == 'candidates_found'
    # Current for ten days after the capture, then marked for re-checking; gone after 30.
    assert not next(j for j in published_jobs(out, NOW, {}) if j['url'] == NC_CARDS[0][0])['stale']
    later = NOW + timedelta(days=9)
    stale = [j for j in published_jobs(out, later, {}) if j['url'] == NC_CARDS[0][0]]
    assert stale and stale[0]['stale']


def test_report_lists_each_posting_and_its_result():
    state = {'jobs': {NC_CARDS[0][0]: {'status': 'open', 'tier': 'review', 'deadline': '2026-12-26'}},
             'rejected': {NC_CARDS[2][0]: {'reason': 'non_programming_role'}, NC_CARDS[3][0]: {'reason': 'title_non_programming_role'}}}
    rows = [dict(url=u, title=t) for u, t, _ in NC_CARDS]
    text = ci.report_text(rows, state)
    assert text.startswith('보낸 공고 4개 중 1개가 캘린더에 있습니다')
    assert '| [리니지 클래식] 서버 프로그래머 모집 | 캘린더에 추가 · 자격확인 · 마감 2026-12-26 |' in text
    assert '| [프로젝트 SC] VFX 아티스트 모집 (Unreal Engine 5) | 제외 · 개발 직군 아님 |' in text
    assert '| [프로젝트 SC] Technical Artist 모집 | 아직 확인 전 · 다음 수집에서 처리 |' in text


def test_install_page_matches_the_bookmarklet_source():
    assert (ROOT / 'site' / 'capture.html').read_text('utf-8') == bp.build()
    page = bp.build()
    href = html.unescape(re.search(r'id="bookmarklet" href="([^"]+)"', page).group(1))
    code = urllib.parse.unquote(href[len('javascript:'):])
    assert href.startswith('javascript:') and '#' not in href and '\n' not in code
    assert code.startswith('(async () => {') and code.endswith('})();')
    assert "REPO = 'kany638/korean-gamedev-live'" in code and 'calendar-capture v1' in code
    # Comments are stripped, statements are kept.
    assert '/*' not in code and '// NC Careers' not in code and 'applyDetailBtn' in code


def test_workflow_reads_capture_issues_only_from_the_owner():
    wf = (ROOT / '.github' / 'workflows' / 'update-live-calendar.yml').read_text('utf-8')
    assert 'issues:\n    types: [opened]' in wf and 'issues: write' in wf
    assert "github.event.issue.user.login == github.repository_owner && contains(github.event.issue.body, 'calendar-capture v1')" in wf
    assert 'python tools/capture_issues.py fetch' in wf and 'python tools/capture_issues.py report' in wf
    assert 'data/capture_leads.json' in wf
    # Issue text is never put into a shell command.
    assert '${{ github.event.issue.body' not in wf.replace("contains(github.event.issue.body", '')


def test_a_copy_the_scanner_rechecks_is_the_event_link():
    from src.monitor import merge_duplicates
    base = dict(title='[리니지 클래식] 서버 프로그래머 모집', status='open', deadline='2026-12-26', tier='review')
    cap = dict(base, url=NC_CARDS[0][0], company='NC', verification='owner_capture_metadata', last_verified=NOW.isoformat())
    jk = dict(base, url='https://www.jobkorea.co.kr/Recruit/GI_Read/50262160', company='(주)엔씨소프트', verification='direct_page_parsed',
              last_verified=(NOW - timedelta(hours=5)).isoformat())
    (event,) = merge_duplicates([cap, jk], NOW)
    assert event['url'] == jk['url'] and event['merged_urls'] == [cap['url']]


def test_install_page_click_shows_how_to_drag_instead_of_running():
    page = bp.build()
    assert '<p id="drag-hint" hidden>' in page and "e.preventDefault();" in page
    code = urllib.parse.unquote(html.unescape(re.search(r'id="bookmarklet" href="([^"]+)"', page).group(1))[len('javascript:'):])
    assert "location.hostname === 'kany638.github.io'" in code


# Real cards from the owner's first Nexon and Gravity captures (2026-12-11).
NEXON_BADGE_CARD = ['https://careers.nexon.com/recruit/10716', 'D-10',
                    '네오플2026.12.01 ~ 2026.12.21 [던전앤파이터] 서버 프로그래머 (근무지: 제주본사) 관심 공고']
GRAVITY_CARD = ['https://www.gravity.co.kr/ko/recruit/jobopening/view/834b0398-a75d-4a0a-8fcb-de8637e102ae',
                '[그라비티/본사] 플랫폼 서비스 클라이언트 개발자 채용', '시스템 경력 정규 서울근무 2027.01.08 마감']


def test_a_badge_taken_for_the_title_is_replaced_by_the_cards_title():
    (lead,) = capture_records([dict(url=NEXON_BADGE_CARD[0], title=NEXON_BADGE_CARD[1], text=NEXON_BADGE_CARD[2],
                                    last_seen=NOW.isoformat())], SRC)
    assert lead.title == '[던전앤파이터] 서버 프로그래머 (근무지: 제주본사)' and lead.company == '네오플'
    job, reason = analyze(lead, None, NOW.date())
    assert reason == 'matched' and job['deadline'] == '2026-12-21'
    from src.collector import card_title
    assert card_title('D-3 [넥슨] 클라이언트 프로그래머', '', '넥슨') == '[넥슨] 클라이언트 프로그래머'
    assert card_title('[넥슨] 서버 프로그래머', 'anything', '넥슨') == '[넥슨] 서버 프로그래머'


def test_a_single_date_followed_by_magam_is_the_deadline():
    (lead,) = capture_records([dict(url=GRAVITY_CARD[0], title=GRAVITY_CARD[1], text=GRAVITY_CARD[2], last_seen=NOW.isoformat())], SRC)
    assert lead.company == '그라비티' and lead.metadata['capture_deadline'] == '2027-01-08'
    job, reason = analyze(lead, None, NOW.date())
    assert reason == 'matched' and job['deadline'] == '2027-01-08'


def test_a_new_capture_re_evaluates_a_posting_rejected_earlier(tmp_path):
    path = tmp_path / 'capture_leads.json'
    path.write_text(json.dumps([dict(url=NEXON_BADGE_CARD[0], title=NEXON_BADGE_CARD[1], text=NEXON_BADGE_CARD[2],
                                     last_seen=NOW.isoformat())], ensure_ascii=False))
    state = {'jobs': {}, 'rejected': {NEXON_BADGE_CARD[0]: {'last_attempt': (NOW - timedelta(hours=2)).isoformat(),
                                                           'reason': 'role_unclear_or_not_programming'}}}
    class H:
        requests_made = 0
        def get(self, u): raise AssertionError(u)
    out, _ = scan({'sources': [{**SRC, 'path': str(path)}], 'max_details_per_scan': 10}, state, NOW, H(), env={})
    assert out['jobs'][NEXON_BADGE_CARD[0]]['status'] == 'open'


def test_bookmarklet_skips_badges_when_picking_a_title():
    code = (ROOT / 'tools' / 'capture_bookmarklet.js').read_text('utf-8')
    assert 'const BADGE = ' in code and "titleOf(a, ['[class*=tit],[class*=subject]'" in code


def test_bookmarklet_scrolls_gradually_and_bounces_at_the_end():
    # Nexon loads 15 cards at a time and stalled at 90 of 120 when the button only
    # jumped to the bottom; scrolling down in steps and stepping back up three
    # screens at the end loaded all 120 (tested on careers.nexon.com, 2026-12-14).
    code = bp.bookmarklet_code((ROOT / 'tools' / 'capture_bookmarklet.js').read_text('utf-8'))
    assert 'atEnd ? -3 * window.innerHeight : Math.round(window.innerHeight * 0.6)' in code
    assert 'still < 3' in code and 'window.scrollTo(0, document.body.scrollHeight)' not in code


def test_panel_shows_the_bookmark_version_and_how_many_jobs_it_read():
    # An old copy of the bookmark kept in a browser looks the same; the version
    # and the number of jobs read (Nexon shows 120) make it easy to spot.
    code = bp.bookmarklet_code((ROOT / 'tools' / 'capture_bookmarklet.js').read_text('utf-8'))
    assert 'VERSION = 3' in code and "<small>v' + VERSION" in code and "'개를 읽었고, 그중 개발 직군 '" in code


def test_a_new_capture_refreshes_a_posting_already_on_the_calendar(tmp_path):
    # Re-sending a list restarts the ten-day clock of the postings in it in the
    # very next scan, not at their next scheduled re-check.
    path = tmp_path / 'capture_leads.json'
    first = (NOW - timedelta(days=3)).isoformat()
    path.write_text(json.dumps([dict(url=u, title=t, text=x, last_seen=first) for u, t, x in NC_CARDS[:1]], ensure_ascii=False))
    class H:
        requests_made = 0
        def get(self, u): raise AssertionError(u)
    cfg = {'sources': [{**SRC, 'path': str(path)}], 'max_details_per_scan': 10, 'recheck_after_hours': 6}
    state, _ = scan(cfg, {'jobs': {}, 'rejected': {}}, NOW - timedelta(hours=1), H(), env={})
    assert state['jobs'][NC_CARDS[0][0]]['last_verified'] == first
    path.write_text(json.dumps([dict(url=u, title=t, text=x, last_seen=NOW.isoformat()) for u, t, x in NC_CARDS[:1]], ensure_ascii=False))
    state, _ = scan(cfg, state, NOW, H(), env={})
    assert state['jobs'][NC_CARDS[0][0]]['last_verified'] == NOW.isoformat()
