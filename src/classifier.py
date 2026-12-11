"""Rule-based suitability extraction, not an AI hiring/eligibility guarantee.

All text is untrusted data. There is no LLM, code execution or auto-application.
Experience, education, role, source verification, and deadlines are distinct.
"""
from __future__ import annotations
import json
import html as html_lib
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from .collector import Lead

TZ=ZoneInfo('Asia/Seoul')
PROGRAMMER=re.compile(r'프로그래머|프로그래밍|개발자|개발직|엔지니어|programmer|engineer|developer|테크니컬\s*아티스트|technical\s*artist|(?<![A-Za-z])TA(?![A-Za-z])',re.I)
GAME=re.compile(r'게임|game|Unreal|언리얼|UE[45]|게임플레이',re.I)
TECH=re.compile(r'C\+\+|Unreal|언리얼|UE\s?[45]|게임플레이|gameplay',re.I)
OTHER_ROLE=re.compile(r'기획자|게임\s*기획|기획|게임\s*디자인|(?:아트|art)\s*인턴|\bartist\b|캐릭터\s*모델링|모델링|디자이너|designer|아티스트|애니메이터|모델러|이펙터|이펙트|원화|마케팅|인사팀|인사|리크루터|recruiter|채용\s*담당|고객\s*센터|\bQA\b|사업|홍보|(?<![A-Za-z])PR(?![A-Za-z])|(?<![A-Za-z])PM(?![A-Za-z])|운영|모니터링|퍼블리싱|현지화|번역|전략|유료화|분석\s*담당|라벨링|어시스턴트|assistant|(?<![A-Za-z])HR(?![A-Za-z])|피플|sales|세일즈|판매|영업|(?<![A-Za-z])CS(?![A-Za-z])|상담|생산직|물류|회계|재무|세무|법무|총무|비서|사운드|효과음|보이스|성우',re.I)
SENIOR=re.compile(r'\b(senior|principal|staff|lead)\b|(?<![A-Za-z])Sr\.|시니어|팀장|수석|실장|테크\s*리드|팀장급',re.I)
PROGRAM=re.compile(r'인턴십|인턴|공채|채용연계|넥토리얼|NexTorial|GENIUS|internship',re.I)
TRAINING=re.compile(r'국비|아카데미|교육생|부트캠프|강사|튜터|교육과정',re.I)
FULLDATE=r'(20\d{2})\s*(?:[./-]|년\s*)\s*(\d{1,2})\s*(?:[./-]|월\s*)\s*(\d{1,2})(?:일)?'
DATE_RE=re.compile(FULLDATE)
CLASSIFIER_VERSION=12
# Art/content titles that slipped through V5 (animation, 2D/3D character art,
# "game art AI" internships, stylists, creators, UX research). A title that also
# names programming work (e.g. "애니메이션 프로그래머") is still kept.
OTHER_ROLE_V51=re.compile(r'애니메이션|[23]D\s*캐릭터|게임\s*아트|아트\s*AI|스타일리스트|크리에이터|UX\s*리서치',re.I)
# Engineering titles that are not software development for games, even though
# they contain "engineer" (sound/voice/QA test/IT helpdesk/security policy).
NONPROG_ENGINEER=re.compile(r'사운드|음향|효과음|보이스|voice|녹음|recording|오디오|audio|(?<![A-Za-z])QA(?![A-Za-z])|테스트\s*엔지니어|test\s*engineer|테스터|tester|IT\s*engineer|IT\s*엔지니어|헬프\s*데스크|helpdesk|전산|보안\s*(?:정책|관제|운영)|개인정보|정보보호',re.I)
STRONG_PROGRAMMING=re.compile(r'프로그래머|programmer|프로그래밍|자동화|automation|SDET|\bdeveloper\b|개발자',re.I)
# Specific game-programming roles from the user's target list (client, gameplay,
# Unreal, Unity, C++, C#, server, AI, engine, graphics, tools, TA).
CORE_SPECIFIC=re.compile(r'클라이언트|client|게임\s*플레이|gameplay|언리얼|unreal|UE\s?[45]|유니티|unity|C\+\+|C#|엔진|engine(?!er)|그래픽|graphics|렌더|render|셰이더|shader|'
    r'게임\s*서버|서버\s*(?:프로그래머|개발)|server\s*(?:programmer|developer)|게임\s*AI|game\s*AI|AI\s*프로그래머|물리|physics|툴\s*프로그래머|tools?\s*programmer|'
    r'테크니컬\s*아티스트|technical\s*artist|(?<![A-Za-z])TA(?![A-Za-z])|애니메이션\s*프로그래머|(?:콘|컨)텐츠\s*프로그래머|전투\s*프로그래머|게임\s*(?:프로그래머|개발자|프로그래밍)|game\s*(?:programmer|developer)',re.I)
