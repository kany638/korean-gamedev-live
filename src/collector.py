"""Public HTML discovery plus optional documented Saramin/Naver adapters.

A configured source is not a successfully monitored source. Every run reports
fetch/parse/detail status separately. Search snippets never become deadlines.
"""
from __future__ import annotations

import os
import json
import time
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse, urlunparse, urljoin, parse_qsl, urlencode
from bs4 import BeautifulSoup
from .transport import PublicHTTP, FetchError, authorization_only

KNOWN_DOMAINS = {
    'gamejob.co.kr', 'jobkorea.co.kr', 'saramin.co.kr', 'indeed.com',
    'wanted.co.kr', 'incruit.com', 'jumpit.saramin.co.kr', 'linkedin.com',
    'rocketpunch.com', 'pearlabyss.com', 'careers.nexon.com',
    'rct.smilegate.com', 'neowiz.com', 'recruit.krafton.com', 'career.netmarble.com',
    'career.lionheart.co.kr', 'recruit.kakaogames.com', 'welcom2us.com',
    'recruit.webzen.co.kr', 'shiftup.co.kr', 'careers.ncsoft.com',
    'jobs.lever.co', 'career.greetinghr.com', 'job-boards.greenhouse.io',
    'recruit.wemade.com', 'devsisters.com', 'careers.devsisters.com',
    'recruit.com2us.com', 'recruit.kog.co.kr', 'kog.co.kr', 'nexon-tutorial.com',
}
TITLE_HINT = re.compile(
    r'프로그래머|프로그래밍|개발자|개발직|엔지니어|클라이언트|언리얼|Unreal|UE[45]|C\+\+|'
    r'게임플레이|Gameplay|engineer|programmer|developer|채용연계|인턴|intern|'
    r'공채|넥토리얼|NexTorial|GENIUS|'
    # V5.2: titles of target roles the list filter used to drop before any check
    # (TA, server/Unity/full-stack/AI development, "게임 개발 … 채용").
    r'테크니컬|(?<![A-Za-z])TA(?![A-Za-z])|서버|server|유니티|Unity|게임\s*개발|AI\s*(?:응용\s*)?개발|'
    r'풀스택|full[- ]?stack|백엔드|backend|DevOps', re.I)
# GameJob list pages show 40 postings; the rest come from this form endpoint
# (robots.txt allows /Recruit/). Page 1's search form carries the same filter.
GAMEJOB_LIST_ENDPOINT = 'https://www.gamejob.co.kr/Recruit/_GI_Job_List/'
GAMEJOB_PAGE_SIZE = 40
BAD_NAV = re.compile(r'개인정보|채용문의|회사소개|지원현황|로그인|지원서 작성|인재풀 등록')
ID_PARAMS = {'gi_no','_jobopeningno','rec_idx','id','jobid','job_id','announcementid',
             'seq','companyid','jopenid','no','idx','recruitno','jobno','jk','jobpostingid',
             'postingid','announcement_no','anno_id','annoId','recruit_idx','page','sitecode'}


@dataclass(frozen=True)
class Lead:
    title: str
    url: str
    company: str
    source: str
    metadata: dict = field(default_factory=dict, compare=False)
    # Trusted adapter metadata only; search snippets never certify a posting.


def configure_domains(config: dict) -> None:
    """Only operator-configured public careers/ATS domains enter the discovery allowlist."""
    for source in config.get('sources', []):
        for domain in source.get('domains', []):
            domain = domain.lower().strip('.')
            if re.fullmatch(r'[a-z0-9.-]+', domain) and '.' in domain:
                KNOWN_DOMAINS.add(domain)


def host_allowed(host: str) -> bool:
    return any(host == d or host.endswith('.' + d) for d in KNOWN_DOMAINS) or host.endswith('.recruiter.co.kr')


