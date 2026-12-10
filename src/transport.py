"""Bounded HTTPS transport. No login, proxy rotation, CAPTCHA or robots bypass."""
from __future__ import annotations

import ipaddress
import re
import time
from collections import Counter
from urllib.parse import urlparse, urljoin
import requests

UA = 'KoreanGameDevLiveCalendar/3.0 (personal vacancy metadata monitor)'
# No generic scraping of these providers, including URLs discovered by search APIs.
AUTH_ONLY = ('indeed.com', 'linkedin.com', 'saramin.co.kr')
# Public list pagination endpoints a site's own list page calls (read-only).
APPROVED_FORM_ENDPOINTS = frozenset({'https://www.gamejob.co.kr/Recruit/_GI_Job_List/'})


class Robots:
    """robots.txt evaluated as RFC 9309 specifies.

    Python's urllib.robotparser (3.12, which the scanner runs on) applies the
    first rule that matches, so "Disallow: /" followed by "Allow: /appsite/"
    blocked a whole site that only meant to keep crawlers out of everything
    except its job pages. RFC 9309: the group for this crawler's product token
    (else "*") applies, the longest matching path wins, and on a tie Allow
    wins. "*" matches any characters and "$" anchors the end."""

    def __init__(self, text: str, agent: str):
        token = agent.split('/')[0].strip().lower()
        groups, agents, rules, in_rules = [], [], [], False
        for raw in text.splitlines():
            line = raw.split('#', 1)[0].strip()
            if ':' not in line:
                continue
            key, value = (x.strip() for x in line.split(':', 1))
            key = key.lower()
            if key == 'user-agent':
                if in_rules:
                    groups.append((agents, rules)); agents, rules, in_rules = [], [], False
                agents.append(value.lower())
            elif key in ('allow', 'disallow'):
                in_rules = True
                if value:
                    rules.append((key == 'allow', value))
        if agents:
            groups.append((agents, rules))
        mine = [r for a, r in groups if any(x != '*' and x in token for x in a)]
        anyone = [r for a, r in groups if '*' in a]
        chosen = mine or anyone
        self.rules = [rule for group in chosen for rule in group]

    @staticmethod
    def _matches(pattern: str, path: str) -> bool:
        end = pattern.endswith('$')
        body = re.escape(pattern[:-1] if end else pattern).replace(r'\*', '.*')
        return re.match(body + ('$' if end else ''), path) is not None

    def can_fetch(self, url: str) -> bool:
        p = urlparse(url)
        path = (p.path or '/') + ('?' + p.query if p.query else '')
        best = None
        for allow, pattern in self.rules:
            if self._matches(pattern, path):
                length = len(pattern)
                if best is None or length > best[0] or (length == best[0] and allow):
                    best = (length, allow)
        return True if best is None else best[1]


class FetchError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)  # Never includes query strings or secret headers.


def public_https(url: str) -> str:
    p = urlparse(url)
    if p.scheme != 'https' or not p.hostname or p.username or p.password:
        raise FetchError('unsafe_url')
    if p.port not in (None, 443):
        raise FetchError('unsafe_port')
    host = p.hostname.lower()
    if host == 'localhost' or host.endswith(('.local', '.internal')):
        raise FetchError('private_host')
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise FetchError('private_ip')
    except ValueError:
        pass
    return host


def authorization_only(host: str) -> bool:
    return any(host == x or host.endswith('.' + x) for x in AUTH_ONLY)


