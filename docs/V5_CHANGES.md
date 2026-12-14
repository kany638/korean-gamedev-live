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

# V5.2 changes (2026-12-09)

Why: GameJob's own programming lists (신입/경력무관 and 1~3년) were read page by page
and compared with everything the scanner had seen. Of 200 postings, 20 whose titles
fit the rule had never been seen. In the same check, 164 found postings were waiting
for a detail check, most of them copies of the same JobKorea posting.

| Problem found | Fix | Where |
| --- | --- | --- |
| Only the first 40 postings of each GameJob list were read (16 of the 20 misses were on page 2+) | Pages 2+ are read through the list's own form endpoint (allowlisted, robots.txt checked) | `collector.gamejob_more_pages`, `transport.form_post` |
| GameJob server (16) and engine (18) categories, and game AI for 1~3년, not watched | One list per experience band covering categories 1, 2, 3, 16, 18; platform development (12) for the secondary feed | `config.yaml` |
| TA, "게임 개발 풀스택", "게임 콘텐츠 AI 응용 개발" titles dropped before any check; GameJob list titles cut at 35 bytes | Wider list title filter; full GameJob title read from the row's click handler | `collector.TITLE_HINT`, `collector.gamejob_full_title` |
| JobKorea search tracking (listno, stext, traceId …) made one posting look new on every search page: the same posting sat in the queue up to 10 times and appeared twice on the calendar | One URL per JobKorea posting; stored copies merged once (127 collapsed) and re-checked | `collector.jobkorea_canonical`, `monitor.rekey_jobkorea` |
| The per-run detail budget went to postings that the title alone rules out (Sr., 7년 이상, 강사, 아티스트), and to re-checking rejected postings twice a day | Title-only rejections are recorded without a fetch; page-based rejections are retried after 72 h (fetch failures after 4 h); budget 140 → 180 details | `monitor.title_out_of_scope`, `monitor.retry_after_hours` |
| A removed GameJob posting ("존재하지 않는 공고…" script alert) stayed on the calendar as "재확인" | Treated as closed | `classifier.GONE_PAGE` |
| Netmarble's security job appeared twice ("[넷마블] 게임보안 개발자 모집" vs "게임 보안 개발자 모집") | A leading bracket that repeats the company is ignored when merging | `monitor._title_key` |
| Closed GameJob postings kept "회사 원문 확인" | Each gets one look at its page to read the employer; its closing date is not reset | `monitor.choose_queue`, `monitor.scan` |
| A job removed from a Greenhouse board (e.g. Bluehole "서버 개발자 - Project V") stayed open: the not-found code was never matched | Greenhouse boards count as complete lists, so a job missing from a board that was read is closed; the API's 404 also counts as not found | `monitor.scan` |
| "게임 개발 PM" was taken for a programming job because of the generic phrase "게임 개발" | A non-programming role word wins unless programming is named explicitly (프로그래밍, 개발자, 클라이언트 개발 …); `CLASSIFIER_VERSION` 7 re-applies the title rules | `classifier.explicit_programming` |
| Postings titled with the bare role noun ("클라이언트", "서버", "(클라이언트/서버)", "게임 클라이언트 모집"; e.g. KOG, 피닉스다트, 이스트게임즈 산업기능요원) were rejected as "role unclear" | A bare client/server noun with no art, planning, sales or operations word counts as a programming role; on a rule change, earlier classifier rejections get a fresh look; `CLASSIFIER_VERSION` 8 | `classifier.bare_programming_role`, `monitor.reclassify_stored` |
| A scan that ran 2–3 h after the previous one checked nothing (4 h re-check wait) and the site called it "degraded" | Open postings are re-checked after 3 h; a run with nothing due is reported as `nothing_due`, not as a failure | `monitor.choose_queue`, `site/dashboard.js` |

## V5.2 follow-up: the remaining limits (2026-12-10)

