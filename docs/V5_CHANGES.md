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

## Not changed / still blocked
- Nexon and XL Games disallow automated access in robots.txt; Krafton, Neople and
  Devcat refuse requests from the GitHub runner; Netmarble requires login.
- NC's list loads through a protected request; it remains a reported gap.
- Saramin and Naver stay disabled until API keys are added as repository secrets.
- Indeed, LinkedIn, Jumpit and RocketPunch stay manual-check only.

## Schedule (.github/workflows/update-live-calendar.yml)
- Six cron slots a day instead of three; the feed commit rebases if main moved;
  each run re-enables its own schedule through the GitHub API.
