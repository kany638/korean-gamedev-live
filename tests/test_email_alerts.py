"""Email-alert route (2026-12-11): tools/mac_email_relay.py turns job-alert emails
in the owner's Mail into data/email_leads.json (posting links/titles/companies
only); the scanner publishes them."""
import importlib.util, json
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest
from src.collector import Lead, crawl_lists, email_relay_records
from src.classifier import analyze, register_game_companies
from src.monitor import scan, published_jobs

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('relay', ROOT / 'tools' / 'mac_email_relay.py')
relay = importlib.util.module_from_spec(spec); spec.loader.exec_module(relay)
KST = ZoneInfo('Asia/Seoul')
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=KST)


def alert_email(subject, body_html):
    m = EmailMessage(); m['Subject'] = subject; m['From'] = 'Saramin <noreply@saramin.co.kr>'; m['To'] = 'owner@example.com'
    m.set_content('text'); m.add_alternative(body_html, subtype='html')
    return m.as_string()


SARAMIN_ALERT = ('<html><body><p>홍길동님, 관심기업 새 공고</p>'
                 '<a href="http://crm3.saramin.co.kr/mcheck_utm.php?url=http%3A%2F%2Fwww.saramin.co.kr%2Fzf_user%2Fjobs%2Fview%3Frec_idx%3D53830243'
                 '%26utm_source%3Dregular_favor_company&mem_idx=998877&sign=abc">[넥슨] 게임 클라이언트 프로그래머 (신입)</a>'
                 '<a href="http://crm3.saramin.co.kr/mcheck_utm.php?url=http%3A%2F%2Fwww.saramin.co.kr%2Fzf_user%2Fjobs%2Fview%3Frec_idx%3D53830243">지원하기</a>'
                 '<a href="https://www.jobkorea.co.kr/Recruit/GI_Read/50465798?Oem_Code=C1&traceId=x">[PC 던전앤파이터] 프로그래밍/기획/AI엔지니어</a>'
                 '<a href="https://www.saramin.co.kr/zf_user/member/info">내 정보</a></body></html>')


def test_relay_keeps_only_clean_posting_links_titles_and_companies():
    raw = alert_email('홍길동님, (주)넥슨코리아에서 새로운 채용이 시작됐어요!', SARAMIN_ALERT)
    body = relay.html_part(raw)
    out = relay.extract_postings(body, 'saramin.co.kr', '홍길동님, (주)넥슨코리아에서 새로운 채용이 시작됐어요!')
    assert out == {
        'https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=53830243':
            {'site': 'saramin', 'title': '[넥슨] 게임 클라이언트 프로그래머 (신입)', 'company': '(주)넥슨코리아'},
        'https://www.jobkorea.co.kr/Recruit/GI_Read/50465798':
            {'site': 'jobkorea', 'title': '[PC 던전앤파이터] 프로그래밍/기획/AI엔지니어', 'company': '(주)넥슨코리아'}}


@pytest.mark.parametrize('subject,alert', [
    ('홍길동님, (주)엔스테이지에서 새로운 채용이 시작됐어요!', True),
    ('[사람인] 홍길동님을 위한 맞춤 채용정보', True),
    ('[사람인] 사이드코리아(주)에 입사지원이 성공적으로 완료되었습니다.', False),
    ('[사람인] 지원하신 사이드코리아(주)에서 홍길동님의 이력서를 열람하였습니다.', False),
    ('사람인 개인정보 이용내역 안내', False),
    ('[포지션제안]바른인사파트너스에서 포지션제안이 도착했습니다', False),
])
def test_relay_reads_alerts_and_never_personal_mail(subject, alert):
    import re
    is_alert = bool(re.search(relay.ALERT_SENDERS['saramin.co.kr'], subject)) and not relay.PERSONAL.search(subject)
    assert is_alert is alert