| Limit | What was found | Fix |
| --- | --- | --- |
| XL Games, Neptune and others reported as blocked by robots.txt | Python's robots parser (3.12 in CI) applies the first matching rule, so "Disallow: / … Allow: /app/jobnotice/" blocked XL Games' job pages; robots.txt redirects (www → bare domain, renamed company domains) were never followed; a robots.txt that is really a web page (Gravity) was read as "stay out" | robots.txt evaluated per RFC 9309 (own group, longest match, Allow wins ties, `*`/`$`); up to five HTTPS redirects followed; a page without rule lines means no rules; server errors still keep a site closed (`transport.Robots`) |
| Actoz posting stuck as "재확인" | Actoz answers removed postings with HTTP 500, which never counted as removed | A posting not verified for 3+ days whose page now returns a server error is closed (`monitor.scan`) |
| KOG listed twice | The same opening linked as `/recruit/apply?uid=N` and `/recruit/notice/N`; titles carried list metadata ("… 인턴직 \| 상시채용중") | One URL per opening (stored copies merged once, `url_scheme` 3); list metadata stripped from titles (`collector.kog_canonical`, `collector.TITLE_TAIL`) |
| JobKorea headhunting ad shown as a programming job | The list split "중견 게임사 신규 플젝 시니어부터 리더급까지" into the company field, so the senior rule never saw it | JobKorea's own page title decides title and company (`classifier.jobkorea_page_title`); the stored record removed |
| Factory digital-twin / sensor-simulation Unreal jobs | Passed as game work because they mention Unreal | Excluded as `not_game_development` (`classifier.NON_GAME_INDUSTRY`); `CLASSIFIER_VERSION` 9 |
| Three closed GameJob postings without a company | GameJob deleted the pages before their company was read | Filled from the pages saved on 2026-12-09; GameJob rows now take the company from the row's click handler (`collector.gamejob_company`) |
| NC | The list is filled by a POST that refuses requests without a browser session | Left as is: the renderer does not POST or keep cookies by design; NC postings arrive through job boards |
| Nexon | careers.nexon.com shows a bot security check | Left as is (no bypass); Nexon postings arrive through job boards |
| Saramin | Needs a free API key | `saramin.enabled: true`; used as soon as the repository secret `SARAMIN_ACCESS_KEY` exists |
| Nexon, NC, Neople, Gravity, Devcat and others only reached through keyword hits on job boards | Their own sites cannot be read automatically (bot checks, session-only list), but JobKorea and GameJob each list every current posting per company (넥슨코리아 39, 엔씨 36, 컴투스 80 … on JobKorea); robots.txt allows those pages | New sources `jobkorea_companies` (11 studios, all pages) and `gamejob_companies` (10 studios, newest page); JobKorea card titles read from their title element |
| Company-page postings from Nexon, Gravity, Webzen, Com2uS rejected as "not game development"; NC's one programming job listed twice ("NC" on JobKorea, "엔씨" on Incruit) | The company-page sources skipped the known-game-company step; Latin and Hangul company names were not matched | `game_companies_only` sources count as game companies; Latin/Hangul aliases (NC/엔씨/엔씨소프트, NEXON/넥슨 …) used when merging; `CLASSIFIER_VERSION` 10 re-checks the wrong rejections |
| A GameJob company-page row taken as the company name ("DevOps 엔지니어 채용공고 스크랩 …"); "시스템 엔지니어" infrastructure roles in the entry feed | GameJob company pages put the posting in the row's first cell; "시스템/네트워크 엔지니어" was not an adjacent-role word | Posting-like row text is not used as a company (the posting page's company box is used); system/network engineers are adjacent roles (secondary feed); `CLASSIFIER_VERSION` 11 |
| A scan where JobKorea/GameJob were unreachable from GitHub verified only 40 of 180 postings | Every request to the unreachable host waited out its timeout, using up the run's time budget | A host is skipped for the rest of the run after three network failures in a row; open postings are re-checked every 6 h instead of 3 h (less load on the job boards; new postings are still checked at once) |
| A stored record kept a list row's text as its company after the row parsing was fixed | Postings re-checked from storage reuse their stored company, and the page's company box was only read when the company was blank | Company text that is clearly posting text ("채용공고", "스크랩", "학력무관" …) counts as missing and is read from the posting page; the one record corrected (㈜위메이드, from its page) |

## Email-alert route (2026-12-11)

Jobs that appear only on sites the scanner cannot open (Nexon, NC, Saramin, Wanted, LinkedIn …) can still
reach the calendar through job-alert emails the owner subscribes to.

- `tools/mac_email_relay.py` runs hourly on the owner's Mac (with the backup scan trigger). It reads Apple
  Mail only for a fixed list of job-site senders and only alert subjects; application, résumé, offer,
  interview, result and account emails are skipped before any message body is read. From each alert it keeps
  posting links of known job sites (rebuilt from the posting id; tracking links are never opened and their
  parameters are dropped), titles and companies, and pushes them to `data/email_leads.json`. No names,
  addresses, subjects or email text are stored.
- The scanner's `email_alerts` source reads that file. GameJob/JobKorea/Incruit links get the normal detail
  check. Others are published from the alert (`verification: email_alert_metadata`) if the title and
  company pass the usual rules (programming role, game company); they count as current for three weeks after
  the last alert that mentioned them and leave the calendar after 30 days.

## Faster early-closure detection (2026-12-11)