def normalized_url(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ('http', 'https') or p.username or p.password or p.port not in (None,80,443):
        return ''
    host = (p.hostname or '').lower()
    if not host_allowed(host):
        return ''
    if host in ('gamejob.co.kr','m.gamejob.co.kr'):
        host = 'www.gamejob.co.kr'
    if host == 'pearlabyss.com':
        host = 'www.pearlabyss.com'
    path = p.path.rstrip('/') or '/'
    pairs = parse_qsl(p.query)
    if 'gamejob.co.kr' in host:
        number = next((v for k,v in pairs if k.lower() == 'gi_no' and v.isdigit()), None)
        if number:
            return 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=' + number
    if host.endswith('saramin.co.kr'):
        number = next((v for k,v in pairs if k.lower() == 'rec_idx' and v.isdigit()), None)
        if number:
            return 'https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=' + number
    canonical = canonical_posting_url(url)
    if canonical:
        return canonical
    # Keep meaningful query identifiers/filters; stripping corpCodes or gh_jid can
    # silently switch employers or collapse different postings into one event.
    tracking = {'gclid','fbclid','msclkid','ref','referrer','source','tracking','utm_source'}
    secret = {'access-key','access_key','token','auth','password','key','signature'}
    if any(k.lower() in secret for k,v in pairs):
        return ''
    keep = [(k,v) for k,v in pairs if not k.lower().startswith('utm_') and k.lower() not in tracking]
    fragment = p.fragment if p.fragment.startswith(('/', '!/')) else ''
    return urlunparse(('https',host,path,'',urlencode(sorted(keep)),fragment))


def canonical_posting_url(url: str) -> str | None:
    """One URL per posting where a site links the same posting several ways."""
    return jobkorea_canonical(url) or kog_canonical(url)


def kog_canonical(url: str) -> str | None:
    """KOG links each opening both as its application form (/recruit/apply?uid=N)
    and as its posting (/recruit/notice/N); the posting page is the one kept."""
    p = urlparse(url)
    if (p.hostname or '').lower().endswith('kog.co.kr') and p.path.rstrip('/') == '/recruit/apply':
        uid = next((v for k, v in parse_qsl(p.query) if k.lower() == 'uid' and v.isdigit()), None)
        if uid:
            return 'https://www.kog.co.kr/recruit/notice/' + uid
    return None


def jobkorea_canonical(url: str) -> str | None:
    """One URL per JobKorea posting. Search results append per-search tracking
    (Oem_Code, listno, logpath, sc, stext, traceId), which made the same posting
    look new on every search page and filled the detail queue with copies."""
    p = urlparse(url)
    if (p.hostname or '').lower().endswith('jobkorea.co.kr'):
        m = re.match(r'/Recruit/GI_Read/(\d+)', p.path, re.I)
        if m:
            return 'https://www.jobkorea.co.kr/Recruit/GI_Read/' + m.group(1)
    return None


def gamejob_company(anchor) -> str | None:
    """Employer from the same GameJob click handler (its 5th argument)."""
    m = re.search(r"GA_Application_Prdt\(\s*'[^']*'\s*,\s*'[^']*'\s*,\s*'(?:[^'\\]|\\.)+'\s*,\s*'[^']*'\s*,\s*'((?:[^'\\]|\\.)+)'", anchor.get('onclick') or '')
    return clean_text(m.group(1)) if m else None


# List metadata some careers pages append to the title ("… 정규직(수습 3개월) |
# 신입 및 경력 | 상시채용중"); the posting's own page states these separately.
TITLE_TAIL = re.compile(r'\s*(?:정규직\s*\(수습\s*\d+\s*개월\)|정규직|인턴직|계약직)?\s*(?:\|\s*(?:신입\s*및\s*경력|신입|경력|상시채용중|접수중|채용시\s*마감)\s*)+$')


def gamejob_full_title(anchor) -> str | None:
    """GameJob cuts list titles at 35 bytes ("…"); the click handler carries the
    full title: GA_Application_Prdt('02_공고클릭', 'Y', '<title>', '<GI_No>', ...)."""
    m = re.search(r"GA_Application_Prdt\(\s*'[^']*'\s*,\s*'[^']*'\s*,\s*'((?:[^'\\]|\\.)+)'", anchor.get('onclick') or '')
    return clean_text(m.group(1).replace("\\'", "'")) if m else None


def gamejob_list_form(html: str):
    """(form fields for page N, total postings) from a GameJob list page, or None."""
    soup = BeautifulSoup(html, 'html.parser')
    form = soup.select_one('#devSearchForm[data-value-json]')
    if not form:
        return None
    try:
        cond = json.loads(form['data-value-json'])
    except (ValueError, TypeError):
        return None
    m = re.search(r'전체\s*\((\d+)\)', soup.get_text(' '))
    total = int(m.group(1)) if m else 0
    fields = []
    def flat(prefix, obj):
        if isinstance(obj, dict):
            for k, v in obj.items(): flat(f'{prefix}[{k}]', v)
        elif isinstance(obj, list):
            for v in obj: flat(f'{prefix}[]', v)
        else:
            fields.append((prefix, '' if obj is None else str(obj)))
    flat('condition', cond)
    fields += [('pagesize', str(GAMEJOB_PAGE_SIZE)), ('order', '1'), ('tabcode', '1'), ('direct', '0')]
    return fields, total


# Email-alert postings on these boards get the normal detail check; others
# (Saramin, Wanted, LinkedIn, Nexon, NC ...) cannot be opened and are
# published from the alert's title/company/link.
FETCHABLE_EMAIL_HOSTS = ('gamejob.co.kr', 'jobkorea.co.kr', 'job.incruit.com')
EMAIL_LEADS_PATH = Path(__file__).resolve().parent.parent / 'data' / 'email_leads.json'


CAPTURE_LEADS_PATH = Path(__file__).resolve().parent.parent / 'data' / 'capture_leads.json'
# Careers sites that open only in a person's browser (bot checks or script-only
# pages). The owner's "캘린더로 보내기" capture of the job cards is the record.
CAPTURE_SITES = {
    'careers.nexon.com': '넥슨', 'nexon.com': '넥슨', 'careers.ncsoft.com': 'NC',
    'neople.co.kr': '네오플', 'gravity.co.kr': '그라비티', 'devcat.com': '데브캣',
}
NEXON_GROUP = re.compile(r'넥슨게임즈|넥슨코리아|네오플|데브캣|니트로\s*스튜디오|엔엑스씨|넥슨네트웍스|넥슨스페이스|띵소프트|'
                         r'엠바크\s*스튜디오|민트로켓|넥슨유니버스|오렌지\s*스튜디오')
# NC cards start with the company: "NC 경력 …", "NC AI 단기 …", "퍼스트스파크게임즈 경력 …".
CARD_COMPANY = re.compile(r'^\s*(\S+(?:\s+AI)?)\s+(?:경력|신입|인턴|단기|계약|전환형|경력무관|무관)\b')
CAPTURE_QUERY_KEEP = re.compile(r'^(?:no|seq|idx|uid|id|jobid|job_id|recruitno|recruit_no|annoid|anno_id|noticeid|notice_id|rno|'
                                r'companyid|corpcode|gi_no|rec_idx)$', re.I)
CARD_RANGE_END = re.compile(r'~\s*(20\d\d)[./-]\s*(\d{1,2})[./-]\s*(\d{1,2})')
# Gravity: "… 2027.01.08 마감".
CARD_DATE_END = re.compile(r'(20\d\d)[./-]\s*(\d{1,2})[./-]\s*(\d{1,2})(?:\s*\([^)]*\))?\s*(?:까지|마감)')
# Badges a card shows next to its title. Early captures of Nexon's list took
# "D-10" as the title; the title is then recovered from the card text.
CARD_BADGE = re.compile(r'^(?:D\s*-\s*\d+|D-?day|오늘\s*마감|상시(?:채용)?|마감|채용\s*완료\s*시|NEW|HOT|관심\s*공고|'
                        r'20\d\d[./-]\s*\d{1,2}[./-]\s*\d{1,2}.*)$', re.I)
CARD_NOISE = re.compile(r'20\d\d[./-]\s*\d{1,2}[./-]\s*\d{1,2}(?:\s*\([^)]*\))?(?:\s*~\s*(?:20\d\d[./-]\s*\d{1,2}[./-]\s*\d{1,2}'
                        r'(?:\s*\([^)]*\))?)?)?|(?<![A-Za-z])D\s*-\s*\d+(?!\d)|관심\s*공고|채용\s*완료\s*시|상시\s*채용')


def card_title(title: str, text: str, company: str) -> str:
    """The posting title, recovered from the card text when a badge was taken for it."""
    title = re.sub(r'^(?:D\s*-\s*\d+|NEW|HOT)\s+(?=\S)', '', title, flags=re.I)
    if not CARD_BADGE.match(title):
        return title
    rest = clean_text(CARD_NOISE.sub(' ', text))
    if company and rest.startswith(company):
        rest = rest[len(company):].strip()
    return rest[:180] if len(rest) >= 4 else title


def capture_url(url: str) -> str:
    """The posting link as stored: https only, no fragment, only id-like query fields."""
    p = urlparse(str(url or '').strip())
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.port not in (None, 443):
        return ''
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if CAPTURE_QUERY_KEEP.match(k)])
    return urlunparse(('https', p.hostname.lower(), p.path or '/', '', query, ''))


