"""V5 source adapters. Authored fixtures shaped like pages observed on 2026-12-09;
NOT live data. Live success is only proven by the scan's health report."""
import copy
from pathlib import Path
import pytest
import yaml
from src.collector import (extract_list, configure_domains, crawl_lists, json_list_records,
                           job_link_count, embedded_leads, template_leads)
from src.transport import PublicHTTP, FetchError
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / 'config.yaml').read_text())
configure_domains(CFG)


def src(id):
    return next(copy.deepcopy(s) for s in CFG['sources'] if s['id'] == id)


class HTTP:
    def __init__(self, pages=None, json=None):
        self.pages = pages or {}; self.json = json or {}; self.requests_made = 0; self.calls = []

    def get(self, url):
        self.requests_made += 1; self.calls.append(url)
        obj = self.pages.get(url, '<html></html>')
        if isinstance(obj, Exception): raise obj
        return obj

    def public_json(self, url, method='GET', json_body=None, params=None):
        self.requests_made += 1; self.calls.append((method, url, json_body))
        obj = self.json[url]
        if isinstance(obj, Exception): raise obj
        return obj


SMILEGATE_JSON = {'count': 3, 'announceCount': 3, 'announce': [
    {'announceSeq': 6302, 'title': '[샌드박스] Test Engineer 담당 (계약직)', 'companyNm': '스마일게이트',
     'careerTypeNm': '신입', 'jobDtlNm': 'QA', 'hireTypeNm': '계약직', 'endDate': '20261231'},
    {'announceSeq': 6400, 'title': '[LOST ARK] 클라이언트 프로그래머', 'companyNm': '스마일게이트 RPG',
     'careerTypeNm': '경력무관', 'jobDtlNm': '프로그래밍', 'hireTypeNm': '정규직', 'endDate': '20261231'},
    {'announceSeq': 6310, 'title': '[샌드박스] 레벨기획 담당', 'companyNm': '스마일게이트',
     'careerTypeNm': '경력', 'jobDtlNm': '게임기획', 'hireTypeNm': '정규직', 'endDate': '20261231'},
]}


def test_smilegate_public_list_json_becomes_leads_with_hints():
    s = src('smilegate')
    leads = json_list_records(SMILEGATE_JSON, s)
    urls = {l.url: l for l in leads}
    good = 'https://rct.smilegate.com/apply/announce/view?seq=6400'
    assert good in urls
    assert urls[good].metadata['_list_hints'] == {'career': '경력무관', 'category': '프로그래밍',
                                                  'employment': '정규직', 'deadline': '2026-12-31'}
    assert urls[good].company == '스마일게이트 RPG'
    # The level-design posting fails the title filter before any detail request.
    assert not any('6310' in u for u in urls)


def test_smilegate_crawl_reports_links_seen_and_status():
    s = src('smilegate')
    http = HTTP(json={s['api']['url']: SMILEGATE_JSON})
    leads, health = crawl_lists({'sources': [s]}, http, env={})
    h = health[0]
    assert h['status'] == 'candidates_found' and h['links_seen'] == 3
    assert http.calls[0] == ('POST', s['api']['url'], {'pageSize': 300, 'pageNo': 1})
    empty = {'announce': [SMILEGATE_JSON['announce'][2]]}
    _, health2 = crawl_lists({'sources': [s]}, HTTP(json={s['api']['url']: empty}), env={})
    assert health2[0]['status'] == 'no_relevant_openings'


def test_unapproved_json_endpoint_is_refused_by_real_transport():
    http = PublicHTTP()
    with pytest.raises(FetchError) as e:
        http.public_json('https://example.com/api/secret')
    assert e.value.code == 'public_json_endpoint_not_approved'