# Other technical work at game companies: published in the secondary feed.
ADJACENT=re.compile(r'시스템\s*엔지니어|system\s*engineer|네트워크\s*엔지니어|network\s*engineer|데이터|(?<![A-Za-z])data(?![A-Za-z])|머신\s*러닝|machine\s*learning|(?<![A-Za-z])ML(?![A-Za-z])|AI\s*(?:엔지니어|engineer|연구|research|응용|서비스|플랫폼|inference)|'
    r'research|리서치|연구|백엔드|backend|back-end|웹|(?<![A-Za-z])web(?![A-Za-z])|프론트|front|플랫폼|platform|devops|(?<![A-Za-z])SRE(?![A-Za-z])|인프라|infra|클라우드|cloud|'
    r'보안|security|(?<![A-Za-z])DBA(?![A-Za-z])|데이터베이스|빌드|(?<![A-Za-z])build(?![A-Za-z])|자동화|automation|SDET|앱\s*개발|iOS|안드로이드|android|ERP|정보\s*시스템',re.I)
DEV_PHRASE=re.compile(r'(?:클라이언트|client|서버|server|엔진|engine(?!er)|언리얼|unreal|유니티|unity|C\+\+|C#|게임\s*플레이|gameplay|게임|game)\s*(?:개발|development|프로그래밍)|개발\s*[\(\[]?\s*(?:클라이언트|서버|언리얼|유니티)|[\(\[]\s*(?:클라이언트|서버|프로그래밍|프로그래머)\s*[\)\]]|AI\s*(?:응용\s*)?개발',re.I)
ADJACENT_STRONG=re.compile(r'데이터|(?<![A-Za-z])data(?![A-Za-z])|웹|(?<![A-Za-z])web(?![A-Za-z])|프론트|front|백엔드|backend|플랫폼|platform|보안|security|인프라|infra|devops|(?<![A-Za-z])DBA(?![A-Za-z])|자동화|automation|(?<![A-Za-z])QA(?![A-Za-z])|앱\s*개발|iOS|안드로이드|android',re.I)
GENERAL_BOARDS={'incruit','jobkorea','saramin','wanted','jumpit','indeed','linkedin','rocketpunch','email_alerts'}
GAME_CONTEXT=re.compile(r'게임\s*(?:개발|프로그래|클라이언트|서버|엔진|회사|스튜디오|퍼블리|타이틀|프로젝트|콘텐츠|컨텐츠)|언리얼|unreal\s*engine|유니티|unity\s*(?:engine|엔진)|game\s*(?:development|studio|engine|programm)|MMORPG|RPG',re.I)
FILTER_CHIPS=re.compile(r'(?:신입|경력[ \t]*무관|경력)(?:(?:[ \t]*[·ㆍ/,|][ \t]*|[ \t]+)(?:신입|경력[ \t]*무관|경력)){2,}')


# Korean game postings often name the role by the bare noun: "클라이언트",
# "서버", "(클라이언트/서버)", "게임 클라이언트 모집". On their own (no art,
# planning, sales or operations word) these mean client/server programming.
BARE_ROLE=re.compile(r'(?<![가-힣A-Za-z])(?:클라이언트|서버)(?![가-힣A-Za-z])')


def bare_programming_role(title):
    title=title or ''
    return bool(BARE_ROLE.search(title)) and not (OTHER_ROLE.search(title) or OTHER_ROLE_V51.search(title))


# Unreal/Unity work outside games: factory digital twins, process or sensor
# simulation, BIM/construction, autonomous driving. Not game development.
NON_GAME_INDUSTRY=re.compile(r'디지털\s*트윈|digital\s*twin|공정\s*시뮬레이션|제조(?:업)?\s*(?:AI|시뮬레이션)|센서\s*시뮬레이션|자율\s*주행|스마트\s*팩토리|(?<![A-Za-z])BIM(?![A-Za-z])|건설|건축',re.I)


def jobkorea_page_title(html):
    """(title, company) from a JobKorea page's <title>. Regular postings read
    "<company> 채용 - <title> | 잡코리아"; headhunting ones read "<kind> : <title>
    | 잡코리아 헤드헌팅", whose layout the list parser split wrongly."""
    m=re.search(r'<title>(.*?)</title>',html or '',re.S|re.I)
    if not m: return None,None
    t=html_lib.unescape(re.sub(r'\s+',' ',m.group(1))).strip()
    hh=re.match(r'(.{1,30}?)\s*:\s*(.+?)\s*\|\s*잡코리아\s*헤드헌팅',t)
    if hh: return hh.group(2).strip(),'헤드헌팅 · '+hh.group(1).strip()
    rg=re.match(r'(.{1,60}?)\s*채용\s*-\s*(.+?)\s*\|\s*잡코리아',t)
    if rg: return rg.group(2).strip(),rg.group(1).strip()
    return None,None


GENERIC_GAME_DEV=re.compile(r'(?:게임|game)\s*(?:개발|development)',re.I)


def explicit_programming(title):
    """Programming named by role (프로그래머/개발자/엔지니어/TA …) or by a specific
    phrase (클라이언트 개발, 서버 개발 …). The generic "게임 개발" alone does not
    count, so "게임 개발 PM" is not taken for a programming job."""
    title=title or ''
    if PROGRAMMER.search(title): return True
    return bool(DEV_PHRASE.search(GENERIC_GAME_DEV.sub(' ',title)))


KNOWN_GAME_COMPANIES=set()


def _company_key(name):
    return re.sub(r'\(주\)|㈜|주식회사|\(유\)|㈔|\s|[·.,]|corp(?:oration)?|inc|co\.?,?\s*ltd','',str(name or ''),flags=re.I).lower()