def test_relay_output_has_no_personal_data():
    rows = relay.merge([], {'https://www.wanted.co.kr/wd/250001': {'site': 'wanted', 'title': '게임 서버 개발자', 'company': '테스트게임즈',
                                                                   'last_seen': NOW.isoformat()}}, NOW)
    assert set(rows[0]) == {'url', 'site', 'title', 'company', 'first_seen', 'last_seen'}
    text = json.dumps(rows, ensure_ascii=False)
    assert '@' not in text and 'mem_idx' not in text


def test_relay_forgets_postings_not_mentioned_for_30_days():
    old = [{'url': 'https://www.wanted.co.kr/wd/1', 'site': 'wanted', 'title': 't', 'company': 'c',
            'first_seen': (NOW - timedelta(days=40)).isoformat(), 'last_seen': (NOW - timedelta(days=31)).isoformat()}]
    assert relay.merge(old, {}, NOW) == []


def test_unopenable_sites_use_the_alert_and_boards_get_a_normal_check():
    rows = [{'url': 'https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=1', 'site': 'saramin', 'title': '게임 서버 프로그래머',
             'company': '(주)넥슨코리아', 'last_seen': NOW.isoformat()},
            {'url': 'https://www.jobkorea.co.kr/Recruit/GI_Read/2', 'site': 'jobkorea', 'title': '게임 클라이언트 프로그래머',
             'company': '㈜네오플', 'last_seen': NOW.isoformat()}]
    leads = email_relay_records(rows, {'id': 'email_alerts'})
    assert leads[0].metadata['_trusted_adapter'] == 'email_alert' and leads[1].metadata == {}


def test_game_company_email_posting_is_published_and_others_are_not():
    register_game_companies(['넥슨코리아'])
    game = Lead('[메이플스토리] 게임 클라이언트 프로그래머 (신입)', 'https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=1',
                '(주)넥슨코리아', 'email_alerts', {'_trusted_adapter': 'email_alert', 'email_seen_at': NOW.isoformat()})
    job, reason = analyze(game, None, NOW.date())
    assert reason == 'matched' and job['verification'] == 'email_alert_metadata' and job['tier'] == 'primary'
    other = Lead('백엔드 개발자 채용 (경력)', 'https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=2',
                 '(주)엔스테이지', 'email_alerts', {'_trusted_adapter': 'email_alert', 'email_seen_at': NOW.isoformat()})
    assert analyze(other, None, NOW.date())[1] == 'not_game_development'


def test_scan_publishes_email_posting_without_fetching_it(tmp_path):
    path = tmp_path / 'email_leads.json'
    path.write_text(json.dumps([{'url': 'https://www.wanted.co.kr/wd/250001', 'site': 'wanted', 'title': '언리얼 게임 클라이언트 개발자 (신입)',
                                 'company': '테스트게임즈', 'first_seen': NOW.isoformat(), 'last_seen': (NOW - timedelta(days=2)).isoformat()}],
                               ensure_ascii=False))
    src = {'id': 'email_alerts', 'name': '채용 알림 메일', 'mode': 'email_relay', 'kind': 'email_relay', 'url': 'https://example.com/',
           'path': str(path), 'domains': [], 'source_class': 'job_board'}
    class NoNet:
        requests_made = 0
        def get(self, url): raise AssertionError('email postings must not be fetched: ' + url)
    state, health = scan({'sources': [src], 'max_details_per_scan': 5}, {'jobs': {}}, NOW, NoNet(), env={})
    job = state['jobs']['https://www.wanted.co.kr/wd/250001']
    assert job['verification'] == 'email_alert_metadata' and job['last_verified'].startswith((NOW - timedelta(days=2)).date().isoformat())
    pub = published_jobs(state, NOW + timedelta(days=10), {})
    assert pub[0]['stale'] is False            # current for three weeks after the alert
    pub = published_jobs(state, NOW + timedelta(days=22), {})
    assert pub[0]['stale'] is True
    assert published_jobs(state, NOW + timedelta(days=31), {}) == []