Three 스타픽시스튜디오 postings were closed early on GameJob but stayed open on the calendar until their next
6-hourly re-check. Sources whose lists show every open posting in scope (`lists_all_open`: GameJob's
programming lists, JobKorea company pages) now trigger an immediate re-check of any stored posting that drops
off them (once per disappearance). The Mac trigger also starts a new scan 45 minutes after one that could not
reach JobKorea/GameJob, instead of waiting three hours.
- When one board's copy of a job is found closed after another copy was last checked, the open copy is
  re-checked in the next run (the same 스타픽시스튜디오 job closed early on JobKorea too).
- JobKorea prints "마감되었습니다. 시작일 … 마감일 …" outside the posting's main section, so an early-closed
  JobKorea posting was re-checked but read as open. That status line now counts on the whole page (checked
  against 144 saved real pages: every closed page detected, no open page misread).

## V5.3 — "캘린더로 보내기" capture button (2026-12-11)

Nexon, Neople and Gravity serve bot checks and NC's list is script-only, so the scanner cannot read them
(and does not try to get around that). The owner can, in their own browser:

- `site/capture.html` (link on the dashboard) installs a bookmarklet built from `tools/capture_bookmarklet.js`
  by `tools/build_capture_page.py` (a test keeps the page and the source in step).
- On a careers list the bookmarklet scrolls until every card has loaded, reads the visible job cards (link,
  title, card text such as company, 신입/경력 and the application period), keeps development-related ones, and
  shows a small panel. Its button opens a pre-filled GitHub issue (payload: deflate + base64url JSON, about
  80 postings per issue; bigger lists are split into 1/2, 2/3 …). Nothing is sent until the owner submits.
  On a single posting's page it sends that posting. Tested on careers.ncsoft.com: all 68 cards loaded,
  10 development-related sent, including the one programming job (리니지 클래식 서버 프로그래머).
- The issue starts a scan at once (`issues: opened`). Only issues the repository owner opened with the
  capture marker are read, by the workflow condition and again by `tools/capture_issues.py`; any other
  issue runs nothing and is kept out of the scan queue. Issue text never reaches a shell command.
- `tools/capture_issues.py fetch` decodes the owner's issues into `data/capture_leads.json` (link, title,
  card text, capture time; 30 days). The `owner_captures` source turns them into leads: studio pages get the
  studio as employer (Nexon subsidiaries and NC's companies read from the card; NC AI needs game evidence
  like a job board), the card's period end becomes the deadline, and the usual classifier rules apply.
  Captured pages are never fetched. Links on boards the scanner can open (GameJob/JobKorea/Incruit) get the
  normal detail check instead.
- Records are marked `owner_capture_metadata`, count as current for ten days after the last capture (then
  "재확인"), and drop after 30 days. When the same job is also on a board the scanner re-checks, that copy
  is the event's link and the captured page is listed as another posting place.
- After the scan `tools/capture_issues.py report` comments each posting's result on the issue (on the
  calendar with its tier and deadline, or the reason it was left out) and closes it.
- The browser renderer keeps 8 of its now 32 pages per run for re-checking postings whose pages need a
  browser: listing pages used to take all 24, so KOG's postings went a day without being re-verified.
- Captures, after the owner's first Nexon and Gravity captures: Nexon cards show a "D-10" badge that was
  taken for the title, so three Neople jobs (제주 서버/클라이언트 프로그래머, AI 엔지니어) were dropped. The
  bookmarklet now skips badges when picking a title, and the scanner recovers the title from the card text
  for captures already sent. Gravity's "2027.01.08 마감" is read as the deadline. A posting captured again
  after it was left out is evaluated again.
- Nexon's list (120 jobs) loads 15 at a time as you scroll and stalled at 90 when the button only jumped to
  the bottom. The button now scrolls down in steps and, at the bottom, goes back up three screens and down
  again until three rounds add nothing. Tested on careers.nexon.com: all 120 loaded in about 20 seconds,
  38 development-related cards kept, 23 of them in scope (5 not yet on the calendar from any job board).
- Postings without a deadline (채용 완료 시, 상시채용) are now shown on the scan's own date instead of a weekly
  review date somewhere in the coming week: every scan moves them to that day, spanning that day and the
  next so they stay on the current date if the next scan runs late. SEQUENCE rises with each move so
  subscribed calendars update. One alarm, 09:00 KST the morning after a posting is first found; none after.
- A posting captured again since its last check is re-read in the next scan, so re-sending a list restarts its ten-day clock at once.

## V5.4 — 상시 채용 calendar (2026-12-14)

- Two more feeds hold the same events split by deadline: `deadline.ics` ("실시간 게임개발 · 마감일 있는 공고")
  and `rolling.ics` ("실시간 게임개발 · 상시 채용", postings without a deadline, shown on today's date).
  Subscribed side by side they show in two colors; validate_output checks the two add up to calendar.ics.
- Events without a deadline are tagged "상시" instead of "검토".