def register_game_companies(names):
    for n in names:
        k=_company_key(n)
        if len(k)>=2: KNOWN_GAME_COMPANIES.add(k)


def known_game_company(company):
    k=_company_key(company)
    return bool(k) and any(k==x or (len(x)>=3 and (k.startswith(x) or x.startswith(k))) for x in KNOWN_GAME_COMPANIES)


def role_class(title):
    """'core' (target game-programming roles), 'adjacent', or None (not programming)."""
    t=title or ''
    if NONPROG_ENGINEER.search(t) and not STRONG_PROGRAMMING.search(t):
        return None
    if not (PROGRAMMER.search(t) or DEV_PHRASE.search(t) or bare_programming_role(t)):
        return None
    if re.search(r'프로그래머|프로그래밍|programmer',t,re.I) and not ADJACENT_STRONG.search(t):
        return 'core'
    if CORE_SPECIFIC.search(t):
        # "Game AI programmer" is core; "AI platform engineer" is adjacent.
        if ADJACENT.search(t) and not re.search(r'클라이언트|client|게임\s*플레이|gameplay|언리얼|unreal|유니티|unity|C\+\+|C#|엔진|engine(?!er)|그래픽|graphics|렌더|render|게임\s*서버|서버\s*프로그래머|전투|물리|physics|테크니컬|technical\s*artist|AI\s*프로그래머|게임\s*AI|game\s*AI',t,re.I):
            return 'adjacent'
        return 'core'
    if ADJACENT.search(t):
        return 'adjacent'
    return 'core'


def title_experience(title):
    """Explicit experience markers in a posting title outrank page boilerplate."""
    t=(title or '').replace('–','~').replace('—','~').replace('～','~')
    info={'low':None,'high':None,'entry':False,'none':False,'mixed':False,'experienced':False}
    m=re.search(r'(\d{1,2})\s*(?:년)?\s*[~\-]\s*(\d{1,2})\s*년',t)
    if m:
        info['low'],info['high']=int(m[1]),int(m[2])
    else:
        m=re.search(r'(\d{1,2})\s*년\s*(?:차\s*)?(?:이상|↑|\+)|(\d{1,2})\s*\+\s*(?:years?|년)|(\d{1,2})\s*years?\s*(?:or\s*more|\+)',t,re.I)
        if m: info['low']=int(next(g for g in m.groups() if g))
        m2=re.search(r'(\d{1,2})\s*년\s*(?:이하|미만)',t)
        if m2: info['high']=int(m2[1])
    info['none']=bool(re.search(r'경력\s*무관',t))
    info['mixed']=bool(re.search(r'신입\s*[/·ㆍ,&]\s*경력|신입\s*및\s*경력|신입\s*또는\s*경력|경력\s*[/·ㆍ,]\s*신입',t))
    info['entry']=bool(re.search(r'신입|entry[ -]?level|new\s*grad|인턴|intern',t,re.I))
    info['experienced']=bool(re.search(r'\[\s*경력\s*\]|\(\s*경력\s*\)|경력직|^\s*경력\s|(?<![A-Za-z])Sr\.|experienced',t,re.I)) and not (info['entry'] or info['none'])
    return info


def tier_for(role,bucket,program=False):
    if program: return 'review'
    if bucket in ('unknown','experienced_unspecified'): return 'review'
    if role=='adjacent': return 'secondary'
    if bucket=='stretch': return 'stretch'
    return 'primary'


def normalize(text):
    return re.sub(r'\s+',' ',text or '').strip()


def plain(html):
    return BeautifulSoup(str(html or ''),'html.parser').get_text('\n',strip=True)


def value(obj):
    if isinstance(obj,dict):
        return str(obj.get('name',obj.get('value','')))
    return str(obj or '')


def label_value(raw,label):
    lines=[x.strip() for x in raw.splitlines() if x.strip()]
    for i,line in enumerate(lines):
        if line.rstrip(':： ') == label:
            return lines[i+1][:300] if i+1<len(lines) else ''
        match=re.match(r'^'+re.escape(label)+r'\s*[:：]\s*(.+)$',line)
        if match:
            return match[1][:300]
    return ''


def required_section(raw):
    # Preferred requirements cannot become mandatory years of experience.
    text=re.split(r'우대사항|우대\s*요건|우대조건|Preferred Qualifications|Nice to have|Benefits|복리후생',raw,maxsplit=1,flags=re.I)[0]
    return '\n'.join(x for x in text.splitlines() if not re.search(r'우대|preferred|nice.to.have',x,re.I))[:10000]


def _years(text):
    """Return minimum, maximum, evidence. Upper bounds alone have no known minimum."""
    text=text.replace('–','~').replace('—','~').replace('～','~')
    patterns=[
        (r'(\d{1,2})\s*(?:~|-|to)\s*(\d{1,2})\s*(?:년|years?)', 'range'),
        (r'(\d{1,2})\s*년\s*(?:~|-)\s*(\d{1,2})\s*년','range'),
        (r'(\d{1,2})\s*년\s*(이하|미만)','upper'),
        (r'(?:up to|less than)\s*(\d{1,2})\s*years?','upper'),
        (r'(\d{1,2})\s*\+?\s*(?:년|years?)\s*(?:이상|경력|experience|of experience|\+)?','min'),
    ]
    for pat,kind in patterns:
        matches=list(re.finditer(pat,text,re.I))
        # Ignore durations of internships/contracts and graduation dates.
        matches=[m for m in matches if not re.search(r'인턴\s*기간|계약\s*기간|졸업|19\d{2}|20\d{2}',text[max(0,m.start()-12):m.end()])]
        if not matches:
            continue
        if kind=='range':
            m=max(matches,key=lambda m:int(m[1])); low,high=int(m[1]),int(m[2])
            return (low,high,m[0]) if low<=high else (None,None,'conflicting experience range')
        if kind=='upper':
            return None,int(matches[0][1]),matches[0][0]
        m=max(matches,key=lambda m:int(m[1]))
        return int(m[1]),None,m[0]
    return None,None,''