def capture_site(host: str) -> str | None:
    return next((d for d in CAPTURE_SITES if host == d or host.endswith('.' + d)), None)


def capture_company(host: str, text: str, site_title: str = '') -> str:
    site = capture_site(host)
    if site in ('careers.nexon.com', 'nexon.com'):
        m = NEXON_GROUP.search(text)
        return m.group(0) if m else CAPTURE_SITES[site]
    m = CARD_COMPANY.match(text)
    if site == 'careers.ncsoft.com' and m:
        return m.group(1)
    if site:
        return CAPTURE_SITES[site]
    return clean_text(re.split(r'\s[|·\-–]\s', site_title or '')[0])[:60] or '회사 원문 확인'


def capture_records(rows, source) -> list[Lead]:
    """Leads from data/capture_leads.json (owner captures, written by tools/capture_issues.py)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        url = capture_url(r.get('url'))
        title = clean_text(str(r.get('title') or ''))[:180]
        text = clean_text(str(r.get('text') or ''))[:200]
        if not url or len(title) < 3:
            continue
        host = urlparse(url).hostname or ''
        company = capture_company(host, text, str(r.get('site') or ''))
        title = card_title(title, text, company)
        if host.endswith(FETCHABLE_EMAIL_HOSTS):
            # A board the scanner can open: the normal detail check decides.
            out.append(Lead(title, url, company, source['id']))
            continue
        end = CARD_RANGE_END.search(text) or CARD_DATE_END.search(text)
        studio = capture_site(host) is not None and not re.search(r'(?<![A-Za-z])AI$', company)
        out.append(Lead(title, url, company, source['id'], {
            '_trusted_adapter': 'owner_capture', 'capture_seen_at': r.get('last_seen'), 'capture_text': text,
            'capture_deadline': f'{end.group(1)}-{int(end.group(2)):02d}-{int(end.group(3)):02d}' if end else None,
            # A studio's own careers site lists that studio's jobs; any other page
            # (or NC AI, an AI company) needs game evidence like a job board.
            '_game_company_source': studio, '_source_class': 'official_careers' if studio else 'job_board'}))
    return out


def email_relay_records(rows, source) -> list[Lead]:
    """Leads from data/email_leads.json, written by tools/mac_email_relay.py."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        url = str(r.get('url') or '')
        title = clean_text(str(r.get('title') or ''))[:180]
        if not url.startswith('https://') or not title:
            continue
        host = (urlparse(url).hostname or '').lower()
        company = clean_text(str(r.get('company') or '')) or '회사 원문 확인'
        meta = {} if host.endswith(FETCHABLE_EMAIL_HOSTS) else {
            '_trusted_adapter': 'email_alert', 'email_seen_at': r.get('last_seen'), 'email_site': r.get('site')}
        out.append(Lead(title, url, company, source['id'], meta))
    return out


def candidate_title(title: str) -> bool:
    return 3 <= len(title) <= 230 and bool(TITLE_HINT.search(title)) and not BAD_NAV.search(title)


def clean_text(value: str) -> str:
    return BeautifulSoup(value or '', 'html.parser').get_text(' ', strip=True)


def job_link_count(html: str, source: dict, page_url=None) -> int:
    """All posting-shaped links on a page, before any role/title filter.

    Lets the health report tell "page had postings, none relevant" apart from
    "no posting links could be read at all" (a real coverage failure)."""
    origin = page_url or source['url']
    soup = BeautifulSoup(html, 'html.parser')
    kind = source.get('kind', 'html')
    patterns = [re.compile(x,re.I) for x in source.get('patterns', [])]
    seen = set()
    for a in soup.select('a[href]'):
        href = urljoin(origin, a['href'])
        if kind == 'gamejob': ok = re.search(r'/Recruit/GI_Read/View\?GI_No=\d+', href, re.I)
        elif kind == 'jobkorea': ok = re.search(r'/Recruit/GI_Read/\d+', href, re.I)
        elif kind == 'pearlabyss': ok = re.search(r'/Company/Careers/(detail|view)', href, re.I)
        elif kind == 'official': ok = official_detail_url(href, origin)
        else: ok = patterns and any(p.search(href) for p in patterns)
        if ok: seen.add(href.split('#')[0])
    for tpl in source.get('link_templates', []):
        seen.update(f'tpl:{i}' for i, _ in enumerate(soup.select(tpl.get('selector', 'a.__none__'))))
    seen.update(f'emb:{x.url}' for x in embedded_leads(soup, source, origin, require_title=False))
    return len(seen)