def test_greetinghr_next_data_openings_without_url_field():
    s = src('kakaogames')
    html = ('<html><script id="__NEXT_DATA__" type="application/json">'
            '{"props":{"pageProps":{"dehydratedState":{"queries":[{"state":{"data":['
            '{"openingId":245999,"title":"[신입] 게임 클라이언트 프로그래머","dueDate":"2026-12-31"},'
            '{"openingId":245275,"title":"[경력] 개인정보보호 담당자 영입"}]}}]}}}}</script></html>')
    origin = 'https://recruit.kakaogames.com/ko/joinjuskr'
    leads = extract_list(html, s, origin)
    assert [l.url for l in leads] == ['https://recruit.kakaogames.com/ko/o/245999']
    assert job_link_count(html, s, origin) == 2


def test_link_template_for_data_attribute_cards():
    s = src('nc')
    s['link_templates'] = [{'selector': 'a.applyDetailBtn', 'url': '/apply/view/{data_index}?companyId={data_regopid}',
                            'title_selector': '.subject', 'hints': {'career': '.career'}}]
    html = ('<ul class="applyListWrap"><li><a href="javascript:void(0)" class="applyDetailBtn" data-index="101600" '
            'data-regopid="NCH"><strong class="career">신입</strong><p class="subject">[AION2] 클라이언트 프로그래머</p></a></li>'
            '<li><a href="javascript:void(0)" class="applyDetailBtn" data-index="101533" data-regopid="NCH">'
            '<p class="subject">[단기계약직] HR담당자 모집</p></a></li></ul>')
    leads = template_leads(BeautifulSoup(html, 'html.parser'), s, s['url'])
    assert len(leads) == 1
    assert leads[0].url == 'https://careers.ncsoft.com/apply/view/101600?companyId=NCH'
    assert leads[0].metadata['_list_hints'] == {'career': '신입'}


def test_gamejob_filtered_entry_points_configured():
    s = src('gamejob')
    pts = [s['url']] + s['entry_points']
    # V5.2: every programming category (client, mobile, game AI, server, engine).
    assert any('duty=1,2,3,16,18&career_stat=0,2' in u for u in pts)
    assert any('duty=1,2,3,16,18&career=1_3' in u for u in pts)
    assert s['render_js'] is False


def test_board_company_name_taken_from_sibling_link():
    s = src('jobkorea')
    html = ('<div><a href="https://www.jobkorea.co.kr/Recruit/GI_Read/50465100?Oem_Code=C1">[신입] 게임 클라이언트 프로그래머</a>'
            '<a href="https://www.jobkorea.co.kr/Recruit/GI_Read/50465100?Oem_Code=C1">㈜테스트게임즈</a></div>')
    leads = extract_list(html, s, s['url'])
    assert len(leads) == 1 and leads[0].company == '㈜테스트게임즈'


def test_page_with_postings_but_no_programming_roles_is_reported_honestly():
    s = src('webzen')
    url = s['url']
    html = '<main><a href="https://webzen.recruiter.co.kr/career/jobs/129333">글로벌사업PM 모집</a></main>'
    _, health = crawl_lists({'sources': [s]}, HTTP(pages={url: html}), env={})
    assert health[0]['status'] == 'no_relevant_openings' and health[0]['links_seen'] == 1
    _, health2 = crawl_lists({'sources': [s]}, HTTP(pages={url: '<div id="root"></div>'}), env={})
    assert health2[0]['status'] == 'no_extractable_links'


# ---- Legal routes for sites that block or disallow automated reading ----
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from src.monitor import scan
from src.collector import lever_records

NOW = datetime(2026, 12, 9, 13, 0, tzinfo=ZoneInfo('Asia/Seoul'))
NETMARBLE_JSON = {'content': [
    {'carAnnoId': 1910, 'companyNm': '넷마블넥서스', 'annoSubject': '[세븐나이츠] 클라이언트 프로그래머', 'reqTypeNm': '신입',
     'carJobGroupNm': '게임프로그래밍', 'entTypeNm': '정규직', 'endDate': '2026-12-31 23:59:59', 'isUnlimitedEndDate': False},
    {'carAnnoId': 1911, 'companyNm': '넷마블', 'annoSubject': '레이븐Ⅱ 이펙트 담당', 'reqTypeNm': '경력',
     'carJobGroupNm': '아트', 'entTypeNm': '정규직', 'endDate': '', 'isUnlimitedEndDate': True},
], 'page': {}}