def experience(raw,title,structured=None):
    # Filter chips such as "신입·경력·경력무관" are site navigation, not requirements.
    raw=FILTER_CHIPS.sub(' ',raw or '')
    field=label_value(raw,'경력') or label_value(raw,'Experience') or ''
    required=required_section(raw)
    ti=title_experience(title)
    # Mandatory body years matter even when the header says '신입/경력'.
    context=title+'\n'+field+'\n'+required
    # Only lines that look like experience requirements; no employment duration.
    lines=[x for x in context.splitlines() if re.search(r'경력|experience|years|신입|junior|entry|graduate|\d\s*[~\-]\s*\d\s*년',x,re.I)]
    relevant='\n'.join(lines)
    low,high,evidence=_years(relevant)
    explicit_entry=bool(re.search(r'신입|경력\s*없[어음]|경험\s*없[어음]|무경력|no\s+(?:prior\s+)?(?:work\s+)?experience|entry[ -]?level|new\s*grad(?:uate)?|fresh\s*grad',context,re.I))
    irrelevant=bool(re.search(r'경력\s*무관|경험\s*무관|experience\s*(?:not required|irrelevant)',context,re.I))
    # DO NOT match bare '무관': 학력무관 is not 경력무관.
    if structured:
        code=str(structured.get('code',''))
        if code in ('0','1','3'):
            irrelevant=irrelevant or code=='0'
            explicit_entry=explicit_entry or code in ('1','3')
        if low is None and code=='2':
            try:
                low=int(structured['min'])
                high=int(structured['max']) if structured.get('max') not in (None,'') else None
                evidence=f'API 경력 최소 {low}년 / 최대 {high}'
            except (KeyError,TypeError,ValueError):
                pass
    # Explicit years in the title (e.g. "(5년 이상)", "(3년 이상)") outrank body text.
    if ti['low'] is not None:
        low,high,evidence=ti['low'],ti['high'],'제목 경력 표기'
    elif ti['high'] is not None and low is None:
        high,evidence=ti['high'],'제목 경력 상한 표기'
    explicit_entry=explicit_entry or ti['entry'] or ti['mixed']
    irrelevant=irrelevant or ti['none']
    out={'min_years':low,'max_years':high,'experience_evidence':evidence}
    if ti['experienced'] and low is None and not re.search(r'신입|무관|no\s+experience|entry',field,re.I):
        return dict(out,experience_bucket='experienced_unspecified',experience='경력직 표기 · 연차 확인 필요',eligible=True)
    if low is not None and low>3:
        title_says_entry=ti['entry'] or ti['none'] or ti['mixed']
        if (explicit_entry or irrelevant) and (ti['low'] is None or title_says_entry):
            return dict(out,experience_bucket='unknown',experience='신입 표시와 경력 필수요건 충돌 · 확인 필요',eligible=True)
        return dict(out,experience_bucket='excluded',experience=f'경력 {low}년 이상 필수',eligible=False)
    if low is not None and 1<=low<=3:
        # A mixed intake may explicitly offer a new-graduate path.
        if explicit_entry and (ti['mixed'] or re.search(r'신입\s*[/·ㆍ,및]\s*경력|신입\s*및\s*경력|신입\s*또는\s*경력',title+' '+field)):
            return dict(out,experience_bucket='mixed',experience='신입/경력 병행 · 개별 직무 조건 확인',eligible=True)
        if explicit_entry and '신입' in title and not field:
            return dict(out,experience_bucket='unknown',experience='신입 제목과 경력 조건 충돌 · 확인 필요',eligible=True)
        return dict(out,experience_bucket='stretch',experience=f'경력 {low}년'+(f'~{high}년' if high is not None else ' 이상')+' 요구 · 도전 지원',eligible=True)
    if irrelevant:
        return dict(out,experience_bucket='no_experience_requirement',experience='경력무관',eligible=True)
    if explicit_entry or low==0:
        return dict(out,experience_bucket='entry',experience='신입 / 경력 0년 지원 경로',eligible=True)
    if re.search(r'\bjunior\b|주니어',title,re.I):
        return dict(out,experience_bucket='unknown',experience='주니어 · 최소 경력 별도 확인',eligible=True)
    return dict(out,experience_bucket='unknown',experience='경력 최소요건 확인 필요',eligible=True)


