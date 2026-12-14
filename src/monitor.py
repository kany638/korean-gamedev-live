"""Discover, reverify known URLs, retain stable state, and publish audited feeds."""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import yaml
from .collector import Lead, crawl_lists, configure_domains, source_host_allowed
from .transport import PublicHTTP, FetchError, authorization_only
from .classifier import analyze, CLASSIFIER_VERSION, register_game_companies, role_class, title_experience, tier_for, SENIOR, OTHER_ROLE, OTHER_ROLE_V51, PROGRAMMER, DEV_PHRASE, GENERAL_BOARDS, GAME, TRAINING, NON_GAME_INDUSTRY, known_game_company, _company_key, page_company, explicit_programming
from .collector import canonical_posting_url
from .calendar_feed import make_ics
from .browser import PublicRenderer
from .industry_expansion import broaden_config, base_registry
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parent.parent
TZ=ZoneInfo('Asia/Seoul')


def read_json(path,default):
    try: return json.loads(Path(path).read_text('utf-8'))
    except FileNotFoundError: return copy.deepcopy(default)
    # Corrupt state is NOT treated as empty. Do not silently reset IDs/history.


def write_json(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+'\n','utf-8')
    os.replace(tmp,path)


def hours(iso,now):
    if not iso: return 1e9
    try:
        dt=datetime.fromisoformat(iso)
        if dt.tzinfo is None: dt=dt.replace(tzinfo=TZ)
        return (now-dt).total_seconds()/3600
    except (ValueError,TypeError): return 1e9


def fingerprint(job):
    ignored={'last_seen','last_verified','last_attempt','first_seen','revision','updated_at',
             'stale','last_error','closed_at','not_found_count'}
    return json.dumps({k:v for k,v in job.items() if k not in ignored},sort_keys=True,ensure_ascii=False)


# Rejections caused by a failed or skipped fetch are retried soon; decisions made
# from a page that was read (wrong role, too senior, closed ...) are retried
# after three days instead of twice a day, so they stop crowding out new postings.
TRANSIENT_REJECTIONS={'request_budget_reached','runtime_budget_reached','network_error','browser_page_budget_reached',
                      'detail_unreadable','unreadable','host_blocked_this_run','access_challenge','too_many_redirects'}


def retry_after_hours(reason):
    reason=str(reason or '')
    return 4 if reason in TRANSIENT_REJECTIONS or reason.startswith(('http_5','public_api_http_5')) else 72


def title_out_of_scope(title,source='',company='',typ=''):
    """Reason a posting is out of scope from its title alone, or None. The same
    rules analyze() applies to the title, so nothing it would accept is lost."""
    title=title or ''
    ti=title_experience(title)
    has_role=bool(PROGRAMMER.search(title) or DEV_PHRASE.search(title))
    if SENIOR.search(title): return 'senior_title'
    if TRAINING.search(title): return 'training_not_job'
    if NON_GAME_INDUSTRY.search(title): return 'not_game_development'
    if (OTHER_ROLE.search(title) or OTHER_ROLE_V51.search(title)) and not explicit_programming(title): return 'non_programming_role'
    if has_role and role_class(title) is None: return 'non_programming_role'
    if ti['low'] is not None and ti['low']>3 and not (ti['entry'] or ti['none'] or ti['mixed']): return 'experience_over_3'
    if typ=='program' and source in GENERAL_BOARDS and not (GAME.search(title+' '+company) or known_game_company(company)):
        return 'not_game_development'
    return None


# Postings the scanner cannot open itself; only a new alert email or capture refreshes them.
UNCHECKABLE=('email_alert_metadata','owner_capture_metadata')


def _later(a,b):
    """True when timestamp a is after timestamp b (False if a is missing)."""
    if not a: return False
    if not b: return True
    try: return datetime.fromisoformat(str(a))>datetime.fromisoformat(str(b))
    except (TypeError,ValueError): return False