def template_leads(soup, source, origin):
    """Operator-declared selectors for sites whose job cards use data attributes
    instead of href links (e.g. <a href="javascript:void(0)" data-index="123">)."""
    found = {}
    for tpl in source.get('link_templates', []):
        for el in soup.select(tpl.get('selector', 'a.__none__'))[:300]:
            values = {k: (' '.join(v) if isinstance(v, list) else str(v)) for k, v in el.attrs.items()}
            try:
                rel = tpl['url'].format(**{k.replace('-', '_'): v for k, v in values.items()})
            except (KeyError, IndexError, ValueError):
                continue
            node = el.select_one(tpl['title_selector']) if tpl.get('title_selector') else el
            title = node.get_text(' ', strip=True) if node else ''
            url = normalized_url(urljoin(origin, rel))
            if not url or not candidate_title(title) or not source_host_allowed(url, source):
                continue
            hints = {}
            for key, sel in (tpl.get('hints') or {}).items():
                hn = el.select_one(sel)
                if hn:
                    text = hn.get_text(' ', strip=True)
                    # A card's "start ~ end" period: the end is the deadline.
                    if key == 'deadline' and '~' in text:
                        text = text.split('~')[-1].strip()
                    hints[key] = text[:80]
            found[url] = Lead(title[:180], url, source.get('company', '회사 원문 확인'), source['id'],
                              {'_list_hints': hints} if hints else {})
    return list(found.values())


def extract_list(html: str, source: dict, page_url=None) -> list[Lead]:
    origin = page_url or source['url']
    soup = BeautifulSoup(html, 'html.parser')
    found = {}
    # Job boards often repeat a posting URL on the company-name link.
    anchor_text = {}
    if source.get('source_class', 'job_board') == 'job_board':
        for a in soup.select('a[href]'):
            u = normalized_url(urljoin(origin, a['href']))
            t = a.get_text(' ', strip=True)
            if u and t:
                anchor_text.setdefault(u, []).append(t)
    kind = source.get('kind', 'html')
    patterns = [re.compile(x,re.I) for x in source.get('patterns', [])]
    for a in soup.select('a[href]'):
        href = urljoin(origin,a['href'])
        title = a.get_text(' ',strip=True)
        if kind == 'gamejob':
            title = gamejob_full_title(a) or title
        elif kind == 'jobkorea':
            # Company-page cards wrap title, experience, place and deadline in
            # one link; the title has its own element.
            tit = a.select_one('.tit')
            if tit:
                title = tit.get_text(' ', strip=True) or title
        title = TITLE_TAIL.sub('', title).strip()
        if kind == 'official' and not candidate_title(title):
            title = nearby_title(a) or title
        if not candidate_title(title):
            continue
        if kind == 'gamejob' and not re.search(r'/Recruit/GI_Read/View\?GI_No=\d+',href,re.I):
            continue
        if kind == 'jobkorea' and not re.search(r'/Recruit/GI_Read/\d+',href,re.I):
            continue
        if kind == 'pearlabyss':
            if not re.search(r'/Company/Careers/(detail|view)',href,re.I):
                continue
            p=urlparse(href)
            if p.path.lower().startswith('/company/careers/'):
                href=urlunparse(('https','www.pearlabyss.com','/ko-KR'+p.path,'',p.query,''))
            title=re.split(r'상시채용|20\d{2}[-./]\d{1,2}[-./]\d{1,2}',title,maxsplit=1)[0].strip()
        if kind == 'official':
            if not source_host_allowed(href,source) or not official_detail_url(href, origin):
                continue
        elif kind not in ('gamejob','jobkorea','pearlabyss'):
            if not patterns or not any(p.search(href) for p in patterns):
                continue
        url=normalized_url(href)
        if not url or url==normalized_url(origin):
            continue
        company=source.get('company') or '회사 원문 확인'
        if company=='회사 원문 확인' and kind=='gamejob':
            company=gamejob_company(a) or company
        if company=='회사 원문 확인':
            names=[t for t in anchor_text.get(url,[]) if t!=title and not candidate_title(t) and 2<=len(t)<=40]
            if names: company=names[0]
        row=a.find_parent('tr') if source.get('source_class','job_board')=='job_board' else None
        if row:
            cells=row.find_all('td',recursive=False)
            if cells:
                name=cells[0].get_text(' ',strip=True)
                # GameJob company pages put the posting itself in the first cell
                # ("DevOps 엔지니어 채용공고 스크랩 경력3년↑ …"): not a company name.
                if name and len(name)<=40 and name!=title and not re.search(r'채용공고|스크랩|학력무관|경력\s*\d',name):
                    company=name
        found[url]=Lead(title[:180],url,company,source['id'])
    if kind in ('official','pearlabyss'):
        for lead in embedded_leads(soup,source,origin):
            found.setdefault(lead.url,lead)
    for lead in template_leads(soup,source,origin):
        found.setdefault(lead.url,lead)
    if source.get('source_class')=='official_program':
        for heading in soup.find_all(['title','h1','h2']):
            title=heading.get_text(' ',strip=True)
            if re.search(r'20\d{2}',title) and re.search(r'인턴|공채|넥토리얼|GENIUS|NexTorial',title,re.I) and len(title)<180:
                url=normalized_url(origin)
                if url:
                    found[url]=Lead(title,url,source.get('company','회사 원문 확인'),source['id'],{'_discovery_kind':'dated_program_page'})
                break
    return list(found.values())


def next_pages(html, origin):
    soup=BeautifulSoup(html,'html.parser')
    urls=[]
    for a in soup.select('a[href]'):
        title=a.get_text(' ',strip=True)
        if not (title.isdigit() or title in ('다음','Next','next','>','›')):
            continue
        href=urljoin(origin,a['href'])
        p,q=urlparse(href),urlparse(origin)
        if p.scheme=='https' and p.netloc==q.netloc and p.path==q.path and href!=origin:
            urls.append(href)
    return list(dict.fromkeys(urls))


