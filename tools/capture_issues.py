"""Owner capture issues → data/capture_leads.json, and the results back on the issues.

The "캘린더로 보내기" bookmarklet (site/capture.html) opens a pre-filled GitHub
issue holding the job cards of a careers page the owner had open. In the scan
workflow:

  python tools/capture_issues.py fetch    before the scan
      Reads open issues that the repository owner opened with the capture
      marker, decodes their postings, and merges them into
      data/capture_leads.json (link, title, card text; kept 30 days).
  python tools/capture_issues.py report   after the scan is saved
      Comments on each of those issues what happened to every posting
      (on the calendar, or why not) and closes the issue.

Only the owner's issues are read: the repository is public, and anyone else's
issue is ignored. Nothing in an issue is ever run; the payload is decoded as data.
Uses GH_TOKEN / GITHUB_TOKEN and GITHUB_REPOSITORY; without a token it does nothing.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.collector import capture_url  # noqa: E402

LEADS = ROOT / 'data' / 'capture_leads.json'
STATE = ROOT / 'data' / 'state.json'
MARKER = 'calendar-capture v1'
KEEP_DAYS = 30
MAX_ROWS = 400
MAX_PAYLOAD = 1_000_000
API = 'https://api.github.com'

TIERS = {'primary': '신입/경력무관', 'stretch': '1~3년 도전', 'review': '자격확인', 'secondary': '관련 직무'}
REASONS = {
    'non_programming_role': '개발 직군 아님', 'role_unclear_or_not_programming': '개발 직군으로 확인되지 않음',
    'not_game_development': '게임 개발 아님', 'experience_over_3': '경력 4년 이상 요구', 'senior_title': '시니어·리드 직급',
    'training_not_job': '교육과정·운영직', 'students_only': '재학생 대상', 'expired': '접수기간 지남', 'closed': '마감',
    'outside_target_country': '국외 근무',
}


def runner_file() -> Path:
    return Path(os.environ.get('RUNNER_TEMP') or tempfile.gettempdir()) / 'calendar_capture_issues.json'


def decode_payload(body: str) -> dict | None:
    """The bookmarklet's payload: 'z:' + base64url(deflate-raw(JSON)) or 'b:' + base64url(JSON)."""
    if not isinstance(body, str) or MARKER not in body:
        return None
    m = re.search(r'(?<![A-Za-z0-9_-])([zb]):([A-Za-z0-9_-]{8,})', body)
    if not m:
        return None
    try:
        raw = base64.urlsafe_b64decode(m.group(2) + '=' * (-len(m.group(2)) % 4))
        if m.group(1) == 'z':
            d = zlib.decompressobj(-15)
            raw = d.decompress(raw, MAX_PAYLOAD)
            if d.unconsumed_tail:
                return None
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, zlib.error, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get('v') != 1 or not isinstance(data.get('p'), list):
        return None
    return data


def _when(value, fallback: datetime, now: datetime) -> str:
    try:
        t = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if t.tzinfo is None:
            raise ValueError
    except ValueError:
        t = fallback
    # A capture cannot be from the future, nor older than its issue's week.
    return min(max(t, fallback - timedelta(days=7)), now).astimezone(ZoneInfo('Asia/Seoul')).isoformat()


def rows_from_issue(issue: dict, now: datetime) -> list[dict]:
    data = decode_payload(issue.get('body') or '')
    if not data:
        return []
    created = datetime.fromisoformat(str(issue.get('created_at') or now.isoformat()).replace('Z', '+00:00'))
    seen_at = _when(data.get('at'), created, now)
    site = re.sub(r'\s+', ' ', str(data.get('site') or ''))[:80]
    out = []
    for p in data['p'][:MAX_ROWS]:
        if not (isinstance(p, list) and len(p) >= 2 and all(isinstance(x, str) for x in p[:3])):
            continue
        url = capture_url(p[0])
        title = re.sub(r'\s+', ' ', p[1]).strip()[:180]
        if not url or len(title) < 3:
            continue
        out.append({'url': url, 'title': title, 'text': re.sub(r'\s+', ' ', p[2] if len(p) > 2 else '').strip()[:200],
                    'site': site, 'last_seen': seen_at, 'issue': issue.get('number')})
    return out


def merge(existing: list, new_rows: list, now: datetime) -> list:
    by_url = {r['url']: r for r in existing if isinstance(r, dict) and r.get('url')}
    for r in new_rows:
        old = by_url.get(r['url'])
        if old and old.get('last_seen', '') > r['last_seen']:
            continue
        by_url[r['url']] = {**r, 'first_seen': (old or {}).get('first_seen') or r['last_seen']}
    cutoff = now - timedelta(days=KEEP_DAYS)
    return sorted((r for r in by_url.values() if _age_ok(r.get('last_seen'), cutoff)), key=lambda r: (r.get('last_seen', ''), r['url']), reverse=True)