def graduate_eligibility(raw,is_intern):
    scope=required_section(raw)
    graduates=bool(re.search(r'기\s*졸업자|졸업생|졸업자\s*(?:및|또는|도|,|/|포함)|graduates\s*(?:welcome|eligible)',scope,re.I))
    student_only=bool(re.search(r'재학생\s*만|재학생에\s*한함|재학\s*중인\s*(?:학부생|대학생)|학부\s*재학생\s*대상|대학\s*재학생\s*대상|휴학생에\s*한함|current students only',scope,re.I))
    if student_only and not graduates:
        return '재학생 전용 · 기졸업자 부적합',False
    if graduates:
        return '기졸업자 포함 문구 확인 · 기타 조건은 원문 확인',True
    if is_intern:
        return '인턴 졸업자 자격 확인 필요 (졸업예정만으로 기졸업 자격 확정 불가)',True
    return '재학생 전용 제한 미발견 · 학위/비자 등은 원문 확인',True


def _date_match(m):
    try:
        return date(int(m[1]),int(m[2]),int(m[3])).isoformat()
    except ValueError:
        return None


def iso_deadline(text):
    if not text:
        return None,None
    text=str(text).strip()
    if re.fullmatch(r'20\d{2}-\d{2}-\d{2}',text):
        try: return date.fromisoformat(text).isoformat(),None
        except ValueError: return None,None
    try:
        stamp=datetime.fromisoformat(text.replace('Z','+00:00'))
        if stamp.tzinfo is not None:
            kst=stamp.astimezone(TZ)
            return kst.date().isoformat(),kst.isoformat()
        # Timezone missing: retain date only; do not invent an exact instant.
        return stamp.date().isoformat(),None
    except ValueError:
        return None,None


def deadline(raw,structured=None):
    """Use a labelled full-year end date or a JobPosting's validThrough only."""
    d=None; exact=None; evidence='마감일 미확인'; until=False
    # A close-type override is stronger than placeholder expiration timestamps.
    if structured and structured.get('_trusted_adapter')=='saramin_api':
        kind=str(structured.get('close-type',{}).get('code',''))
        if kind in ('2','3','4'):
            return {'deadline':None,'deadline_at':None,'deadline_basis':'API 상시/채용시 · placeholder 날짜 무시','until_filled':True}
        if kind=='1':
            d,exact=iso_deadline(structured.get('expiration-date'))
            if d is None:
                try:
                    stamp=datetime.fromtimestamp(int(structured['expiration-timestamp']),TZ)
                    d,exact=stamp.date().isoformat(),stamp.isoformat()
                except (KeyError,TypeError,ValueError,OverflowError,OSError):
                    pass
            evidence='사람인 API 접수 마감일 (close-type=1)'
    else:
        # A bare "마감" counts only when a full date follows it directly
        # (Incruit: "마감 2027.01.03 (일) 23:59"), never "조기 마감"/"채용시 마감".
        labelled=re.search(r'(?:접수\s*마감일|지원\s*마감일|마감일|접수\s*마감|지원\s*마감|Application Deadline|(?<![가-힣])마감(?=\s*[:：]?\s*20\d{2}))\s*[:：]?\s*('+FULLDATE+r')',raw,re.I)
        if labelled:
            # Inner full-date capture begins at group 2.
            d=_date_match((None,labelled[2],labelled[3],labelled[4]))
            suffix=raw[labelled.end():labelled.end()+35]
            # "17:00" or JobKorea's "11시 00분" / "18시".
            tm=re.match(r'\s*(?:\([^)]{1,4}\))?\s*(?:(\d{1,2}):(\d{2})|(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?)',suffix)
            hh=mm=None
            if tm:
                hh=int(tm[1] or tm[3]); mm=int(tm[2] or tm[4] or 0)
            if tm and d and hh<24 and mm<60:
                exact=datetime.fromisoformat(d+f'T{hh:02}:{mm:02}:00').replace(tzinfo=TZ).isoformat()
                evidence='공고 마감일/시각 문구 · 한국 공고의 현지시각(KST)'
            else:
                evidence='공고의 명시적 마감일 · 시각 미확인'
        if not d:
            period=re.search(r'(?:접수\s*기간|모집\s*기간|지원\s*기간|Application period)\s*[:：]?([^\n]{0,250}(?:\n[^\n]{0,150})?)',raw,re.I)
            if period:
                dates=list(DATE_RE.finditer(period[1]))
                if len(dates)>=2 and re.search(r'~|～|–|부터| to ',period[1]):
                    d=_date_match(dates[1]); evidence='공고 지원기간 종료일 · 시각 미확인'
        until=bool(re.search(r'(?:마감일|접수\s*기간)?\s*[:：]?\s*(?:채용\s*시\s*마감|상시\s*채용|until filled|open until filled)',raw,re.I))
        if not d and not until and structured and structured.get('@type')=='JobPosting':
            d,exact=iso_deadline(structured.get('validThrough'))
            if d: evidence='공고 JobPosting.validThrough'
    return {'deadline':d,'deadline_at':exact,'deadline_basis':evidence,'until_filled':until}