def source_status(source, status, found=0, **extra):
    return dict(id=source['id'],name=source['name'],url=source['url'],mode=source['mode'],
                source_class=source.get('source_class','job_board'), status=status,discovered=found,
                detail_attempts=0,detail_verified=0,matched=0,links_seen=0,pages=[],**extra)


def saramin_records(data) -> list[Lead]:
    """Only API-provided metadata; closure type controls whether a date is real."""
    if not isinstance(data,dict) or 'jobs' not in data:
        raise FetchError('api_error_or_schema_change')
    jobs=data['jobs'].get('job',[])
    if isinstance(jobs,dict):
        jobs=[jobs]
    found=[]
    for j in jobs:
        pos=j.get('position',{})
        title=clean_text(pos.get('title',''))
        url=normalized_url(j.get('url',''))
        if not title or not url:
            continue
        metadata=dict(j)
        metadata['_trusted_adapter']='saramin_api'
        company=j.get('company',{}).get('detail',{}).get('name','회사 원문 확인')
        found.append(Lead(title,url,company,'saramin',metadata))
    return found


def saramin_discovery(source,cfg,http,secret):
    leads=[]
    returned=0
    # Conservative default: at most 120 records/run -> 360 records/3 scheduled runs.
    # Provider's actual granted quota/terms take precedence. Manual reruns also count.
    cap=min(120,int(cfg.get('max_records_per_run',120)))
    for keyword in cfg.get('keywords',['언리얼','게임개발','게임프로그래머','클라이언트']):
        if returned>=cap:
            break
        data=http.api_json('https://oapi.saramin.co.kr/job-search',params={
            'access-key':secret,'keywords':keyword,'count':min(30,cap-returned),
            'start':0,'sort':'ud','fields':'posting-date,expiration-date'},
            headers={'Accept':'application/json'})
        rows=saramin_records(data)
        returned+=len(data.get('jobs',{}).get('job',[]))
        leads.extend(rows)
    return leads,returned


def naver_records(data,sources):
    found=[]
    for item in data.get('items',[]):
        title=clean_text(item.get('title',''))
        url=normalized_url(item.get('link',''))
        if not url or not candidate_title(title):
            continue
        host=urlparse(url).hostname or ''
        source=next((s for s in sources if any(host==d or host.endswith('.'+d) for d in s.get('domains',[]))),None)
        # Search discovery is not enough to claim a role/deadline verified.
        if source:
            found.append(Lead(title[:180],url,source.get('company') or '회사 원문 확인',source['id']))
    return found



# Employer navigation and embedded data are discovery only. Each candidate still
# needs a detail request or a documented official API response before publication.
CAREERS_NAV = re.compile(r'\bapply\b|채용\s*공고|진행\s*중.*채용|채용\s*중|모집\s*공고|입사\s*지원|채용정보|채용안내|인재채용|전체\s*공고|채용사이트|채용페이지|recruit|careers?|job\s*openings?|open\s*positions?|join\s*us|vacanc|지원하기|공고\s*확인하기',re.I)


TRUSTED_PUBLIC_JOB_LINK_HOSTS = ('job-boards.greenhouse.io', 'boards.greenhouse.io',
                                 'jobs.lever.co', 'career.greetinghr.com',
                                 'gamejob.co.kr', 'recruiter.co.kr')


def source_host_allowed(url, source):
    host = (urlparse(url).hostname or '').lower()
    if any(host == d or host.endswith('.'+d) for d in source.get('domains',[(urlparse(source['url']).hostname or '')])):
        return True
    # A genuine employer careers/homepage may link to a separately hosted ATS.
    # Do not follow arbitrary cross-domain links; only known public job portals
    # actually linked by the employer and still subject to transport/robots.
    return source.get('source_class') in ('official_careers', 'corporate_discovery') and any(
        host == d or host.endswith('.'+d) for d in TRUSTED_PUBLIC_JOB_LINK_HOSTS)


def official_detail_url(url, origin=''):
    """Conservative posting identities, not generic corporate/recruitment roots."""
    if not normalized_url(url) or normalized_url(url)==normalized_url(origin): return False
    p=urlparse(url); path=p.path.lower(); query={k.lower():v for k,v in parse_qsl(p.query)}
    if any(query.get(k) for k in ('gi_no','_jobopeningno','rec_idx','gh_jid','postingid','jobpostingid','recruitno','jobno','jobid','job_id','anno_id','announcementid','seq','jopenid')):
        return True
    if query.get('id') and re.search(r'job|recruit|career|position|posting|announcement',path): return True
    if re.search(r'/(?:jobs?|position|positions|recruit|recruitment|posting|postings|o|gi_read)/[a-z0-9_-]{5,}(?:/|$)',path):
        last=path.rstrip('/').split('/')[-1]
        return last not in {'careers','career','recruit','recruitment','positions','opening','openings','jobopening','jobopenings','announce','index.html','index.php','list','home','info','search'}
    return bool(re.search(r'/(?:detail|view|detail-job)/[a-z0-9_-]{3,}(?:/|$)',path))


def nearby_title(anchor):
    """Some official sites label links APPLY and put the actual role beside them."""
    parent=anchor.parent
    for _ in range(3):
        if parent is None: break
        text=parent.get_text(' ',strip=True)
        headings=parent.find_all(['h1','h2','h3','h4','strong'],recursive=True)
        for h in headings:
            title=h.get_text(' ',strip=True)
            if candidate_title(title): return title
        if headings: return ''
        # Never copy an entire jobs page into a single invented role title.
        if len(text)<=200 and candidate_title(text): return text
        if len(text)>900: break
        parent=parent.parent
    return ''


def greetinghr_prefix(origin):
    m=re.match(r'^/(ko|en|ja)(?:/|$)',urlparse(origin).path or '')
    return '/'+m[1] if m else '/ko'


