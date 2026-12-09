# Korean GameDev Live iCloud Calendar — V5

**Official-company career checks + job boards. Not deployed by downloading this ZIP.**

- [MacBook Neo setup/upgrade guide (Korean)](시작하기_맥북네오.md)
- [All configured sources and limitations](docs/SOURCE_COVERAGE.md)
- [Tests and limits of verification](docs/AUDIT_REPORT.md)
- [Costs and primary references](docs/COSTS_AND_REFERENCES.md)
- [V5 changes: entry-first feeds and new source adapters](docs/V5_CHANGES.md)

## What this version does

It checks **37 official employer/group career routes** (including seven Krafton-group Greenhouse boards, NEOWIZ's Lever site and Netmarble's public list), **3 official programme pages**, **9 job-board entries** and a rotating set of **41 additional company homepages**. It is a finite maintained register, not every Korean game company, and a registered source is not a confirmed-working collector: read the per-source health table.

**Feeds are experience-first (V5).** `entry.ics` holds every target programming role (client, gameplay, Unreal, Unity, C++, C#, server, game AI, engine, graphics, tools, technical artist) that is 신입, 경력 0년, 경력무관 or a graduate-eligible internship. `stretch.ics` holds the same roles asking 1–3 years. `secondary.ics` holds adjacent technical roles at game companies (data, web/platform, security, QA automation). `review.ics` holds postings whose required experience or role could not be read, and generic internship/공채 programmes. Explicit title markers such as `(5년 이상)` or `[경력]` outrank page boilerplate. Sound, voice, QA-test, IT-helpdesk, business, art and planning roles are excluded even when the title says "engineer".

Company sites are read directly, including declared official ATS destinations. Public HTML, embedded structured data (including GreetingHR career pages), the documented public Greenhouse and Lever job APIs, and operator-approved public list JSON (Smilegate, Netmarble) are attempted first; bounded public-page Chromium rendering is available when fetched HTML has no extractable candidates. Access controls and robots are not bypassed. 5minlab uses the documented public Greenhouse Job Board API. GameJob, JobKorea and Incruit are read through server-rendered list/search pages filtered to programming roles. Listings/search snippets alone do not certify deadlines.

Every configured source has its own health row with path attempts, posting links read, list/detail counts and last successful timestamps. `no_relevant_openings` means posting links were read but none was a programming role; `no_extractable_links` means no posting links could be read at all and is a coverage failure to fix. A blocked site is never reported as having no vacancies.

## Schedule and publication

The GitHub Actions workflow targets six slots a day (KST 02:42, 08:12, 10:42, 13:12, 16:42, 20:12; UTC crons `12 4,11,23 * * *` and `42 1,7,17 * * *`) because GitHub delays or drops scheduled runs. Each run also re-enables its own schedule through the GitHub API, as insurance against the 60-day inactivity pause on public repositories. It does not continuously crawl. Rules/budgets are in config.yaml; per-run ceilings are not exhaustive coverage.

The action saves metadata/state and publishes static Pages files. Apple Calendar subscribes to the hosted feed URL (File → New Calendar Subscription, Location → iCloud). A downloaded/imported ICS file is static. Existing five forecast/portfolio calendars are untouched; the live subscription is separate and read-only. A new opening needs to be discovered, verified, published, and then fetched by Apple's subscription refresh. That entire path has not been deployed/tested on your account here.

## New installation

Extract into a separate folder outside all other Git repositories. Install Git and GitHub CLI locally, then:

```bash
chmod +x setup_mac.command
./setup_mac.command
```

The script asks you to type PUBLIC before publishing a **new public** repository, refuses existing Git repositories/.env files, authenticates through your own local GitHub CLI, and never asks for an Apple password. The registry, suitability rules, public job metadata and source health become public. Do not place résumés, applications, private calendars, passwords or GOW code in the repo.

After an Actions deployment, check source-health results at:

```text
https://YOUR_GITHUB_USERNAME.github.io/korean-gamedev-live/
```

The single feed is `calendar.ics`. Alternatively subscribe to `entry.ics`, `stretch.ics`, `review.ics` and `secondary.ics`. Do not subscribe to both the combined and split versions.

## UPGRADE from a deployed V1/V2

Do not rerun setup_mac.command or rename the repo/feed. Pull the latest repo first. Back up **data/state.json** outside the repo. Replace code, tests, workflow, requirements and documentation; merge config.yaml so any enabled optional APIs and custom sources are retained. Copy only `site/index.html`, `site/dashboard.js`, `site/style.css` and `.nojekyll` from the new website directory. **Do not overwrite your live data/state.json, site/*.ics, jobs.json or health.json with the empty initial files from this ZIP.**

Inspect `git diff` and preserve your existing state. Commit/push code updates, then run the workflow. The next successful scan regenerates health, source_catalog and calendar feeds at the same subscription URL. Existing records retain their first-seen timestamps and canonical-URL event identity. See the Korean guide for step-by-step details.

## Optional provider integrations

Saramin and Naver are disabled until approved/configured. GitHub Actions Secrets: `SARAMIN_ACCESS_KEY`, `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`. Enable the appropriate configuration block after storing credentials securely. Search discovery rotates across the enlarged query list, with 24 queries maximum per run. It does not verify Indeed/LinkedIn postings or authorize scraping. Indeed/LinkedIn are authorization-only; Jumpit/RocketPunch remain manual.

No paid LLM or commercial proxy is used. See costs and primary references. Public standard runners/small Pages hosting are expected to remain free within GitHub's applicable allowances, not an unconditional forever-free guarantee.

## Local checks

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest -q
python tools/validate_output.py .
python tools/browser_smoke.py
```

`browser_smoke.py` checks the dashboard using mocked JSON with offline DOM content; it is not an employer collection test. The GitHub workflow installs Chromium/system dependencies separately before real scans. Live runs use `python -m src.monitor`; API keys belong in environment secrets, not source files.

## State and calendar safety

Known URLs are rechecked even if they disappear from the first listing page. Changed verified deadlines update the same URL-based UID rather than create another event. Transient failures retain stale records; two 404/410 results or explicit closure/expiry can close them. Corrupt JSON state is not silently reset. A `검토` event is not a deadline. Full-year dates/time-zone-aware structured metadata are needed for confidently timed deadlines; unknown times are not changed to 23:59. Cross-board repost duplicates and parser errors remain possible.

Uncollected HTML leads have a bounded, expiring backlog; jobs omitted by inaccessible pages/search indexing still cannot be recovered magically. Site redesigns, JS-only APIs, strict robots and missing individual ATS adapters need maintenance. Neither zero jobs nor a green GitHub action proves complete monitoring.

## Separate ChatGPT task

This package does not change, inspect or depend on the separate ChatGPT scheduled task. `docs/CHATGPT_MONITOR_PROMPT.txt` contains matching official-site-first instructions for a separately managed task. No claim is made that uploading this package edits that task or passes its results into the hosted calendar.