def extract_posting(html):
    soup=BeautifulSoup(html,'html.parser')
    structured=None
    def walk(x):
        if isinstance(x,list):
            for y in x: yield from walk(y)
        if isinstance(x,dict):
            if x.get('@type')=='JobPosting' or ('JobPosting' in x.get('@type',[]) if isinstance(x.get('@type'),list) else False):
                yield x
            if '@graph' in x: yield from walk(x['@graph'])
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            structured=next(walk(json.loads(s.string or s.get_text())),None)
            if structured: break
        except (ValueError,TypeError):
            pass
    for bad in soup(['script','style','nav','footer','aside','header']):
        bad.decompose()
    scope=soup.select_one('[itemtype="https://schema.org/JobPosting"]') or soup.select_one('main') or soup
    raw=scope.get_text('\n',strip=True)
    raw=re.split(r'본\s*채용정보는|기업뉴스|추천\s*채용정보|함께\s*본\s*공고',raw,maxsplit=1)[0]
    h=scope.find('h1')
    title=h.get_text(' ',strip=True) if h else ''
    if structured:
        title=plain(structured.get('title','')) or title
        raw+='\n'+plain(structured.get('description',''))
    return raw[:30000],title,structured


# A removed GameJob posting answers with a tiny page whose only content is a
# script alert: "존재하지 않는 공고이거나 게재중이지 않는 공고입니다." The text
# extractor drops scripts, so this is matched on the raw page.
GONE_PAGE=re.compile(r'존재하지\s*않는\s*공고|게재\s*중이지\s*않는\s*공고')


# JobKorea states "마감일 상시채용" on the page while its JobPosting data carries a
# placeholder validThrough about a year out; that date is not a deadline.
ROLLING_ON_PAGE=re.compile(r'마감일\s*(?:상시\s*채용|채용\s*시\s*마감)')


CLOSED_NOTICE=re.compile(r'채용이\s*마감|접수가\s*종료|모집이\s*종료|마감\s*되었습니다|no longer accepting applications|position has been filled',re.I)
# Whole-page banners a job board puts on a closed posting (JobKorea/GameJob:
# "… 마감되었습니다. 시작일 … 마감일 …" outside the posting's main section). Incruit shows
# "스크랩 마감된 공고 / 본 채용정보는 마감 되었습니다" beside the title, and
# extract_posting() deliberately cuts the text at "본 채용정보는", so these are
# looked for in the full page text instead.
CLOSED_BANNER=re.compile(r'본\s*채용정보는\s*마감\s*되었습니다|스크랩\s*마감된\s*공고|마감\s*되었습니다\.?\s*시작일')


def posting_explicitly_closed(html):
    raw,_,_=extract_posting(html)
    if CLOSED_NOTICE.search(raw[:3500]):
        return True
    page=re.sub(r'\s+',' ',BeautifulSoup(html,'html.parser').get_text(' '))
    return bool(CLOSED_BANNER.search(page))


# A list row's text mistaken for a company ("DevOps 엔지니어 채용공고 스크랩
# 경력3년↑ 학력무관 …") counts as no company, so the posting page fills it.
POSTING_TEXT_AS_COMPANY=re.compile(r'채용공고|스크랩|학력무관|경력\s*\d+\s*년|^.{41,}$')


def page_company(html):
    """Employer name from a GameJob detail page's company box
    ("기업정보 상세보기 (주)웹젠 연봉정보"), for postings whose list row had none."""
    page=re.sub(r'\s+',' ',BeautifulSoup(html,'html.parser').get_text(' '))
    m=re.search(r'기업정보\s*상세보기\s*(.{2,40}?)\s*연봉정보',page)
    return normalize(m[1]) if m else None