def embedded_leads(soup,source,origin,require_title=True):
    found={}; visited=0
    title_ok=candidate_title if require_title else (lambda t: 2<=len(t)<=230)
    def walk(obj,depth=0):
        nonlocal visited
        visited+=1
        if depth>16 or visited>12000: return
        if isinstance(obj,dict):
            title=next((obj[k] for k in ('title','jobTitle','positionTitle','recruitTitle','name') if isinstance(obj.get(k),str) and title_ok(obj[k])),None)
            rawurl=next((obj[k] for k in ('url','absolute_url','detailUrl','jobUrl','href','link') if isinstance(obj.get(k),str)),None)
            if rawurl is None and title and isinstance(obj.get('openingId'),(int,str)) and str(obj['openingId']).isdigit():
                # GreetingHR career sites (custom domains included): /ko/o/<openingId>
                rawurl=f"{greetinghr_prefix(origin)}/o/{obj['openingId']}"
            elif rawurl is None and title and source.get('embedded_url_template'):
                try: rawurl=source['embedded_url_template'].format(**{k:v for k,v in obj.items() if isinstance(v,(str,int))})
                except (KeyError,IndexError,ValueError): rawurl=None
            if title and rawurl:
                url=normalized_url(urljoin(origin,rawurl))
                if url and source_host_allowed(url,source) and official_detail_url(url,origin):
                    found[url]=Lead(clean_text(title)[:180],url,source.get('company','회사 원문 확인'),source['id'])
            for v in obj.values(): walk(v,depth+1)
        elif isinstance(obj,list):
            for v in obj[:3000]: walk(v,depth+1)
    for script in soup.find_all('script'):
        if script.get('type')=='application/ld+json' or script.get('id')=='__NEXT_DATA__':
            try: walk(json.loads(script.string or script.get_text()))
            except (ValueError,TypeError,RecursionError): pass
    return list(found.values())


def career_portals(html,origin,source):
    found=[]
    for a in BeautifulSoup(html,'html.parser').select('a[href]'):
        text=a.get_text(' ',strip=True) or a.get('aria-label','')
        raw=urljoin(origin,a['href'])
        if BAD_NAV.search(text) or not CAREERS_NAV.search(text): continue
        url=normalized_url(raw)
        if url and source_host_allowed(url,source) and url!=normalized_url(origin) and not official_detail_url(url,origin):
            found.append(url)
    return list(dict.fromkeys(found))


def _dig(obj, path):
    for key in [k for k in str(path or '').split('.') if k]:
        obj = obj.get(key) if isinstance(obj, dict) else None
    return obj


def json_list_records(data, source):
    """Employer list JSON -> leads. Title filter first; detail pages are still
    fetched and parsed before anything is published."""
    api = source['api']
    rows = _dig(data, api.get('list_key'))
    if not isinstance(rows, list):
        raise FetchError('public_json_schema_changed')
    fields = api.get('fields', {})
    found = []
    for row in rows[:1000]:
        if not isinstance(row, dict):
            continue
        title = clean_text(str(row.get(fields.get('title', 'title'), '')))
        if not candidate_title(title):
            continue
        try:
            url = normalized_url(api['url_template'].format(**{k: v for k, v in row.items() if isinstance(v, (str, int))}))
        except (KeyError, IndexError, ValueError):
            continue
        if not url or not source_host_allowed(url, source):
            continue
        hints = {}
        for key in ('career', 'category', 'employment', 'location'):
            if fields.get(key) and row.get(fields[key]):
                hints[key] = str(row[fields[key]])[:80]
        end = str(row.get(fields.get('deadline', ''), '') or '')
        unlimited = fields.get('unlimited') and str(row.get(fields['unlimited'], '')).lower() in ('true', 'y', '1')
        m = re.match(r'(20\d{2})-?(\d{2})-?(\d{2})', end)
        if m and not unlimited:
            hints['deadline'] = f'{m[1]}-{m[2]}-{m[3]}'
        company = str(row.get(fields.get('company', ''), '') or source.get('company', '회사 원문 확인'))
        meta = {'_list_hints': hints}
        if api.get('detail') == 'list_only':
            # Detail pages are script-only; the employer's own list is the record.
            meta['_trusted_adapter'] = 'official_list_api'
        found.append(Lead(title[:180], url, company[:90], source['id'], meta))
    return found


def lever_records(data, source):
    if not isinstance(data, list):
        raise FetchError('official_api_schema_changed')
    found = []
    for row in data[:1000]:
        if not isinstance(row, dict):
            continue
        title = clean_text(str(row.get('text', '')))
        url = normalized_url(str(row.get('hostedUrl', '')))
        if not url or not candidate_title(title) or not source_host_allowed(url, source):
            continue
        found.append(Lead(title[:180], url, source.get('company', '회사 원문 확인'), source['id'],
                          {'_trusted_adapter': 'lever_public_api', 'record': row, 'site': source['lever_site']}))
    return found


def greenhouse_records(data,source):
    if not isinstance(data,dict) or not isinstance(data.get('jobs'),list):
        raise FetchError('official_api_schema_changed')
    found=[]
    for row in data['jobs']:
        title=clean_text(row.get('title','')); url=normalized_url(row.get('absolute_url',''))
        if not url or not candidate_title(title): continue
        if not source_host_allowed(url,source): continue
        if not isinstance(row.get('content'),str): continue
        found.append(Lead(title[:180],url,source.get('company','회사 원문 확인'),source['id'],
            {'_trusted_adapter':'greenhouse_public_api','record':row,'board_token':source['board_token']}))
    return found


