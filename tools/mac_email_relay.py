#!/usr/bin/env python3
"""Mac-side relay: job-alert emails in Apple Mail -> data/email_leads.json.

Runs on the owner's Mac (launchd, hourly) because some studios' own careers
sites cannot be read automatically, but they, Saramin, Wanted or LinkedIn will
email the owner new postings. Only the posting itself leaves the Mac:

  * Messages are read only from a fixed list of job-site senders, and only when
    the subject is an alert ("새로운 채용이 시작됐어요", "맞춤 채용정보", ...).
    Application, résumé, offer, interview, result and account emails are never
    opened (subjects are checked before any message body is fetched).
  * From an alert, only posting links of known job sites are kept, as clean
    canonical URLs rebuilt from the posting id. Tracking links are never
    requested and none of their parameters are kept.
  * Stored per posting: url, title, company, site, first/last seen dates. No
    names, addresses, subjects or email text.

Usage: mac_email_relay.py --repo <clone> [--days 21] [--dry-run]
Standard library only (macOS ships Python 3.9).
"""
from __future__ import annotations

import argparse
import email
import html
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email import policy
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlparse

KST = timezone(timedelta(hours=9))

# sender domain -> subject wording that marks a job alert from that sender
ALERT_SENDERS = {
    'saramin.co.kr': r'새로운\s*채용이\s*시작|맞춤\s*채용|추천\s*(?:공고|채용)|관심\s*기업|신규\s*(?:채용|공고)',
    'wanted.co.kr': r'포지션|추천|새로운|알림|채용',
    'linkedin.com': r'job|jobs|채용|공고|포지션',
    'jobkorea.co.kr': r'맞춤\s*채용|추천\s*(?:공고|채용)|관심\s*기업|신규\s*(?:채용|공고)|새로운\s*(?:채용|공고)',
    'gamejob.co.kr': r'맞춤\s*채용|추천\s*(?:공고|채용)|관심\s*기업|신규\s*(?:채용|공고)|새로운\s*(?:채용|공고)',
    'jumpit': r'추천|새로운|맞춤|포지션|알림',
    'nexon': r'채용\s*알림|신규\s*(?:채용|공고)|관심\s*공고|새로운\s*(?:채용|공고)',
    'ncsoft': r'채용\s*알림|신규\s*(?:채용|공고)|관심\s*공고|새로운\s*(?:채용|공고)',
    'neople': r'채용\s*알림|신규\s*(?:채용|공고)|새로운\s*(?:채용|공고)',
    'gravity.co.kr': r'채용\s*알림|신규\s*(?:채용|공고)|새로운\s*(?:채용|공고)',
}
# Never an alert, whatever the sender: the owner's own applications and account.
PERSONAL = re.compile(r'지원(?:하신|이|완료|현황|자)|열람|포지션\s*제안|면접|합격|불합격|결과|전형|개인정보|비밀번호|인증|'
                      r'이력서|입사|계정|결제|로그인|탈퇴|쿠폰|이벤트|당첨|설문|약관|수신\s*동의|마감되었습니다', re.I)