def choose_queue(leads,state,now,cap,skip_sources=frozenset(),recheck_hours=3):
    known=state['jobs']; cache=state.setdefault('rejected',{})
    new=[]; revisit={}
    for lead in leads:
        if lead.url not in known:
            r=cache.get(lead.url,{})
            # A new capture of a posting is a new look at it (no page is fetched).
            recaptured=_later(lead.metadata.get('capture_seen_at'),r.get('last_attempt'))
            if recaptured or hours(r.get('last_attempt'),now)>=retry_after_hours(r.get('reason')):
                new.append(lead)
        else: revisit[lead.url]=lead
    # Crucial: direct re-checking is not dependent on still appearing on page 1.
    for url,j in known.items():
        if j.get('status')=='closed':
            # One look at a closed GameJob posting whose list row had no company,
            # to read the employer from its page.
            if not (j.get('company')=='회사 원문 확인' and j.get('source')=='gamejob' and not j.get('company_backfill_tried')):
                continue
        # Email-alert and owner-captured postings are only refreshed by a new
        # alert email or a new capture: the scanner cannot open those pages.
        if j.get('verification') in UNCHECKABLE: continue
        # Complete official lists are re-read every run; their script-only pages are not.
        if j.get('source') in skip_sources: continue
        revisit.setdefault(url,Lead(j['title'],url,j['company'],j['source'],
            {'_trusted_adapter':'greenhouse_recheck','board_token':j['public_api_board'],'id':j['public_api_job_id']} if j.get('public_api_board') and j.get('public_api_job_id') else {'_discovery_kind':'dated_program_page'} if j.get('source_class')=='official_program' and j.get('type')=='program' else {}))
    # Open postings are re-checked once they were last tried recheck_hours ago
    # (3 h: GitHub's six daily slots land roughly 3-4 h apart).
    # A posting captured again since it was last checked is due at once, so a
    # new capture restarts its freshness clock in this run.
    old=[x for x in revisit.values() if hours(known[x.url].get('last_attempt'),now)>=recheck_hours
         or _later(x.metadata.get('capture_seen_at'),known[x.url].get('last_verified'))]
    old.sort(key=lambda x:(0 if known[x.url].get('deadline') and known[x.url]['deadline'] <= (now.date()+timedelta(days=7)).isoformat() else 1,
                           known[x.url].get('last_verified','')))
    # Interleave sources so one large board cannot monopolize all new slots.
    groups=defaultdict(list)
    for x in new: groups[x.source].append(x)
    fair=[]
    while any(groups.values()):
        for src in sorted(groups):
            if groups[src]: fair.append(groups[src].pop(0))
    reserved=min(len(old),max(1,cap//2)) if old else 0
    selected=old[:reserved]+fair[:cap-reserved]
    selected+=old[reserved:reserved+max(0,cap-len(selected))]
    return selected


def migrate_state(state,now):
    state=copy.deepcopy(state);state.setdefault('jobs',{});state.setdefault('rejected',{})
    # Retain known URLs/first-seen time when upgrading, but never certify legacy
    # fields as freshly verified. All retained records are scheduled for recheck.
    for url,j in state['jobs'].items():
        j.setdefault('url',url)
        j.setdefault('first_seen',now.isoformat())
        j.setdefault('updated_at',j['first_seen'])
        j.setdefault('revision',0)
        j.setdefault('status','open')
        j.setdefault('tier','review')
        j.setdefault('company','회사 원문 확인')
        j.setdefault('source','legacy')
        j.setdefault('title','기존 공고 · 재확인 필요')
        j.setdefault('deadline',None)
        j.setdefault('deadline_at',None)
        j.setdefault('type','job')
        j.setdefault('experience','이전 버전 · 재검증 필요')
        j.setdefault('experience_bucket','unknown')
        j.setdefault('verification','legacy_unverified')
        j.setdefault('notice','기존 버전에서 이전된 기록. 상세페이지 재확인 전 신뢰하지 마세요.')
    if state.get('url_scheme',1)<3:
        rekey_jobkorea(state)
        state['url_scheme']=3
    if state.get('classifier_version')!=CLASSIFIER_VERSION:
        reclassify_stored(state,now)
    return state


def rekey_jobkorea(state):
    """One-time move to one URL per posting: JobKorea tracking parameters gone
    (scheme 2), KOG application-form links folded into posting links (scheme 3).
    Copies of a posting collapse into one record (open over closed, then the most
    recently verified; the earliest first-seen time is kept), and every JobKorea
    record is re-checked on the next run."""
    def rank(j): return (j.get('status')!='closed', j.get('last_verified') or '')
    jobs={}
    for url,j in state['jobs'].items():
        new=canonical_posting_url(url) or url
        if new!=url:
            j=dict(j,url=new,last_attempt=None)
        if new in jobs:
            keep,other=(j,jobs[new]) if rank(j)>=rank(jobs[new]) else (jobs[new],j)
            keep=dict(keep,first_seen=min(keep.get('first_seen') or '9',other.get('first_seen') or '9'))
            jobs[new]=keep
        else:
            jobs[new]=j
    state['jobs']=jobs
    for key in ('pending','rejected'):
        out={}
        for url,v in state.get(key,{}).items():
            new=canonical_posting_url(url) or url
            if key=='pending' and new in jobs: continue
            out.setdefault(new,v)
        state[key]=out


def reclassify_stored(state,now):
    """Apply the current title rules to stored records at once, then force a
    detail re-check. Titles that are now clearly out of scope leave the feeds
    immediately instead of waiting days for their turn in the re-check queue."""
    removed=0
    for url,j in list(state['jobs'].items()):
        title=j.get('title','')
        ti=title_experience(title)
        has_role=bool(PROGRAMMER.search(title) or DEV_PHRASE.search(title))
        out=title_out_of_scope(title,j.get('source',''),j.get('company',''),j.get('type',''))
        if out:
            state['rejected'][url]={'last_attempt':now.isoformat(),'reason':f'reclassified_v{CLASSIFIER_VERSION}'}
            del state['jobs'][url]; removed+=1; continue
        if j.get('status')=='closed': continue
        role=role_class(title) if has_role else None
        bucket=j.get('experience_bucket','unknown')
        if ti['low'] is not None:
            bucket='stretch' if 1<=ti['low']<=3 else 'entry' if ti['low']==0 else bucket
        elif ti['experienced']:
            bucket='experienced_unspecified'
        elif ti['none']:
            bucket='no_experience_requirement'
        elif ti['entry'] or ti['mixed']:
            bucket='entry' if bucket in ('unknown','experienced_unspecified') else bucket
        j['experience_bucket']=bucket
        j['tier']=tier_for(role or 'core',bucket,j.get('type')=='program')
        # Re-check soon with the new rules; keep last_verified untouched.
        j['last_attempt']=None
    # Postings rejected by earlier classifier rules get a fresh look under the
    # new ones (e.g. bare "클라이언트" titles once read as "role unclear").
    for url,r in list(state.get('rejected',{}).items()):
        if r.get('reason') in ('role_unclear_or_not_programming','non_programming_role','not_game_development'):
            del state['rejected'][url]
    state['classifier_version']=CLASSIFIER_VERSION
    state['reclassified']={'version':CLASSIFIER_VERSION,'at':now.isoformat(),'removed':removed}


def register_known_companies(config,state):
    names=[]
    for src in config.get('sources',[]):
        if src.get('source_class') in ('official_careers','official_program','corporate_discovery'):
            names+= [src.get('company','')]+list(src.get('targets',[]))
    try: names+=[row.get('name','') for row in base_registry().values()]
    except (OSError,ValueError): pass
    names+=[row.get('name','') for row in state.get('industry_roster_cache',{}).get('companies',[]) if isinstance(row,dict)]
    # Every employer advertising on GameJob (a games-only board) is a game company.
    names+=[j.get('company','') for j in state.get('jobs',{}).values() if j.get('source')=='gamejob']
    register_game_companies(n for n in names if n and n!='회사 원문 확인')


def scan(config,state,now,http=None,env=None,renderer=None):
    register_known_companies(config,state)
    state=migrate_state(state,now)
    configure_domains(config)
    http=http or PublicHTTP(timeout=config.get('request_timeout_seconds',12),
        delay=config.get('request_delay_seconds',1),max_requests=config.get('max_requests_per_run',220),
        domain_limit=config.get('max_requests_per_domain',50),max_seconds=config.get('max_runtime_seconds',1080))
    if isinstance(http,PublicHTTP):
        http.allowed_greenhouse_boards={s['board_token'] for s in config['sources'] if s.get('kind')=='greenhouse'}
        http.approved_json_endpoints={s['api']['url'] for s in config['sources'] if s.get('kind')=='json_list' and s.get('api',{}).get('url')}
        http.allowed_lever_sites={s['lever_site'] for s in config['sources'] if s.get('kind')=='lever' and s.get('lever_site')}
    # Broaden beyond the fixed V3 company list without discarding any earlier
    # verified posting state. Roster/homepage entries are never job postings.
    config, expansion_health = broaden_config(config,state,now,http,int(state.get('run_count',0)))
    configure_domains(config)
    register_known_companies(config,state)
    owned_renderer=renderer is None
    renderer=renderer or PublicRenderer(http,config.get('browser',{}))
    run_index=int(state.get('run_count',0))
    leads,health=crawl_lists(config,http,env=env,renderer=renderer,run_index=run_index)
    hmap={x['id']:x for x in health}
    pending=[];usable=[]
    for lead in leads:
        src=next((x for x in config['sources'] if x['id']==lead.source),{})
        restricted=src.get('mode') in ('manual','authorized_only') or authorization_only(urlparse(lead.url).hostname or '')
        if restricted and not lead.metadata:
            pending.append(dict(title=lead.title,url=lead.url,source=lead.source,
                                status='discovered_only_not_verified',note='공식/허가된 연동 필요. 달력에는 추가하지 않음.'))
        else: usable.append(lead)
    # Store overflow identities, not search snippets or descriptions, so configured
    # detail caps do not repeatedly erase less popular company leads.
    backlog=state.setdefault('pending',{})
    current={lead.url:lead for lead in usable}
    for url,item in list(backlog.items()):
        if url in state['jobs'] or hours(item.get('discovered_at'),now)>24*14:
            del backlog[url]; continue
        source=next((s for s in config['sources'] if s['id']==item.get('source')),None)
        if source and source.get('mode') not in ('manual','authorized_only','api'):
            current.setdefault(url,Lead(item['title'],url,item.get('company','회사 원문 확인'),item['source']))
    # Titles that are out of scope by the classifier's own title rules (senior,
    # training, art/planning, 4+ years) are recorded without spending a detail
    # check on them, which leaves the per-run budget for postings that may fit.
    title_filtered=Counter(); title_rejected=set()
    for url,lead in list(current.items()):
        if url in state['jobs'] or lead.metadata: continue
        reason=title_out_of_scope(lead.title,lead.source,lead.company)
        if reason:
            state['rejected'][url]={'last_attempt':now.isoformat(),'reason':'title_'+reason}
            backlog.pop(url,None); del current[url]; title_rejected.add(url); title_filtered[reason]+=1
    # A Greenhouse board or Lever site lists every job of that employer, so a
    # posting missing from a list that was read successfully has been removed.
    authoritative={s['id'] for s in config['sources'] if s.get('authoritative_list') or s.get('kind') in ('lever','greenhouse')}
    # An empty list may be an outage, not a hiring freeze: only a non-empty complete list can close postings.
    listed_ok={h['id'] for h in health if h.get('last_listing_ok') and h.get('links_seen',0)>0}
    seen_urls={lead.url for lead in leads}
    for url,j in list(state['jobs'].items()):
        if j.get('source') in authoritative and j.get('source') in listed_ok and j.get('status')!='closed' and url not in seen_urls:
            j.update(status='closed',closed_at=now.isoformat(),updated_at=now.isoformat(),last_attempt=now.isoformat(),
                     revision=j.get('revision',0)+1,last_error='removed_from_official_list')
    # Lists that show every open posting in scope (GameJob's programming lists,
    # read to the last page; JobKorea company pages): a posting that drops off
    # one was usually closed early, so it is re-checked in this run instead of
    # waiting for its next scheduled re-check. Once per disappearance.
    complete_lists={h['id'] for h in health
                    if next((s for s in config['sources'] if s['id']==h['id'] and s.get('lists_all_open')),None)
                    and h.get('pages') and all(p.get('status') in ('html_received','rendered_received') for p in h['pages'])
                    and all(p.get('status')=='html_received' for p in h.get('list_pages',[]))}
    for url,j in state['jobs'].items():
        if j.get('status')=='closed' or j.get('source') not in complete_lists: continue
        if url in seen_urls:
            j.pop('left_list_at',None)
        elif not j.get('left_list_at'):
            j['left_list_at']=now.isoformat(); j['last_attempt']=None
    # The same job posted on several boards is usually closed on all of them: when
    # one copy was found closed after another copy was last checked, re-check
    # that open copy now instead of at its next scheduled re-check.
    closed_copies={}
    for j in state['jobs'].values():
        if j.get('status')=='closed' and j.get('closed_at'):
            closed_copies.setdefault(_title_key(j.get('title'),j.get('company')),[]).append(j)
    for url,j in state['jobs'].items():
        if j.get('status')=='closed' or j.get('verification') in UNCHECKABLE: continue
        key=_title_key(j.get('title'),j.get('company'))
        if len(key)<4: continue
        for c in closed_copies.get(key,[]):
            if c.get('url')!=url and _same_company(c.get('company'),j.get('company')) and (c.get('closed_at') or '')>(j.get('last_attempt') or ''):
                j['last_attempt']=None; break
    queue=choose_queue(list(current.values()),state,now,int(config.get('max_details_per_scan',72)),skip_sources=frozenset(authoritative),
                     recheck_hours=float(config.get('recheck_after_hours',3)))
    chosen={x.url for x in queue}
    for lead in usable:
        if lead.url not in state['jobs'] and lead.url not in chosen and lead.url not in title_rejected and not lead.metadata:
            backlog.setdefault(lead.url,dict(title=lead.title,company=lead.company,source=lead.source,discovered_at=now.isoformat()))
    for url in chosen: backlog.pop(url,None)
    limit=int(config.get('max_pending_leads',1800))
    state['pending']=dict(sorted(backlog.items(),key=lambda pair:pair[1].get('discovered_at',''),reverse=True)[:limit])
    reasons=Counter();verified=0;changed=0;created=0;errors=0
    for lead in queue:
        prev=state['jobs'].get(lead.url)
        backfill=bool(prev and prev.get('status')=='closed')
        if backfill: prev['company_backfill_tried']=True
        h=hmap.get(lead.source)
        if h: h['detail_attempts']+=1
        html=None
        try:
            src=next((x for x in config['sources'] if x['id']==lead.source),{})
            if lead.metadata.get('_trusted_adapter') in ('greenhouse_public_api','greenhouse_recheck'):
                jobid=lead.metadata.get('id') or lead.metadata.get('record',{}).get('id')
                record=http.greenhouse_json(lead.metadata['board_token'],jobid)
                if not isinstance(record,dict) or not isinstance(record.get('content'),str):
                    raise FetchError('official_api_detail_schema_error')
                lead=Lead(lead.title,lead.url,lead.company,lead.source,{'_trusted_adapter':'greenhouse_public_api',
                    'board_token':lead.metadata['board_token'],'record':record})
                html=None
            elif lead.metadata.get('_trusted_adapter') in ('saramin_api','lever_public_api','official_list_api','email_alert','owner_capture'):
                html=None
            else:
                html=http.get(lead.url)
            lead=Lead(lead.title,lead.url,lead.company,lead.source,{**lead.metadata,
                '_source_class':lead.metadata.get('_source_class') or src.get('source_class','job_board'),
                '_game_company_source':bool(src.get('game_companies_only') or lead.metadata.get('_game_company_source'))})
            job,reason=analyze(lead,html,now.date())
            if reason=='unreadable' and html and src.get('render_js'):
                html=renderer.render(lead.url,src,html,'detail')
                job,reason=analyze(lead,html,now.date())
            reasons[reason]+=1
            # A page fetched successfully but unparsable is not a verified listing.
            if reason=='unreadable': raise FetchError('detail_unreadable')
            verified+=1
            if h: h['detail_verified']+=1
            if not job:
                if backfill:
                    # Already closed: only fill the employer; keep closed_at so the
                    # 30-day removal clock is not reset.
                    if html: prev['company']=page_company(html) or prev['company']
                    continue
                if prev and reason in ('closed','expired','experience_over_3','students_only','senior_title'):
                    prev.update(status='closed',closed_at=now.isoformat(),last_verified=now.isoformat(),
                                last_attempt=now.isoformat(),updated_at=now.isoformat(),revision=prev.get('revision',0)+1)
                    changed+=1
                elif prev and reason in ('non_programming_role','not_game_development','role_unclear_or_not_programming','training_not_job','outside_target_country'):
                    # The page was read successfully and is out of scope under the
                    # current rules: drop it from the feeds instead of letting it linger.
                    state['rejected'][lead.url]={'last_attempt':now.isoformat(),'reason':reason}
                    del state['jobs'][lead.url]; changed+=1
                elif prev:
                    # Do not certify a broken or irrelevant parser result as fresh.
                    prev.update(last_attempt=now.isoformat(),last_error=reason)
                else:
                    state['rejected'][lead.url]={'last_attempt':now.isoformat(),'reason':reason}
                continue
            if h: h['matched']+=1
            job['status']='open'
            job['source_class']=src.get('source_class','job_board')
            if prev:
                if job['company']=='회사 원문 확인': job['company']=prev['company']
                meaningful=fingerprint(prev)!=fingerprint(job)
                job.update(first_seen=prev['first_seen'],revision=prev.get('revision',0)+int(meaningful),
                           updated_at=now.isoformat() if meaningful else prev.get('updated_at',now.isoformat()))
                changed+=int(meaningful)
            else:
                created+=1
                job.update(first_seen=now.isoformat(),revision=0,updated_at=now.isoformat())
            job.update(last_seen=now.isoformat(),last_verified=now.isoformat(),last_attempt=now.isoformat(),last_error=None)
            if lead.metadata.get('_trusted_adapter')=='email_alert' and lead.metadata.get('email_seen_at'):
                # Only the alert email vouches for this posting: its age is the record's age.
                job['last_verified']=lead.metadata['email_seen_at']
            if lead.metadata.get('_trusted_adapter')=='owner_capture' and lead.metadata.get('capture_seen_at'):
                # Likewise the owner's capture: the record is as old as the capture.
                job['last_verified']=lead.metadata['capture_seen_at']
                job['source_class']=lead.metadata.get('_source_class') or job['source_class']
            state['jobs'][lead.url]=job
        except Exception as exc:
            errors+=1
            code=exc.code if isinstance(exc,FetchError) else type(exc).__name__
            reasons[code]+=1
            if h: h['last_detail_error']=code
            if prev:
                prev.update(last_attempt=now.isoformat(),last_error=code)
                # A page that has not been verified for 3+ days and now answers
                # with a server error (Actoz returns 500 for removed postings)
                # is closed instead of lingering as "재확인" for 30 days.
                if code.startswith('http_5') and prev.get('status')!='closed' and hours(prev.get('last_verified'),now)>=72:
                    prev.update(status='closed',closed_at=now.isoformat(),updated_at=now.isoformat(),
                                revision=prev.get('revision',0)+1,last_error='page_error_for_3_days')
                if code in ('http_404','http_410','public_api_http_404','public_api_http_410') and prev.get('status')!='closed':
                    prev['not_found_count']=prev.get('not_found_count',0)+1
                    if prev['not_found_count']>=2:
                        prev.update(status='closed',closed_at=now.isoformat(),updated_at=now.isoformat(),revision=prev.get('revision',0)+1)
            else:
                state['rejected'][lead.url]={'last_attempt':now.isoformat(),'reason':code}
    if owned_renderer: renderer.close()
    state['run_count']=run_index+1
    source_history=state.setdefault('source_history',{})
    for h in health:
        previous=source_history.get(h['id'],{})
        # Scheduled rotations are NOT attempts; retain the genuine checked-at time.
        h['checked_at']=previous.get('checked_at') if h['status']=='scheduled_rotation_skip' else now.isoformat()
        fetched=any(p.get('status') in ('html_received','rendered_received') for p in h.get('pages',[])) or h['status'] in ('api_response_received','official_api_response_received') or h.get('last_listing_ok')
        h['last_listing_success']=now.isoformat() if fetched else previous.get('last_listing_success')
        h['last_detail_success']=now.isoformat() if h['detail_verified'] else previous.get('last_detail_success')
        source_history[h['id']]={k:h[k] for k in ('checked_at','status','last_listing_success','last_detail_success')}
    state['last_scanned']=now.isoformat()
    if verified: state['last_verified_scan']=now.isoformat()
    state['version']=4 if expansion_health.get('enabled') else 3
    for url,r in list(state['rejected'].items()):
        if hours(r.get('last_attempt'),now)>24*14: del state['rejected'][url]
    for url,r in list(state['jobs'].items()):
        if r.get('status')=='closed' and hours(r.get('closed_at'),now)>24*90: del state['jobs'][url]
    # Nothing was due: every open posting was tried within the re-check window
    # (not the same as a run that verified nothing because sources failed).
    recheck_hours=float(config.get('recheck_after_hours',3))
    open_jobs=[j for j in state['jobs'].values() if j.get('status')!='closed']
    nothing_due=not queue and bool(open_jobs) and all(hours(j.get('last_attempt'),now)<recheck_hours+1 for j in open_jobs)
    health_out=dict(version=state['version'],industry_expansion=expansion_health,
                   expanded_source_catalog=[{k:v for k,v in x.items() if k in ('id','name','url','mode','note','source_class','targets','reference_url','reference_status','entry_points','render_js')} for x in config['sources']],last_scan_kst=now.isoformat(),last_verified_scan_kst=state.get('last_verified_scan'),
                   sources=health,candidate_links=len(leads),unverified_candidates=pending[:150],
                   detail_attempts=len(queue),deferred_detail_links=len(state['pending']),source_class_counts=dict(Counter(s.get('source_class','job_board') for s in config['sources'])),verified_detail_records=verified,new_matches=created,changed_matches=changed,
                   detail_errors=errors,request_count=http.requests_made,classification_counts=dict(reasons),
                   title_filtered=dict(title_filtered),
                   run_status='records_verified' if verified else 'nothing_due' if nothing_due else 'degraded_no_verified_details',
                   warning='Broadened rotating discovery, NOT exhaustive market coverage. Only successful listing/detail checks count; check source failures.')
    return state,health_out


def published_jobs(state,now,cfg):
    out=[]
    for j in state.get('jobs',{}).values():
        j=copy.deepcopy(j)
        if j.get('status')=='closed':
            if hours(j.get('closed_at'),now)<=24*int(cfg.get('cancelled_retention_days',30)): out.append(j)
            continue
        if j.get('deadline') and j['deadline']<(now.date()-timedelta(days=14)).isoformat(): continue
        # Email-alert postings cannot be re-checked; they count as current for
        # three weeks after the last email that mentioned them, and owner
        # captures for ten days (the capture page asks for a weekly capture).
        limit=(24*21 if j.get('verification')=='email_alert_metadata' else 24*10 if j.get('verification')=='owner_capture_metadata'
               else float(cfg.get('stale_after_hours',48)))
        j['stale']=hours(j.get('last_verified'),now)>limit
        if j['stale'] and hours(j.get('last_verified'),now)>24*30: continue
        out.append(j)
    return out


def _title_key(title,company=''):
    t=re.sub(r'\(주\)|㈜|주식회사','',title or '')
    # "[넷마블] 게임보안 개발자 모집" and "게임 보안 개발자 모집" from 넷마블 are the
    # same job: drop a leading bracket that only repeats the company name.
    m=re.match(r'\s*\[([^\]]{1,30})\]\s*',t); ck=_company_key(company)
    if m and len(ck)>=2:
        bk=_company_key(m.group(1))
        if bk and (bk in ck or ck in bk): t=t[m.end():]
    return re.sub(r'[\s\[\]\(\)\{\}<>·ㆍ:;,./\\_|~!?"\'’+&-]+','',t).lower()


# Latin and Hangul names of the same studios as job boards print them.
COMPANY_ALIASES={'nc':'엔씨','ncsoft':'엔씨','엔씨소프트':'엔씨','nexon':'넥슨','넥슨코리아':'넥슨','nexonkorea':'넥슨',
                 'com2us':'컴투스','krafton':'크래프톤','smilegate':'스마일게이트','netmarble':'넷마블','pearlabyss':'펄어비스',
                 'gravity':'그라비티','webzen':'웹젠','wemade':'위메이드','nhn':'엔에이치엔','shiftup':'시프트업',
                 'devsisters':'데브시스터즈','kakaogames':'카카오게임즈','neowiz':'네오위즈','neople':'네오플','devcat':'데브캣'}


def _same_company(a,b):
    """'exact', 'similar' (one name contains the other, e.g. 넷마블/넷마블컴퍼니) or None."""
    a,b=_company_key(a),_company_key(b)
    a,b=COMPANY_ALIASES.get(a,a),COMPANY_ALIASES.get(b,b)
    if not a or not b or '회사원문확인' in (a,b): return None
    if a==b: return 'exact'
    return 'similar' if min(len(a),len(b))>=2 and (a in b or b in a) else None


def merge_duplicates(jobs,now):
    """One event per job. The same posting listed on several boards, or re-posted
    under a new URL, is merged: the open, verified copy with the soonest real
    deadline wins and the other links go in its notice. When the company names
    only resemble each other (넷마블/넷마블컴퍼니), short generic titles
    ("서버 프로그래머") are not merged, so different employers' jobs stay apart."""
    today=now.date().isoformat()
    def rank(j):
        dl=j.get('deadline')
        # A copy that states the exact closing time beats one with the date only.
        # A copy the scanner re-checks (and can close) beats an alert-email or
        # captured copy of the same job, which only the owner can refresh.
        return (j.get('status')=='closed', bool(j.get('stale')), bool(dl and dl<today), dl is None,
                j.get('verification') in UNCHECKABLE, dl or '', not j.get('deadline_at'), hours(j.get('last_verified'),now))
    groups=[]
    for j in jobs:
        key=_title_key(j.get('title'),j.get('company'))
        for g in groups:
            same=_same_company(g['jobs'][0].get('company'),j.get('company')) if g['key']==key else None
            if (same=='exact' and len(key)>=4) or (same=='similar' and len(key)>=12):
                g['jobs'].append(j); break
        else:
            groups.append({'key':key,'jobs':[j]})
    out=[]
    for g in groups:
        best,*rest=sorted(g['jobs'],key=rank)
        if rest:
            best=copy.deepcopy(best)
            others=[r['url'] for r in rest if r['url']!=best['url']][:4]
            if others:
                best['notice']=(best.get('notice','')+' 같은 공고의 다른 게시처: '+' , '.join(others)).strip()
                best['merged_urls']=others
        out.append(best)
    return out


def publish(config,state,health,now,output:Path):
    site=output/'site';site.mkdir(parents=True,exist_ok=True)
    jobs=merge_duplicates(published_jobs(state,now,config),now)
    feeds={'calendar.ics':('실시간 게임개발 채용공고',jobs),
           'entry.ics':('실시간 · 신입/경력무관',[j for j in jobs if j['tier']=='primary']),
           'stretch.ics':('실시간 · 1~3년 도전',[j for j in jobs if j['tier']=='stretch']),
           'review.ics':('실시간 · 자격확인',[j for j in jobs if j['tier']=='review']),
           'secondary.ics':('실시간 · 보조 분야',[j for j in jobs if j['tier']=='secondary']),
           # The same events split by whether a posting states a deadline, for two
           # calendars side by side: dated postings and 상시 채용 (no deadline).
           'deadline.ics':('실시간 게임개발 · 마감일 있는 공고',[j for j in jobs if j.get('deadline')]),
           'rolling.ics':('실시간 게임개발 · 상시 채용',[j for j in jobs if not j.get('deadline')])}
    for filename,(name,rows) in feeds.items():
        (site/filename).write_bytes(make_ics(rows,now,config.get('review_after_days',2),name).encode('utf-8'))
    public_fields={'title','company','url','source','deadline','deadline_at','deadline_basis','experience','experience_bucket',
                   'graduate_eligibility','type','employment','tier','location','fit','status','stale','first_seen',
                   'last_verified','last_error','verification','notice','min_years','max_years','source_class'}
    write_json(site/'jobs.json',[{k:v for k,v in j.items() if k in public_fields} for j in jobs])
    health['calendar_events']=len(jobs)
    health['active_events']=sum(j.get('status')!='closed' for j in jobs)
    write_json(site/'health.json',health)
    write_json(site/'source_catalog.json',health.get('expanded_source_catalog') or [{k:v for k,v in s.items() if k in ('id','name','url','mode','note','source_class','targets','reference_url','reference_checked','reference_status','entry_points','render_js')} for s in config['sources']])
    write_json(output/'data/state.json',state)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=ROOT)
    parser.add_argument('--config',type=Path,default=ROOT/'config.yaml')
    parser.add_argument('--as-of',help='Test only; ISO datetime. Omit for production.')
    args=parser.parse_args()
    cfg=yaml.safe_load(args.config.read_text('utf-8'))
    state=read_json(args.output/'data/state.json',{'version':3,'jobs':{},'rejected':{}})
    now=datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(TZ)
    if now.tzinfo is None: now=now.replace(tzinfo=TZ)
    state,health=scan(cfg,state,now)
    publish(cfg,state,health,now,args.output)
    print(json.dumps({k:health[k] for k in ('run_status','candidate_links','verified_detail_records','new_matches','detail_errors','calendar_events')},ensure_ascii=False))
    summary=os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as f:
            f.write('# Live recruitment scan\n\n')
            f.write(f'Run: {health["run_status"]}; verified details: {health["verified_detail_records"]}; events: {health["calendar_events"]}\n\n')
            f.write('A green workflow does not prove every source is covered. Read the dashboard source-health table.\n')

if __name__=='__main__': main()