def crawl_lists(config: dict,http,env=None,renderer=None,run_index=0):
    """Phase 1 touches every configured root; phase 2 follows portals/pages/rendering.

    Budgets and access failures are explicit. No zero-link response certifies an
    empty job market or exhaustive company coverage.
    """
    configure_domains(config)
    env=os.environ if env is None else env
    leads={}; health=[]; extras=[]; sources=config['sources']; started=time.monotonic()
    def budget_ok(): return time.monotonic()-started < config.get('max_listing_runtime_seconds',720)
    # Official employers first, rotation prevents the same late source always
    # losing out when network or browser budgets are exhausted.
    ordered=[]
    for priority in sorted({s.get('priority',2) for s in sources}):
        group=[s for s in sources if s.get('priority',2)==priority]
        offset=run_index%len(group)
        ordered.extend(group[offset:]+group[:offset])
    def store(records,h):
        for lead in records: leads.setdefault(lead.url,lead)
        h['discovered']=len({x.url for x in leads.values() if x.source==h['id']})
    def gamejob_more_pages(s,h,html,final):
        """Read pages 2+ of a GameJob list (kept apart from h['pages'] so paging
        does not use up the source's entry-point budget)."""
        # The all-postings list (thousands, mostly non-programming) stays a
        # one-page safety net; the category lists are read to the end.
        if 'menucode=searchall' in final: return
        form=gamejob_list_form(html)
        if not form or not hasattr(http,'form_post'): return
        fields,total=form
        last=min(-(-total//GAMEJOB_PAGE_SIZE),int(s.get('max_list_pages',6)))
        for page in range(2,last+1):
            if not budget_ok(): break
            attempt={'url':final,'page':page,'status':'attempting'}
            h.setdefault('list_pages',[]).append(attempt)
            try:
                part=http.form_post(GAMEJOB_LIST_ENDPOINT,fields+[('page',str(page))],referer=final)
                attempt['status']='html_received'
                store(extract_list(part,s,GAMEJOB_LIST_ENDPOINT),h)
                h['links_seen']=h.get('links_seen',0)+job_link_count(part,s,GAMEJOB_LIST_ENDPOINT)
            except FetchError as e: attempt['status']=e.code; break
            except Exception: attempt['status']='parser_or_network_error'; break
    def fetch_page(s,h,url):
        attempt={'url':url,'status':'attempting','rendered':False}
        h['pages'].append(attempt)
        try:
            html=http.get(url,allowed_domains=s.get('domains')) if isinstance(http,PublicHTTP) else http.get(url)
            final=getattr(http,'final_urls',{}).get(url,url)
            attempt.update(status='html_received',final_url=final)
            store(extract_list(html,s,final),h)
            h['links_seen']=h.get('links_seen',0)+job_link_count(html,s,final)
            if s.get('kind')=='gamejob':
                gamejob_more_pages(s,h,html,final)
            return html,final
        except FetchError as e: attempt['status']=e.code; h['status']=e.code
        except Exception: attempt['status']='parser_or_network_error'; h['status']='parser_or_network_error'
        return None,url
    for s in ordered:
        h=source_status(s,'not_attempted'); health.append(h); mode=s['mode']
        if s.get('_rotating_roster') and not s.get('_active_this_run'):
            h['status']='scheduled_rotation_skip'
            h['note']='Listed for broad discovery; scheduled for another rotation. NOT checked on this run.'
            continue
        if mode in ('manual','authorized_only'):
            h['status']='manual_or_authorized_source_required'; continue
        if mode=='capture_relay':
            path=Path(s['path']) if s.get('path') else CAPTURE_LEADS_PATH
            try:
                rows=json.loads(path.read_text('utf-8')) if path.exists() else []
            except (OSError,ValueError):
                h['status']='captures_unreadable'; continue
            store(capture_records(rows,s),h)
            h.update(status='candidates_found' if h['discovered'] else 'no_captures',records_returned=len(rows),links_seen=len(rows))
            h['last_listing_ok']=True
            continue
        if mode=='email_relay':
            path=Path(s['path']) if s.get('path') else EMAIL_LEADS_PATH
            try:
                rows=json.loads(path.read_text('utf-8')) if path.exists() else []
            except (OSError,ValueError):
                h['status']='email_leads_unreadable'; continue
            store(email_relay_records(rows,s),h)
            h.update(status='candidates_found' if h['discovered'] else 'no_email_leads',records_returned=len(rows),links_seen=len(rows))
            h['last_listing_ok']=True
            continue
        if mode=='api':
            cfg=config.get('saramin',{})
            if not cfg.get('enabled',False) or not env.get('SARAMIN_ACCESS_KEY'):
                h['status']='not_configured_api_key_required'; continue
            if not budget_ok(): h['status']='listing_time_budget_reached'; continue
            try:
                records,returned=saramin_discovery(s,cfg,http,env['SARAMIN_ACCESS_KEY'])
                store(records,h); h.update(status='api_response_received',records_returned=returned)
            except FetchError as e: h['status']=e.code
            except Exception: h['status']='api_schema_error'
            continue
        if not budget_ok(): h['status']='listing_time_budget_reached'; continue
        if mode=='public_api' and s.get('kind')=='json_list':
            api=s.get('api',{})
            try:
                data=http.public_json(api['url'],method=api.get('method','GET'),json_body=api.get('json'),params=api.get('params'))
                rows=_dig(data,api.get('list_key'))
                h['links_seen']=len(rows) if isinstance(rows,list) else 0
                store(json_list_records(data,s),h)
                h.update(status='candidates_found' if h['discovered'] else 'no_relevant_openings' if h['links_seen'] else 'official_api_empty',
                         records_returned=h['links_seen'])
                h['last_listing_ok']=True
            except FetchError as e: h['status']=e.code
            except Exception: h['status']='official_api_schema_error'
            continue
        if mode=='public_api' and s.get('kind')=='lever':
            try:
                data=http.lever_json(s['lever_site'])
                h['links_seen']=len(data) if isinstance(data,list) else 0
                store(lever_records(data,s),h)
                h.update(status='candidates_found' if h['discovered'] else 'no_relevant_openings' if h['links_seen'] else 'official_api_empty',
                         records_returned=h['links_seen'])
                h['last_listing_ok']=True
            except FetchError as e: h['status']=e.code
            except Exception: h['status']='official_api_schema_error'
            continue
        if mode=='public_api' and s.get('kind')=='greenhouse':
            try:
                data=http.greenhouse_json(s['board_token'])
                store(greenhouse_records(data,s),h)
                h['links_seen']=len(data['jobs'])
                h.update(status='candidates_found' if h['discovered'] else 'no_relevant_openings' if data['jobs'] else 'official_api_empty',records_returned=len(data['jobs']))
                h['last_listing_ok']=True
            except FetchError as e: h['status']=e.code
            except Exception: h['status']='official_api_schema_error'
            continue
        html,origin=fetch_page(s,h,s['url'])
        if html is not None:
            h['status']='candidates_found' if h['discovered'] else 'no_extractable_links'
            extras.append((s,h,html,origin))
        # A configured alternate (for a renamed/redirected official portal) can be
        # checked even if one route fails; it is not a CAPTCHA/robots bypass.
        elif s.get('entry_points'):
            extras.append((s,h,None,origin))
    # Every root is attempted in company-first order. For *secondary* page
    # discovery, reserve scarce rendering capacity for important job boards,
    # official internship programmes and known employer career routes before
    # generic corporate homepages. Otherwise 30 JS-only company roots can use
    # all browser slots before GameJob/JobKorea is considered.
    board_first = {'gamejob': 0, 'jobkorea': 1, 'saramin': 2, 'wanted': 3, 'incruit': 4}
    extras.sort(key=lambda x: (
        0 if x[0]['id'] in board_first else
        1 if x[0].get('source_class') == 'official_program' else
        2 if x[0].get('source_class') == 'official_careers' else
        3 if x[0].get('source_class') == 'job_board' else 4,
        board_first.get(x[0]['id'], 100), x[0].get('priority', 2)
    ))
    for s,h,first_html,origin in extras:
        cap=int(s.get('max_pages',config.get('max_listing_pages_per_source',3)))
        remaining=max(0,cap-len(h['pages'])); seen={p['url'] for p in h['pages']}
        html_pages=[(first_html,origin)] if first_html is not None else []
        urls=list(s.get('entry_points',[]))
        portals=0
        if first_html is not None:
            linked=career_portals(first_html,origin,s)[:s.get('max_portals',2)]
            urls+=linked+next_pages(first_html,origin); portals+=len(linked)
        while urls and remaining and budget_ok():
            url=urls.pop(0)
            if url in seen or not source_host_allowed(url,s): continue
            seen.add(url); remaining-=1
            html,final=fetch_page(s,h,url)
            if html is not None:
                html_pages.append((html,final))
                linked=career_portals(html,final,s)[:max(0,s.get('max_portals',2)-portals)]
                urls+=linked+next_pages(html,final); portals+=len(linked)
        # Only public HTML received successfully is eligible for JS rendering.
        # Never retry a denied HTTP request using a browser to get around it.
        if not h['discovered'] and renderer and s.get('render_js') and budget_ok():
            for html,url in html_pages:
                try:
                    rendered=renderer.render(url,s,html)
                    h['pages'].append({'url':url,'status':'rendered_received','rendered':True})
                    store(extract_list(rendered,s,url),h)
                    h['links_seen']=h.get('links_seen',0)+job_link_count(rendered,s,url)
                    # Rendering may expose the official outbound ATS link.
                    if remaining:
                        for portal in career_portals(rendered,url,s)[:remaining]:
                            if portal in seen: continue
                            seen.add(portal); remaining-=1
                            ph,final=fetch_page(s,h,portal)
                            if ph is not None and not h['discovered']:
                                try:
                                    rendered2=renderer.render(final,s,ph)
                                    h['pages'].append({'url':final,'status':'rendered_received','rendered':True})
                                    store(extract_list(rendered2,s,final),h)
                                except FetchError as e: h['render_status']=e.code
                    if h['discovered']: break
                except FetchError as e: h['render_status']=e.code
                except Exception: h['render_status']='browser_error'
        h['status']='candidates_found' if h['discovered'] else h['status'] if h['status'] not in ('not_attempted','candidates_found') else 'no_extractable_links'
        if h['status']=='no_extractable_links' and h.get('links_seen'):
            # Posting links were read; none matched a programming role this run.
            h['status']='no_relevant_openings'
        h['note']='Bounded public-root/portal/detail discovery; not full-site coverage. Zero links does not establish zero vacancies.'
    ncfg=config.get('naver',{})
    nsrc={'id':'naver','name':'네이버 웹문서 API · 발견만','url':'https://developers.naver.com/docs/serviceapi/search/web/web.md','mode':'api','source_class':'search_discovery'}
    nh=source_status(nsrc,'not_configured_api_key_required');health.append(nh)
    if ncfg.get('enabled',False) and all(env.get(x) for x in ('NAVER_CLIENT_ID','NAVER_CLIENT_SECRET')):
        queries=ncfg.get('queries',[]); cap=int(ncfg.get('max_queries_per_run',24)); errors=0; num=0
        offset=(run_index*cap)%len(queries) if queries else 0
        rotated=(queries[offset:]+queries[:offset])[:cap]
        for query in rotated:
            if not budget_ok(): errors+=1; break
            try:
                data=http.api_json('https://openapi.naver.com/v1/search/webkr.json',
                    params={'query':query,'display':30,'start':1},
                    headers={'X-Naver-Client-Id':env['NAVER_CLIENT_ID'],'X-Naver-Client-Secret':env['NAVER_CLIENT_SECRET']})
                if 'items' not in data: raise FetchError('search_api_error')
                rows=naver_records(data,sources); num+=len(rows)
                for lead in rows: leads.setdefault(lead.url,lead)
            except Exception: errors+=1
        nh.update(status='discovery_only_partial' if errors else 'discovery_only',discovered=num,query_errors=errors)
    return list(leads.values()),health