# posting URL patterns -> canonical URL builder (applied to a link and to any
# URL found inside its query parameters, e.g. Saramin's mcheck_utm.php?url=...)
POSTING_PATTERNS = [
    ('saramin', re.compile(r'saramin\.co\.kr/.*?[?&]rec_idx=(\d+)'),
     lambda m: 'https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=' + m.group(1)),
    ('wanted', re.compile(r'wanted\.co\.kr/wd/(\d+)'), lambda m: 'https://www.wanted.co.kr/wd/' + m.group(1)),
    ('linkedin', re.compile(r'linkedin\.com/(?:comm/)?jobs/view/(\d+)'), lambda m: 'https://www.linkedin.com/jobs/view/' + m.group(1)),
    ('nexon', re.compile(r'careers\.nexon\.com/recruit/(\d+)'), lambda m: 'https://careers.nexon.com/recruit/' + m.group(1)),
    ('ncsoft', re.compile(r'careers\.ncsoft\.com/apply/view/(\d+)(?:\?companyId=([A-Za-z0-9]+))?'),
     lambda m: 'https://careers.ncsoft.com/apply/view/' + m.group(1) + ('?companyId=' + m.group(2) if m.group(2) else '')),
    ('jobkorea', re.compile(r'jobkorea\.co\.kr/Recruit/GI_Read/(\d+)', re.I), lambda m: 'https://www.jobkorea.co.kr/Recruit/GI_Read/' + m.group(1)),
    ('gamejob', re.compile(r'gamejob\.co\.kr/.*?[?&]GI_No=(\d+)', re.I), lambda m: 'https://www.gamejob.co.kr/Recruit/GI_Read/View?GI_No=' + m.group(1)),
    ('jumpit', re.compile(r'jumpit\.saramin\.co\.kr/position/(\d+)'), lambda m: 'https://jumpit.saramin.co.kr/position/' + m.group(1)),
]
GENERIC_LINK_TEXT = re.compile(r'^(?:지원하기|자세히\s*보기|상세\s*보기|공고\s*보기|보기|바로\s*가기|더\s*보기|view|apply|see\s+(?:job|more)|more)$', re.I)


def canonical_posting(href: str, depth: int = 0):
    """(site, canonical url) for a posting link, looking inside wrapped URLs."""
    href = html.unescape(href or '')
    for site, rx, build in POSTING_PATTERNS:
        m = rx.search(href)
        if m:
            return site, build(m)
    if depth < 2:
        for _, value in parse_qsl(urlparse(href).query, keep_blank_values=False):
            value = unquote(value)
            if value.startswith(('http://', 'https://')):
                found = canonical_posting(value, depth + 1)
                if found:
                    return found
    return None


def clean(text: str) -> str:
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', text or ''))).strip()


def company_from_subject(sender_domain: str, subject: str):
    if sender_domain == 'saramin.co.kr':
        m = re.search(r'(?:^|,\s*)([^,]{2,40}?)에서\s*새로운\s*채용이\s*시작', subject or '')
        if m:
            return m.group(1).strip()
    return None


def html_part(raw_source: str):
    msg = email.message_from_string(raw_source, policy=policy.default)
    for part in msg.walk():
        if part.get_content_type() == 'text/html':
            try:
                return part.get_content()
            except Exception:
                return None
    return None


def extract_postings(body: str, sender_domain: str, subject: str):
    """Posting leads from one alert email's HTML: {url: {site, title, company}}."""
    found = {}
    default_company = company_from_subject(sender_domain, subject)
    for m in re.finditer(r'<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', body or '', re.S | re.I):
        posting = canonical_posting(m.group(1))
        if not posting:
            continue
        site, url = posting
        text = clean(m.group(2))
        entry = found.setdefault(url, {'site': site, 'title': '', 'company': default_company})
        if text and not GENERIC_LINK_TEXT.match(text) and len(text) > len(entry['title']) and len(text) <= 180:
            entry['title'] = text
    return {u: e for u, e in found.items() if e['title']}


APPLESCRIPT_LIST = r'''
on run argv
  set cutoffDays to (item 1 of argv) as integer
  set doms to rest of argv
  if application "Mail" is not running then return "MAIL_NOT_RUNNING"
  set RS to ASCII character 30
  set US to ASCII character 31
  set out to ""
  tell application "Mail"
    set cutoff to (current date) - (cutoffDays * days)
    repeat with d in doms
      set ms to (messages of inbox whose date received > cutoff and sender contains (d as text))
      repeat with m in ms
        set out to out & RS & (d as text) & US & (id of m as text) & US & ((date received of m) as «class isot» as string) & US & (subject of m)
      end repeat
    end repeat
  end tell
  return out
end run
'''

APPLESCRIPT_SOURCE = r'''
on run argv
  set mid to (item 1 of argv) as integer
  tell application "Mail"
    return source of (first message of inbox whose id is mid)
  end tell
end run
'''


