# V5 changes (2026-12-09)

Why: the V4 health report showed only 7 of 86 sources returning postings, and the
entry feed mixed QA/data/sound/IT roles with a "5년 이상" posting while real 신입
client/server programmer posts sat in the secondary or review feeds.

## Classification (src/classifier.py, CLASSIFIER_VERSION = 5)
- Feeds are decided by experience first: target programming roles that are 신입 /
  경력무관 / 0년 / graduate-eligible internships go to `entry.ics`, whatever the stack
  (Unreal, Unity, C++, C#, server, AI, engine, graphics, tools, technical artist).
- Title markers outrank page text: `(5년 이상)`, `(3년 이상)`, `[경력]`, `Sr.`, `신입`,
  `경력무관`. Site filter chips such as `신입·경력·경력무관` are ignored.
- "Engineer" titles that are not software work for games are excluded (sound, voice,
  recording, QA test, IT helpdesk, security policy). Business, PR, operations,
  localisation, planning, art and HR internships are excluded.
- Adjacent technical roles (data, web/platform, security, QA automation, ML) go to
  `secondary.ics`.
- Generic internship/공채 programmes from general job boards need game evidence in
  the title, the company (known game company list) or labelled fields.
- On first run, stored records are re-checked against the new rules; clearly
  out-of-scope titles leave the feeds immediately (`rejected` reason
  `reclassified_v5`) and the rest are queued for a fresh detail check.
- A detail page that is read successfully and judged out of scope is now removed
  from the feeds instead of lingering as stale for up to 30 days.

## Sources (src/collector.py, config.yaml)
- GameJob: server-rendered list pages filtered to programming duties (client,
  mobile, game AI) and to 신입/경력무관 or 1–3 years, plus the newest-all list.
- JobKorea: server-rendered keyword search pages (robots.txt allows `/Search/`).
- Incruit: game-programming keywords instead of the single word "게임".
- Smilegate: the careers page's own public list JSON (all postings in one request,
  robots.txt `Allow: /`); detail pages are still fetched before publishing.
- GreetingHR career sites (e.g. Kakao Games, 111percent): openings embedded in
  `__NEXT_DATA__` without a URL field are now turned into `/ko/o/<id>` links.
- Operator-declared `link_templates` support job cards that use data attributes
  instead of links.
- Health rows now include `links_seen` and distinguish `no_relevant_openings`
  (posting links read, none relevant) from `no_extractable_links` (nothing read).

## Legal routes for sites that block automated reading (second V5 commit)
| Employer / board | Problem in V4 | Route in V5 |
| --- | --- | --- |
| Krafton group | recruit.krafton.com refused the runner (403) | Its own careers pages embed official Greenhouse boards; read through the documented public Greenhouse Job Board API: krafton, bluehole, pubgcorporation, loonshotgames, omnicraftlabs, risingwings, olivetreegames (plus 5minlab) |
| NEOWIZ (ROUND8, NOUGH Studio) | careers page rendered nothing | Official Lever site `neowiz`, read through Lever's documented public Postings API |
| Netmarble group | robots.txt answered 401 and V4 treated that as a block | RFC 9309: a 4xx robots.txt means "no rules". The careers page's own public list JSON (no login) is read; detail pages are script-only, so the list record is published with a "check the original" note and closed when it leaves the list |
| Nexon, Nexon Games, Neople, NC, XL Games | robots.txt disallows (Nexon, XL Games); protected request (NC); runner refused (Neople) | Their own sites are still not read. They also advertise on JobKorea and GameJob, so company-name searches on JobKorea were added; GameJob's programming lists already include them when they post there. The Saramin API (free key) adds more |
| Devcat | runner refused (403) | Postings appear on GameJob/JobKorea (e.g. 마비노기 모바일 programmer roles) |
| Indeed, LinkedIn | no public job-search API; terms forbid scraping | Not read. Korean postings on them are syndicated from the boards above. A LinkedIn or Indeed job-alert email is the legal manual channel |
| Saramin, Naver | disabled | Unchanged: add the free API keys as repository secrets to enable |

## Schedule (.github/workflows/update-live-calendar.yml)
- Six cron slots a day instead of three; the feed commit rebases if main moved;
  each run re-enables its own schedule through the GitHub API.

# V5.1 changes (2026-12-09)

Why: every one of the 160 calendar events was checked against its original posting.
Deadlines and closed postings were right, but 44 closed Incruit postings showed as
open, open postings without a deadline sat on past dates, the same job appeared up to
three times, and some art internships and company names were wrong.

| Problem found | Fix | Where |
| --- | --- | --- |
| 44 closed Incruit postings shown open | Detect Incruit's "마감된 공고 / 본 채용정보는 마감 되었습니다" banner in the full page (the posting text is cut at "본 채용정보는") and "마감 되었습니다" with a space | `classifier.posting_explicitly_closed` |
| Open postings with no deadline stuck on their first review date, often weeks in the past | Move them to the next weekly review date on or after today; no alarm on these weekly dates; closed postings keep their dates | `calendar_feed.review_day` |
| Same job listed on 2–3 boards, or re-posted under a new URL (one agency ad 19 times) | Merge by company + normalized title (titles of 12+ characters only); the open, dated copy with a stated closing time wins; other links go in the event notes | `monitor.merge_duplicates` |
| Animation, 2D/3D character, game-art-AI internships, stylist/creator/UX research titles | Excluded unless the title also names programming work | `classifier.OTHER_ROLE_V51` |
| "회사 원문 확인" instead of the company | Read the company from GameJob's company box | `classifier.page_company` |
| Closing times dropped ("11시 00분", Incruit "마감 2027.01.03 (일) 23:59") | Parsed into an exact time; the event shows at that time | `classifier.deadline` |
| JobKorea "마감일 상시채용" posting shown with a fake deadline a year out (its JobPosting data carries a placeholder validThrough) | The page's own "상시채용/채용시 마감" wins over validThrough | `classifier.ROLLING_ON_PAGE` |
| Same short title at the same company (e.g. "[부산] 게임 서버 프로그래머") not merged | Exact company match merges any title of 4+ characters; similar names still need 12+ | `monitor.merge_duplicates` |

`CLASSIFIER_VERSION` is 6, so the first V5.1 run re-applies the title rules to stored
postings and queues all of them for a fresh detail check.