class FullHTTP(HTTP):
    def __init__(self, pages=None, json=None, lever=None):
        super().__init__(pages, json); self.lever = lever or {}
    def lever_json(self, site):
        self.requests_made += 1; return self.lever[site]
    def greenhouse_json(self, *a, **k): raise FetchError('network_error')


def test_netmarble_official_list_published_without_script_page_and_closed_when_removed():
    s = src('netmarble')
    cfg = {'sources': [s], 'max_details_per_scan': 10}
    http = FullHTTP(json={s['api']['url']: NETMARBLE_JSON})
    state, health = scan(cfg, {'jobs': {}}, NOW, http, env={})
    url = 'https://career.netmarble.com/announce/view?anno_id=1910'
    job = state['jobs'][url]
    assert job['tier'] == 'primary' and job['verification'] == 'official_list_metadata'
    assert job['deadline'] == '2026-12-31' and job['company'] == '넷마블넥서스'
    assert not any(isinstance(c, str) and 'announce/view' in c for c in http.calls)  # no script-only page fetched
    later = NOW + timedelta(hours=5)
    state2, _ = scan(cfg, state, later, FullHTTP(json={s['api']['url']: {'content': [NETMARBLE_JSON['content'][1]]}}), env={})
    state3, _ = scan(cfg, copy.deepcopy(state), later, FullHTTP(json={s['api']['url']: {'content': []}}), env={})
    assert state3['jobs'][url]['status'] == 'open'  # an empty list never closes postings
    assert state2['jobs'][url]['status'] == 'closed'
    assert state2['jobs'][url]['last_error'] == 'removed_from_official_list'


def test_neowiz_lever_public_postings_api():
    s = src('neowiz')
    rows = [{'id': 'abc', 'text': '[NOUGH Studio] P의 거짓 차기작 클라이언트 프로그래머 (신입)', 'hostedUrl': 'https://jobs.lever.co/neowiz/abc',
             'categories': {'location': 'NEOWIZ', 'commitment': '정규직', 'team': 'Game Programming'},
             'descriptionPlain': '언리얼 엔진 기반 게임 클라이언트 개발', 'lists': [{'text': '자격요건', 'content': '<li>C++</li>'}]},
            {'id': 'def', 'text': '[NOUGH Studio] P의 거짓 차기작 3D 애니메이터', 'hostedUrl': 'https://jobs.lever.co/neowiz/def',
             'categories': {}, 'descriptionPlain': ''}]
    assert [l.url for l in lever_records(rows, s)] == ['https://jobs.lever.co/neowiz/abc']
    state, health = scan({'sources': [s], 'max_details_per_scan': 5}, {'jobs': {}}, NOW, FullHTTP(lever={'neowiz': rows}), env={})
    job = state['jobs']['https://jobs.lever.co/neowiz/abc']
    assert job['tier'] == 'primary' and job['verification'] == 'official_public_api'
    assert health['sources'][0]['status'] == 'candidates_found' and health['sources'][0]['links_seen'] == 2


def test_krafton_group_boards_use_documented_greenhouse_api():
    tokens = {s['board_token'] for s in CFG['sources'] if s.get('kind') == 'greenhouse'}
    assert {'krafton', 'bluehole', 'pubgcorporation', 'loonshotgames', '5minlab'} <= tokens


def test_robots_4xx_means_no_rules_not_a_site_block():
    class Resp:
        def __init__(self, code, text=''): self.status_code = code; self.text = text; self.headers = {'Content-Type': 'text/html'}; self.encoding = 'utf-8'
        def iter_content(self, n): yield self.text.encode()
    class Session:
        headers = {}
        def get(self, url, **k):
            return Resp(401, '{"msg":"login"}') if url.endswith('/robots.txt') else Resp(200, '<html>ok</html>')
    http = PublicHTTP(session=Session(), delay=0)
    assert http.get('https://career.netmarble.com/announce') == '<html>ok</html>'
    assert 'career.netmarble.com' not in http.blocked