def analyze(lead:Lead,html:str|None,asof:date):
    api=lead.metadata if lead.metadata.get('_trusted_adapter')=='saramin_api' else None
    gh=lead.metadata.get('record') if lead.metadata.get('_trusted_adapter')=='greenhouse_public_api' else None
    if gh is not None:
        # Full official public API content is not a search snippet. Updated_at is
        # deliberately NOT used as an application deadline.
        structured_job={'@context':'https://schema.org','@type':'JobPosting',
            'title':gh.get('title',lead.title),'description':html_lib.unescape(gh.get('content','')),
            'hiringOrganization':{'name':lead.company}}
        if gh.get('application_deadline'):
            structured_job['validThrough']=gh['application_deadline']
        location=gh.get('location',{}).get('name','')
        html='<main><h1>'+html_lib.escape(str(structured_job['title']))+'</h1><p>근무지역<br>'+html_lib.escape(str(location))+'</p>'+structured_job['description']+'</main><script type="application/ld+json">'+json.dumps(structured_job,ensure_ascii=False).replace('</',r'<\/')+'</script>'
    lv=lead.metadata.get('record') if lead.metadata.get('_trusted_adapter')=='lever_public_api' else None
    if lv is not None:
        cats=lv.get('categories') or {}
        parts=[html_lib.escape(str(lv.get('descriptionPlain') or ''))]
        for block in lv.get('lists') or []:
            if isinstance(block,dict):
                parts.append('<h2>'+html_lib.escape(str(block.get('text','')))+'</h2>'+str(block.get('content','')))
        parts.append(html_lib.escape(str(lv.get('additionalPlain') or '')))
        html=('<main><h1>'+html_lib.escape(str(lv.get('text',lead.title)))+'</h1><p>근무지역<br>'+html_lib.escape(str(cats.get('location','')))+
              '</p><p>고용형태<br>'+html_lib.escape(str(cats.get('commitment','')))+'</p><p>직무<br>'+html_lib.escape(str(cats.get('team','')))+'</p>'+'\n'.join(parts)+'</main>')
    listed=lead.metadata.get('_trusted_adapter')=='official_list_api'
    if listed:
        html='<main><h1>'+html_lib.escape(lead.title)+'</h1><p>공식 채용 목록 · '+html_lib.escape(lead.company)+'</p><p>상세 자격요건은 원문 공고에서 확인</p></main>'
    email_alert=lead.metadata.get('_trusted_adapter')=='email_alert'
    if email_alert:
        html=('<main><h1>'+html_lib.escape(lead.title)+'</h1><p>채용 알림 메일 · '+html_lib.escape(lead.company)+
              '</p><p>메일에 담긴 제목·회사·링크만 확인. 경력·마감일·자격요건은 원문 공고에서 확인</p></main>')
    capture=lead.metadata.get('_trusted_adapter')=='owner_capture'
    if capture:
        # The job card the owner captured on a careers page that opens only in a
        # browser: title, company, 신입/경력 and the application period.
        end=lead.metadata.get('capture_deadline')
        card=re.sub(r'\d{4}[./-]\s*\d{1,2}[./-]\s*\d{1,2}\s*~\s*\d{4}[./-]\s*\d{1,2}[./-]\s*\d{1,2}','',str(lead.metadata.get('capture_text') or ''))
        html=('<main><h1>'+html_lib.escape(lead.title)+'</h1><p>직접 연 채용 페이지의 공고 카드 · '+html_lib.escape(lead.company)+'</p><p>'+
              html_lib.escape(card)+'</p>'+('<p>마감일 '+html_lib.escape(end.replace('-','.'))+'</p>' if end else '')+'</main>')
    structured=None
    title=lead.title
    company=lead.company
    if api:
        if str(api.get('active','1'))!='1':
            return None,'closed'
        pos=api.get('position',{})
        raw='\n'.join([title,'경력',value(pos.get('experience-level')),
            '근무지역',value(pos.get('location')),'고용형태',value(pos.get('job-type')),
            '업종',value(pos.get('industry')),'학력',value(pos.get('required-education-level')),
            '직무',value(pos.get('job-code'))])
        structured=api
    else:
        if not html:
            return None,'unreadable'
        if len(html)<5000 and GONE_PAGE.search(html):
            return None,'closed'
        raw,actual_title,structured=extract_posting(html)
        hints=lead.metadata.get('_list_hints') or {}
        if hints:
            labels={'career':'경력','category':'직무','employment':'고용형태','deadline':'마감일','location':'근무지역'}
            prefix='\n'.join(f'{labels[k]}\n{normalize(str(v))}' for k,v in hints.items() if k in labels and v)
            raw=prefix+'\n'+raw
        if actual_title and (PROGRAMMER.search(actual_title) or PROGRAM.search(actual_title)):
            title=actual_title[:180]
        # JobKorea's own page title is authoritative (the list splits headhunting
        # rows into the wrong title/company).
        if 'jobkorea.co.kr' in (lead.url or ''):
            jt,jc=jobkorea_page_title(html)
            if jt:
                title=jt[:180]
                if jc and (jc.startswith('헤드헌팅') or company=='회사 원문 확인'): company=jc
        if len(raw)<40:
            return None,'unreadable'
        if posting_explicitly_closed(html):
            return None,'closed'
        if structured:
            org=structured.get('hiringOrganization',{})
            if isinstance(org,dict) and org.get('name'):
                company=plain(org['name'])
        if company=='회사 원문 확인' or POSTING_TEXT_AS_COMPANY.search(company or ''):
            company=page_company(html) or company
    if TRAINING.search(title): return None,'training_not_job'
    if NON_GAME_INDUSTRY.search(title): return None,'not_game_development'
    if SENIOR.search(title): return None,'senior_title'
    has_programmer=bool(PROGRAMMER.search(title) or DEV_PHRASE.search(title) or bare_programming_role(title))
    # Unreal artist/QA != Unreal programmer. Include QA automation only as secondary.
    if (OTHER_ROLE.search(title) or OTHER_ROLE_V51.search(title)) and not explicit_programming(title):
        return None,'non_programming_role'
    category=(lead.metadata.get('_list_hints') or {}).get('category','')
    if category and re.search(r'기획|그래픽|아트|사운드|(?<![A-Za-z])QA(?![A-Za-z])|사업|마케팅|경영|재무|회계|인사|지원|매니지먼트|운영',category) and not STRONG_PROGRAMMING.search(title):
        return None,'non_programming_role'
    role=role_class(title)
    program=bool(PROGRAM.search(title)) and not has_programmer
    if has_programmer and role is None:
        return None,'non_programming_role'
    if not has_programmer and not program:
        return None,'role_unclear_or_not_programming'
    general_board=lead.source in GENERAL_BOARDS
    labels=' '.join(label_value(raw,x) for x in ('업종','산업','직종','모집분야','직무','회사소개'))
    if lead.metadata.get('_game_company_source'):
        # A curated list of game studios' own postings (job-board company pages):
        # the employer is a game company by construction.
        pass
    elif program:
        # A generic internship/공채 on a general job board needs game evidence in
        # the title, company or labelled fields; page navigation does not count.
        if (general_board or lead.metadata.get('_require_game_evidence')) and not (GAME.search(title+' '+company+' '+labels) or known_game_company(company)):
            return None,'not_game_development'
    elif general_board:
        if not (GAME.search(title+' '+company+' '+labels) or known_game_company(company) or GAME_CONTEXT.search(raw[:6000])):
            return None,'not_game_development'
    elif not GAME.search(title+'\n'+raw[:2500]) and lead.metadata.get('_source_class') not in ('official_careers','official_program'):
        return None,'not_game_development'
    xp=experience(raw,title,api.get('position',{}).get('experience-level') if api else None)
    if not xp['eligible']: return None,'experience_over_3'
    employment=label_value(raw,'고용형태') or value(structured.get('employmentType')) if structured else label_value(raw,'고용형태')
    is_intern=bool(re.search(r'인턴|intern',title+' '+employment,re.I))
    grad,eligible=graduate_eligibility(raw,is_intern)
    if not eligible: return None,'students_only'
    close=deadline(raw,structured)
    if close['deadline_basis']=='공고 JobPosting.validThrough' and html and ROLLING_ON_PAGE.search(re.sub(r'\s+',' ',BeautifulSoup(html,'html.parser').get_text(' '))):
        close={'deadline':None,'deadline_at':None,'deadline_basis':'공고 원문: 상시채용/채용시 마감 · JobPosting 날짜는 자리표시값','until_filled':True}
    if lead.metadata.get('_discovery_kind')=='dated_program_page' and not close['deadline']:
        return None,'program_dates_unconfirmed'
    if close['deadline'] and close['deadline']<asof.isoformat():
        return None,'expired'
    location=label_value(raw,'근무지역') or label_value(raw,'근무지')
    if not location and structured and structured.get('jobLocation'):
        loc=structured['jobLocation']; loc=loc[0] if isinstance(loc,list) and loc else loc
        if isinstance(loc,dict):
            address=loc.get('address',{})
            location=' '.join(str(address.get(k,'')) for k in ('addressCountry','addressRegion','addressLocality')) if isinstance(address,dict) else str(address)
    if re.search(r'미국|일본|싱가포르|베트남|United States|Japan',location or '',re.I) and not re.search(r'한국|서울|경기|원격|remote',location or '',re.I):
        return None,'outside_target_country'
    role_text=title+' '+raw[:2500]
    bucket=xp['experience_bucket']
    if program:
        fit='모집 프로그램 · 프로그래밍 직무 및 졸업자 자격 확인'; score=30
    elif role=='adjacent':
        fit='인접 기술 분야 · 데이터/웹/플랫폼/보안/QA자동화 등'; score=50
    elif re.search(r'테크니컬\s*아티스트|technical\s*artist|(?<![A-Za-z])TA(?![A-Za-z])',title,re.I):
        fit='테크니컬 아티스트'; score=70
    elif TECH.search(title) or (TECH.search(role_text) and not re.search(r'Unity|유니티|C#',title,re.I)):
        fit='C++ / Unreal / 게임플레이 우선'; score=90
    elif re.search(r'Unity|유니티|C#|HTML5|Cocos|서버|server|backend|게임\s*툴|tools programmer',title,re.I):
        fit='Unity/C#/서버/툴 · 게임 프로그래밍'; score=80
    else:
        fit='게임 클라이언트/엔진/프로그래밍 · 스택 확인'; score=75
    tier=tier_for(role,bucket,program)
    if tier=='review': score=min(score,60)
    elif tier=='stretch': score=min(score,80)
    # General API metadata may omit the actual detailed required qualifications.
    verification='official_public_api' if (gh is not None or lv is not None) else 'official_list_metadata' if listed else 'email_alert_metadata' if email_alert else 'owner_capture_metadata' if capture else 'authorized_api_metadata' if api else 'direct_page_parsed'
    note=('API 요약 필드만 확인. 상세 지원조건/포트폴리오/졸업자 제한은 원문 검토.' if api else
          '공식 채용 목록의 제목·경력구분·직무·마감일만 확인. 상세 자격요건은 원문 검토.' if listed else
          '채용 알림 메일의 제목·회사·링크만 확인(이 사이트는 자동 확인 불가). 경력·마감일·자격요건은 원문 공고에서 확인.' if email_alert else
          '직접 연 채용 페이지의 공고 카드(제목·회사·경력 구분·접수기간)만 확인(이 사이트는 자동 확인 불가). 자격요건은 원문 공고에서 확인.' if capture else
          '자동 규칙 분류. 학위/비자/졸업연도 등 최종 자격은 원문 검토.')
    job=dict(title=normalize(title)[:180],company=normalize(company)[:90],url=lead.url,
        source=lead.source,location=normalize(location) or '근무지 확인 필요',
        employment=normalize(employment) or ('인턴 · 전환 여부 확인' if is_intern else '고용형태 확인 필요'),
        graduate_eligibility=grad,fit=fit,tier=tier,score=score,
        type='program' if program else 'internship' if is_intern else 'job',
        verification=verification,notice=note,**close,**{k:v for k,v in xp.items() if k!='eligible'})
    if gh is not None:
        job['public_api_board']=lead.metadata['board_token']
        job['public_api_job_id']=str(gh.get('id',''))
    return job,'matched'


def classify(lead,html,asof):
    return analyze(lead,html,asof)[0]