class PublicHTTP:
    """Robots failures are fail-closed. API calls use an explicit endpoint allowlist."""
    def __init__(self, timeout=12, delay=1.0, max_requests=220, domain_limit=50, session=None, max_seconds=720):
        self.timeout = timeout
        self.started = time.monotonic()
        self.max_seconds = max_seconds
        self.delay = delay
        self.max_requests = max_requests
        self.domain_limit = domain_limit
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'ko-KR,ko;q=0.9,en;q=0.7'})
        self.requests_made = 0
        self.counts = Counter()
        self.last = {}
        self.robots = {}
        self.blocked = set()
        self.network_failures = Counter()
        self.final_urls = {}
        self.allowed_greenhouse_boards = set()
        self.approved_json_endpoints = set()
        self.allowed_lever_sites = set()

    def _one(self, url, params=None, headers=None, method='GET', json_body=None, robots_fetch=False, form_body=None):
        host = public_https(url)
        if time.monotonic() - self.started > self.max_seconds:
            raise FetchError('runtime_budget_reached')
        if host in self.blocked:
            raise FetchError('host_blocked_this_run')
        if self.requests_made >= self.max_requests or self.counts[host] >= self.domain_limit:
            raise FetchError('request_budget_reached')
        pause = self.delay - (time.monotonic() - self.last.get(host, 0))
        if pause > 0:
            time.sleep(pause)
        self.requests_made += 1
        self.counts[host] += 1
        self.last[host] = time.monotonic()
        try:
            if method == 'POST' and form_body is not None:
                r = self.session.post(url, params=params, headers=headers, data=form_body,
                                      timeout=self.timeout, allow_redirects=False, stream=True)
            elif method == 'POST':
                r = self.session.post(url, params=params, headers=headers, json=json_body,
                                      timeout=self.timeout, allow_redirects=False, stream=True)
            else:
                r = self.session.get(url, params=params, headers=headers,
                                     timeout=self.timeout, allow_redirects=False, stream=True)
            if robots_fetch and 400 <= r.status_code < 500 and r.status_code != 429:
                # RFC 9309: a 4xx robots.txt means "no rules"; it is not a block of the site.
                return r
            if r.status_code in (401, 403, 429):
                self.blocked.add(host)
                raise FetchError(f'http_{r.status_code}')
            data = bytearray()
            for block in r.iter_content(65536):
                data.extend(block)
                if len(data) > 4_000_000:
                    raise FetchError('page_too_large')
            r._content = bytes(data)
            self.network_failures[host] = 0
            return r
        except requests.RequestException:
            # After three failures in a row the host is left alone for the rest
            # of the run: waiting out a timeout per request would use up the
            # run's time budget and starve every other source.
            self.network_failures[host] += 1
            if self.network_failures[host] >= 3:
                self.blocked.add(host)
            raise FetchError('network_error') from None

    def _robots_allowed(self, url):
        host = public_https(url)
        if host not in self.robots:
            # RFC 9309: follow up to five HTTPS redirects (www -> bare domain, a
            # renamed company's new domain); a 4xx means no
            # rules; a 200 that is a web page rather than rules has no rule lines,
            # which also means no rules; only server errors keep the site closed.
            target = 'https://' + host + '/robots.txt'
            for _ in range(6):
                r = self._one(target, robots_fetch=True)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get('Location'):
                    target = urljoin(target, r.headers['Location'])
                    public_https(target)   # a non-HTTPS or private target is not followed
                    continue
                if 400 <= r.status_code < 500 and r.status_code != 429:
                    self.robots[host] = None
                elif r.status_code == 200:
                    text = r.text
                    self.robots[host] = None if text.lstrip().lower().startswith(('<!doctype', '<html')) else Robots(text, UA)
                else:
                    raise FetchError('robots_unavailable')
                break
            else:
                raise FetchError('robots_unavailable')
        rp = self.robots[host]
        if rp is not None and not rp.can_fetch(url):
            raise FetchError('robots_disallowed')

    def get(self, url: str, allowed_domains=None) -> str:
        original=url
        for _ in range(5):
            host = public_https(url)
            if authorization_only(host):
                raise FetchError('authorized_integration_required')
            if allowed_domains is not None and not any(host==d or host.endswith('.'+d) for d in allowed_domains):
                raise FetchError('redirect_domain_not_approved')
            self._robots_allowed(url)
            r = self._one(url)
            if r.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, r.headers.get('Location', ''))
                continue
            if r.status_code != 200:
                raise FetchError(f'http_{r.status_code}')
            ctype = r.headers.get('Content-Type', '').lower()
            if not any(x in ctype for x in ('html', 'text', 'json', 'xml', 'rss', 'javascript', 'css')):
                raise FetchError('unsupported_content_type')
            if r.encoding in (None, 'ISO-8859-1'):
                r.encoding = r.apparent_encoding or 'utf-8'
            text = r.text
            if any(s in text[:3000].lower() for s in ('verify you are human', 'cf-chl-', 'captcha challenge')):
                raise FetchError('access_challenge')
            self.final_urls[original]=url
            return text
        raise FetchError('too_many_redirects')

    def api_json(self, url, params=None, headers=None):
        # Documented APIs only: no undocumented private endpoints.
        if url not in ('https://openapi.naver.com/v1/search/webkr.json',
                       'https://oapi.saramin.co.kr/job-search'):
            raise FetchError('api_endpoint_not_approved')
        r = self._one(url, params=params, headers=headers)
        if r.status_code != 200:
            raise FetchError(f'api_http_{r.status_code}')
        try:
            return r.json()
        except ValueError:
            raise FetchError('invalid_api_json') from None

    def greenhouse_json(self, board_token, job_id=None):
        """Official documented, read-only public Job Board API; no application POST."""
        if board_token not in self.allowed_greenhouse_boards or not re.fullmatch(r'[A-Za-z0-9_-]+',board_token):
            raise FetchError('public_api_board_not_approved')
        if job_id is not None and not str(job_id).isdigit():
            raise FetchError('public_api_job_id_invalid')
        url='https://boards-api.greenhouse.io/v1/boards/'+board_token+'/jobs'
        if job_id is not None: url+='/'+str(job_id)
        r=self._one(url,params={'content':'true'} if job_id is None else None)
        if r.status_code!=200: raise FetchError('public_api_http_'+str(r.status_code))
        try: return r.json()
        except ValueError: raise FetchError('public_api_invalid_json') from None

    def public_json(self, url, method='GET', json_body=None, params=None):
        """Read-only JSON list behind an employer's own public careers page.

        Only operator-approved exact endpoints; robots.txt is honoured for the
        endpoint path; no cookies, tokens, logins or application submissions."""
        if url not in self.approved_json_endpoints:
            raise FetchError('public_json_endpoint_not_approved')
        if method not in ('GET', 'POST'):
            raise FetchError('public_json_method_not_allowed')
        self._robots_allowed(url)
        r = self._one(url, params=params, method=method, json_body=json_body,
                      headers={'Accept': 'application/json'})
        if r.status_code != 200:
            raise FetchError(f'public_json_http_{r.status_code}')
        try:
            return r.json()
        except ValueError:
            raise FetchError('public_json_invalid') from None

    def form_post(self, url, fields, referer=None):
        """Next pages of a public job list that the site itself loads with a form
        POST (GameJob shows 40 postings, then pages 2+ come from this request).

        Exact allowlisted endpoints only; robots.txt is honoured; never a login,
        application or any other write."""
        if url not in APPROVED_FORM_ENDPOINTS:
            raise FetchError('form_endpoint_not_approved')
        self._robots_allowed(url)
        headers = {'X-Requested-With': 'XMLHttpRequest',
                   'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'}
        if referer:
            headers['Referer'] = referer
        r = self._one(url, method='POST', form_body=list(fields), headers=headers)
        if r.status_code != 200:
            raise FetchError(f'http_{r.status_code}')
        if r.encoding in (None, 'ISO-8859-1'):
            r.encoding = r.apparent_encoding or 'utf-8'
        return r.text

    def lever_json(self, site):
        """Lever's documented public Postings API (read-only), for approved sites."""
        if site not in self.allowed_lever_sites or not re.fullmatch(r'[A-Za-z0-9_-]+', site):
            raise FetchError('public_api_site_not_approved')
        r = self._one('https://api.lever.co/v0/postings/' + site, params={'mode': 'json'})
        if r.status_code != 200:
            raise FetchError('public_api_http_' + str(r.status_code))
        try:
            return r.json()
        except ValueError:
            raise FetchError('public_api_invalid_json') from None