def osascript(script: str, *args: str) -> str:
    r = subprocess.run(['/usr/bin/osascript', '-', *args], input=script, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:200])
    return r.stdout


def alert_messages(days: int):
    """[(sender_domain, message_id, received_iso, subject)] of alert emails only."""
    out = osascript(APPLESCRIPT_LIST, str(days), *ALERT_SENDERS.keys())
    if out.strip() == 'MAIL_NOT_RUNNING':
        return None
    rows = []
    for rec in out.split('\x1e'):
        parts = rec.strip('\n').split('\x1f')
        if len(parts) != 4:
            continue
        dom, mid, received, subject = parts
        if PERSONAL.search(subject) or not re.search(ALERT_SENDERS.get(dom, r'(?!)'), subject, re.I):
            continue
        rows.append((dom, mid, received, subject))
    return rows


def merge(existing: list, new: dict, now: datetime, keep_days: int = 30) -> list:
    by_url = {e['url']: e for e in existing}
    for url, e in new.items():
        old = by_url.get(url)
        if old:
            old.update(title=e['title'] or old['title'], company=e['company'] or old.get('company'),
                       last_seen=max(old.get('last_seen', ''), e['last_seen']))
        else:
            by_url[url] = {'url': url, 'site': e['site'], 'title': e['title'], 'company': e['company'],
                           'first_seen': e['last_seen'], 'last_seen': e['last_seen']}
    cutoff = (now - timedelta(days=keep_days)).isoformat()
    rows = [e for e in by_url.values() if e.get('last_seen', '') >= cutoff]
    return sorted(rows, key=lambda e: (e['last_seen'], e['url']), reverse=True)


def run(repo: Path, days: int, dry_run: bool) -> str:
    target = repo / 'data' / 'email_leads.json'
    msgs = alert_messages(days)
    if msgs is None:
        return 'skip: Mail is not running'
    collected = {}
    for dom, mid, received, subject in msgs:
        body = html_part(osascript(APPLESCRIPT_SOURCE, mid))
        try:
            seen = datetime.fromisoformat(received).replace(tzinfo=KST).isoformat()
        except ValueError:
            seen = datetime.now(KST).isoformat()
        for url, e in extract_postings(body, dom, subject).items():
            prev = collected.get(url)
            if not prev or seen > prev['last_seen']:
                collected[url] = dict(e, last_seen=seen)
    existing = json.loads(target.read_text('utf-8')) if target.exists() else []
    rows = merge(existing, collected, datetime.now(KST))
    text = json.dumps(rows, ensure_ascii=False, indent=2) + '\n'
    if dry_run:
        return f'dry run: {len(msgs)} alert emails, {len(collected)} postings, {len(rows)} kept'
    if target.exists() and target.read_text('utf-8') == text:
        return f'no change: {len(msgs)} alert emails, {len(rows)} postings kept'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, 'utf-8')
    return f'updated: {len(msgs)} alert emails, {len(collected)} postings this time, {len(rows)} kept'


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(['/usr/bin/git', '-C', str(repo), *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError('git ' + ' '.join(args[:2]) + ': ' + r.stderr.strip()[:200])
    return r.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', type=Path, required=True)
    ap.add_argument('--days', type=int, default=21)
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    if not a.dry_run:
        git(a.repo, 'pull', '--rebase', '--autostash', '-q')
    result = run(a.repo, a.days, a.dry_run)
    if result.startswith('updated'):
        git(a.repo, 'add', 'data/email_leads.json')
        git(a.repo, 'commit', '-q', '-m', 'Update job-alert email leads [skip ci]',
            '-m', 'Posting links, titles and companies from job-alert emails (no email content).')
        for _ in range(3):
            try:
                git(a.repo, 'push', '-q', 'origin', 'HEAD:main')
                break
            except RuntimeError:
                git(a.repo, 'pull', '--rebase', '-q')
        else:
            result += ' (push failed)'
    print(result)
    return 0


if __name__ == '__main__':
    sys.exit(main())