def _age_ok(value, cutoff: datetime) -> bool:
    try:
        return datetime.fromisoformat(str(value)) >= cutoff
    except (TypeError, ValueError):
        return False


def owner_issues(issues: list, owner: str) -> list:
    """Open issues the repository owner opened with the capture marker (never anyone else's)."""
    return [i for i in issues if isinstance(i, dict) and 'pull_request' not in i and i.get('state') == 'open'
            and (i.get('user') or {}).get('login', '').lower() == owner.lower() and i.get('author_association') == 'OWNER'
            and MARKER in (i.get('body') or '')]


def outcome(url: str, state: dict) -> str:
    j = state.get('jobs', {}).get(url)
    if j and j.get('status') == 'open':
        dl = j.get('deadline')
        return f"캘린더에 추가 · {TIERS.get(j.get('tier'), j.get('tier', ''))}" + (f' · 마감 {dl}' if dl else ' · 마감일 없음')
    if j:
        return '마감으로 확인됨'
    r = state.get('rejected', {}).get(url)
    if r:
        reason = str(r.get('reason', ''))
        return '제외 · ' + REASONS.get(reason.removeprefix('title_'), reason)
    return '아직 확인 전 · 다음 수집에서 처리'


def report_text(rows: list, state: dict) -> str:
    lines, added = [], 0
    for r in rows:
        o = outcome(r['url'], state)
        added += o.startswith('캘린더에 추가')
        lines.append(f"| {r['title'].replace('|', '/')} | {o} |")
    head = f'보낸 공고 {len(rows)}개 중 {added}개가 캘린더에 있습니다 (조건: 게임 개발 직군, 신입~3년).'
    return (head + '\n\n<details><summary>공고별 결과</summary>\n\n| 공고 | 결과 |\n|---|---|\n' + '\n'.join(lines) +
            '\n\n</details>\n\n같은 공고가 다른 채용 사이트에도 있으면 캘린더에는 한 번만 표시됩니다. '
            '마감일이 없는 공고는 다시 보내지 않으면 10일 뒤 "재확인" 표시가 붙습니다.')


def api(method: str, path: str, token: str, body: dict | None = None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                                          'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'korean-gamedev-live-capture'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b'null')


def fetch(token: str, repo: str, owner: str, now: datetime) -> int:
    issues = api('GET', f'/repos/{repo}/issues?state=open&creator={owner}&per_page=50', token)
    picked = owner_issues(issues or [], owner)
    new_rows, done = [], []
    for i in picked:
        rows = rows_from_issue(i, now)
        new_rows += rows
        done.append({'number': i['number'], 'urls': [r['url'] for r in rows]})
    existing = json.loads(LEADS.read_text('utf-8')) if LEADS.exists() else []
    LEADS.write_text(json.dumps(merge(existing, new_rows, now), ensure_ascii=False, indent=1) + '\n', 'utf-8')
    runner_file().write_text(json.dumps(done), 'utf-8')
    print(f'capture issues: {len(picked)} read, {len(new_rows)} postings')
    return 0


def report(token: str, repo: str) -> int:
    f = runner_file()
    done = json.loads(f.read_text('utf-8')) if f.exists() else []
    if not done:
        return 0
    state = json.loads(STATE.read_text('utf-8'))
    leads = {r['url']: r for r in json.loads(LEADS.read_text('utf-8'))} if LEADS.exists() else {}
    for item in done:
        rows = [leads[u] for u in item['urls'] if u in leads]
        text = report_text(rows, state) if rows else '이 이슈에서 읽을 수 있는 공고를 찾지 못했습니다. 캘린더로 보내기 버튼으로 다시 보내 주세요.'
        api('POST', f"/repos/{repo}/issues/{item['number']}/comments", token, {'body': text})
        api('PATCH', f"/repos/{repo}/issues/{item['number']}", token, {'state': 'closed', 'state_reason': 'completed'})
        print(f"capture issue #{item['number']}: reported and closed")
    return 0


def main(argv: list[str]) -> int:
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    repo = os.environ.get('GITHUB_REPOSITORY', 'kany638/korean-gamedev-live')
    owner = os.environ.get('GITHUB_REPOSITORY_OWNER') or repo.split('/')[0]
    if len(argv) != 2 or argv[1] not in ('fetch', 'report'):
        print(__doc__)
        return 2
    if not token:
        print('capture issues: no token, skipped')
        return 0
    try:
        return fetch(token, repo, owner, datetime.now(timezone.utc)) if argv[1] == 'fetch' else report(token, repo)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f'capture issues: {argv[1]} failed: {exc}')
        return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
