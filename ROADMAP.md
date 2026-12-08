# ASoundJob — Coverage & Product Expansion Roadmap

Created 2026-12-07 against live production baseline:
- **Public board roles**: `1,503` active audio-related roles (`0` recoverable failing companies)
- **Seeded companies**: `1,550` (`801` verified, `567` healthy, `156` failing, `81` `scrape_blocked`, `15` with descriptions)
- **Metadata baseline on public roles**: `261` uncategorized (`17.4%`), `934` missing `job_type` (`62.1%`), `124` missing `country` (`8.3%`), `58` thin/missing description (`3.9%`), `550` with salary (`36.6%`)

Work through the phases below sequentially (or in disjoint parallel waves where file ownership does not overlap). Every phase must pass the standing quality gates before commit:
- Scraper: `./venv/bin/python -m unittest discover -s scraper/tests -t scraper && ./venv/bin/ruff check scraper && (cd scraper && ../venv/bin/mypy scraper)`
- API: `./venv/bin/python -m unittest discover -s api/tests -t api && ./venv/bin/ruff check api && (cd api && ../venv/bin/mypy api)`
- Web: `npm --prefix web run check`
- Rules: Python 3.9 syntax (`from __future__ import annotations`, `Optional[X]`), no code comments unless requested, bounded regex quantifiers, never run destructive git commands on `data/audio_companies_final.json`, never use `git add -A`.

---

## Phase 1 — Stop High-Yield Board Timeouts (Eightfold, Oracle, SuccessFactors, Apple)
**Status**: `[x] Completed (Wave 1)`

**Problem**
Top audio employers regularly hit the 90s/180s per-company timeout and finish cut short, dropping later pages and preventing stale-job cleanup:
- **Apple** (`80` board jobs, cut short at 254 / 180s)
- **Sonova** (`34`, SuccessFactors), **Black & Veatch** (`2`, SuccessFactors)
- **Live Nation** (`27`, Workday), **Thales** (`19`, Workday), **Razer** (`5`), **Logitech** (`4`)
- **Lockheed Martin** (`11`, Eightfold), **Microsoft** (`8`, Eightfold), **Northrop Grumman** (`5`, Eightfold), **HP** (`2`), **Twilio Voice** (`0`)
- **Texas Instruments** (`11`, Oracle Cloud), **Corsair** (`3`, Oracle Cloud)

**Implementation Plan**
1. In `scraper/scraper/scrapers/ats/eightfold.py`, `oracle.py`, `successfactors.py`, and `apple.py`:
   - For `partial`-scope companies (multi-domain conglomerates), skip detail-page fetches for jobs whose titles clearly fail the shared `AUDIO_TITLE_RE` prefilter (while keeping listing stubs so `audio_scope == "native"` still fetches full details).
   - Bound detail-page concurrency and per-company detail budgets with a clean time ceiling (`time.monotonic()` deadline margin) so pagination finishes before detail enrichment eats the entire 90s/180s timeout.
   - Ensure `listing()` accumulates jobs incrementally and `mark_partial()` is called whenever pagination truncates early.
2. Add unit tests in `scraper/tests/test_ats_timeouts.py` verifying title prefiltering, bounded detail budgets, and graceful deadline exit for all four ATS adapters.

**Files**
- `scraper/scraper/scrapers/ats/eightfold.py`
- `scraper/scraper/scrapers/ats/oracle.py`
- `scraper/scraper/scrapers/ats/successfactors.py`
- `scraper/scraper/scrapers/ats/apple.py`
- `scraper/tests/test_ats_timeouts.py`

**Verification**
- All scraper gates pass.
- Re-scrape `apple`, `sonova-phonak-unitron`, `lockheed-martin`, `texas-instruments`, `microsoft`, `northrop-grumman`, `corsair` on production and verify `cut_short=0` (or higher job yield with clean completion).

---

## Phase 2 — Fix Uncategorized Jobs (`261` → `<60`) & Missing `job_type` (`62%` → `<30%`)
**Status**: `[x] Completed (Wave 1)`

**Problem**
- `261` of `1,503` public roles (`17.4%`) have `job_categories = []`, making "uncategorized" the largest bucket on the board.
- `934` of `1,503` (`62.1%`) have `job_type = NULL` (`full-time` / `part-time` / `contract` / `temporary`). Note: `internship` is a `seniority` rung, **not** a `job_type` (`JobBoard.svelte`).

**Implementation Plan**
1. Expand category keyword/fallback rules in `scraper/scraper/normalizer.py` based on live uncategorized job samples:
   - `A/V`, `Audio/Visual` slash variants → `av_systems_integration` / `live_sound_events`
   - `signal processing`, `ASIC` (with audio/DSP context) → `audio_dsp_embedded` / `audio_ee`
   - `rerecording mixing`, `immersive audio` → `music_production_recording` / `sound_design`
   - Multilingual acoustic/hearing terms (`acoustiques`, `akustisch`, `Hörlösungen`, `Implantierbare`, `sonar`) → `acoustics_consulting` / `audiology_hearing` / `audio_systems`
   - `applied ai`, `data scientist` / `research engineer` at AI/ML/Voice companies → `audio_aiml` / `audio_research`
   - `solutions architect`, `forward-deployed`, `partner development` (voice/audio) → `sales_marketing_cs` / `business_operations`
   - Generic `Audio Engineer` / `Software Engineer` at audio-native companies → `audio_systems` / `audio_software` fallbacks where appropriate without polluting unrelated roles.
2. Add `infer_job_type(title, description, existing_job_type)` in `scraper/scraper/normalizer.py`:
   - Preserves valid explicit ATS `job_type` values (`full-time`, `part-time`, `contract`, `temporary`).
   - Infers from title first (`part-time`, `contract`/`freelance`, `temporary`/`fixed-term`), then from clean, bounded description phrases (`full-time position/role/employment`, `part-time`, `contract role/position`, `temporary`). Never emits `internship` into `job_type`.
   - Tighten `detect_seniority()` to reliably classify `co-op`, `intern`, `apprentice`, `graduate`, `new grad`, `entry-level`, `junior`.
3. Update `scraper/scraper/normalizer.py::normalize_job` and `scraper/scraper/backfill_relevance.py` (or add `--categories` / `--job-type` backfill support) so existing production DB rows can be updated immediately in place.
4. Add unit tests in `scraper/tests/test_normalizer_expansions.py`.

**Files**
- `scraper/scraper/normalizer.py`
- `scraper/scraper/backfill_relevance.py`
- `scraper/tests/test_normalizer_expansions.py`

**Verification**
- All scraper gates pass.
- Run backfill on production DB and confirm uncategorized board roles drop sharply (`261` → target `<80`) and `job_type` fill rate jumps substantially (`37.9%` → `65%+`).

---

## Phase 3 — Search Audio Synonym Expansion & Early Career Quick Filter
**Status**: `[x] Completed (Wave 1)`

**Problem**
- Audio job titles use heavy acronym/phrase variation (`DSP` vs `digital signal processing`, `AV` vs `audiovisual`/`audio-visual`, `FOH` vs `front of house`, `ANC` vs `noise cancellation`, `RF` vs `wireless`, `DAW` vs `digital audio workstation`, `NVH` vs `noise vibration`, `MEMS`, `Spatial Audio`/`Dolby Atmos`, `Hearing Aid`/`Audiology`). Searching one form misses the other.
- ASoundJob's primary audience (Young Audio Professionals) lacks a one-click filter to jump straight to internships and entry-level roles.

**Implementation Plan**
1. In `api/api/query.py`:
   - Add a concise, curated `SEARCH_SYNONYMS` map for core audio acronyms/terms (bidirectional or group-based expansion, bounded to avoid slow regexes).
   - Expand matching terms in `search_clause()` and `search_rank()` via `or_(*variants)` per user term, keeping existing exact-match behavior intact for non-synonym words.
2. In `web/src/lib/components/JobBoard.svelte`:
   - Add a compact, tasteful one-click **"Internships & Early Career"** quick-filter toggle (maps cleanly to `seniority=internship,entry` using the existing filter state and URL parameters, respecting the site's typographic design language).
3. Add API tests in `api/tests/test_search_synonyms.py`.

**Files**
- `api/api/query.py`
- `api/tests/test_search_synonyms.py`
- `web/src/lib/components/JobBoard.svelte`

**Verification**
- API gates (`unittest`, `ruff`, `mypy api`) and `npm --prefix web run check` pass.
- Searching `"DSP"` returns jobs containing `"Digital Signal Processing"`; searching `"FOH"` returns `"Front of House"`; clicking the Early Career toggle filters to `internship` + `entry` roles.

---

## Phase 4 — Filterable RSS Feed (`/jobs.rss`) & YAP Discord New-Jobs Digest
**Status**: `[x] Completed (Wave 1)`

**Problem**
- Bookmarks live in `localStorage`, so job seekers have no passive alert channel when new roles appear.
- The YAP Discord community has no automated feed of freshly scraped audio jobs.

**Implementation Plan**
1. **Filterable RSS 2.0 Feed**:
   - Create `api/api/routers/feeds.py` exposing `GET /api/jobs/rss` supporting the same filter query parameters as `/api/jobs` (`category`, `seniority`, `job_type`, `country`, `remote`, `search`, `company`, `limit` capped at 50).
   - Uses `apply_job_filters()` and `listable_clause()` so stale/inactive/non-audio jobs never leak.
   - Emits valid XML (`application/rss+xml; charset=utf-8`) with `<title>`, `<link>`, `<guid isPermaLink="true">`, `<pubDate>` (RFC 2822), `<description>` (plain snippet + company/location/salary summary), and `<category>` tags.
   - Mount router in `api/api/main.py`.
   - Add SvelteKit proxy endpoint `web/src/routes/jobs.rss/+server.ts` forwarding query params to `/api/jobs/rss` so `https://asoundjob.com/jobs.rss?category=audio_dsp_embedded&country=US` works cleanly, plus a subtle `<link rel="alternate" type="application/rss+xml">` and RSS link on the board.
2. **YAP Discord New-Jobs Digest**:
   - Create `scraper/scraper/discord_digest.py` CLI (`python -m scraper.discord_digest [--hours 24] [--dry-run] [--early-career-only]`):
     - Queries newly created active, listable, audio-related jobs within the window (default 24h), grouped into **Internships & Early Career** + top categories.
     - Formats clean Discord embeds (respecting Discord's 6,000-char / 10-embed limits) with direct `https://asoundjob.com/jobs/<id>` links and a footer linking to `/jobs`.
     - Posts to `DISCORD_WEBHOOK_URL` env var (skips cleanly with exit 0 if no new jobs or prints payload in `--dry-run`).
   - Add `deploy/systemd/asoundjob-discord-digest.service` and `.timer` (daily, disabled by default until `DISCORD_WEBHOOK_URL` is set in `/etc/asoundjob/asoundjob.env`) and document env var in `deploy/asoundjob.env.example`.
3. Add unit tests in `api/tests/test_feeds.py` and `scraper/tests/test_discord_digest.py`.

**Files**
- `api/api/routers/feeds.py`
- `api/api/main.py`
- `api/tests/test_feeds.py`
- `web/src/routes/jobs.rss/+server.ts`
- `scraper/scraper/discord_digest.py`
- `scraper/tests/test_discord_digest.py`
- `deploy/systemd/asoundjob-discord-digest.service`
- `deploy/systemd/asoundjob-discord-digest.timer`
- `deploy/asoundjob.env.example`

**Verification**
- API, Scraper, and Web gates pass.
- `curl https://asoundjob.com/jobs.rss` returns valid RSS 2.0 XML; `python -m scraper.discord_digest --dry-run` renders clean Discord payload from live DB.

---

## Phase 5 — Unlock Blocked & Failing Audio-Native Companies (Dover/Jobvite Parsers + Seed Audit)
**Status**: `[ ] Pending (Wave 2)`

**Problem**
- `81` companies are `scrape_blocked` and `156` verified companies are failing, including notable audio brands (`Tidal`, `Korg`, `Tascam`, `Keysight`, `Tymphany`, `WS Audiology`, `Turtle Beach`, `Blackmagic / DaVinci`, `Audeze`, `Ortofon`, `Resemble AI`, `Capcom`, `RCS Sound Software`, `AudioQuest`, `BeatStars`).
- No dedicated ATS parsers exist yet for **Dover** (`app.dover.com`) or **Jobvite** (`jobs.jobvite.com`).

**Implementation Plan**
1. Inspect and implement ATS parsers for `dover.py` and `jobvite.py` (if public endpoints/HTML are cleanly parseable without bot bypass) and register in `scraper/scraper/scrapers/ats/registry.py` with unit tests.
2. Audit the top ~25–30 failing/blocked **audio-native** companies using `python -m scraper.check_url` to discover working ATS/careers URLs, update `data/audio_companies_final.json` carefully (single writer, sorted, `order_seed_entry` format), and unverify dead/defunct `auto` pages.

**Files**
- `scraper/scraper/scrapers/ats/dover.py` (if viable)
- `scraper/scraper/scrapers/ats/jobvite.py` (if viable)
- `scraper/scraper/scrapers/ats/registry.py`
- `scraper/tests/test_dover_jobvite.py`
- `data/audio_companies_final.json`

**Verification**
- All scraper gates pass; live scrapes on production confirm newly unlocked audio roles.

---

## Phase 6 — Enrich Actively Hiring Companies (`description`, `headquarters`, `website_url`)
**Status**: `[ ] Pending (Wave 2 — after Phase 5)`

**Problem**
- Only `15` of `1,550` companies have a written `description`; `headquarters` and `website_url` are empty across the seed file.
- Thin company pages hurt directory usefulness and leave Google JobPosting `hiringOrganization.sameAs` and `jobLocation` fallbacks empty.

**Implementation Plan**
1. Export the list of ~180–200 companies currently contributing active audio jobs to the live board (or top verified audio-native companies) that are missing `description`, `headquarters`, or `website_url`.
2. Populate accurate, concise (1–2 sentence) descriptions, canonical `website_url`, and `headquarters` (city, country) into `data/audio_companies_final.json` using key-presence semantics (`HANDOFF.md` §4.1).
3. Optionally leverage unambiguous single-site company `headquarters` as a safe fallback for `Job.country` / `Job.location` only when a job has NULL location and the company is single-office (respecting the country precision rule).

**Files**
- `data/audio_companies_final.json`

**Verification**
- Seed JSON schema & round-trip formatting check passes; `company_loader` syncs fields cleanly on production; `/companies/<slug>` pages render descriptions/HQ/website and JSON-LD `sameAs` populates.

---

## Phase 7 — Launch Career Resources & Interview Prep Hub
**Status**: `[ ] Pending (Wave 2)`

**Problem**
- `/resources` and `/resources/interview-prep` are currently WIP placeholders hidden from navigation and `sitemap.xml`, even though `CareerResource` DB model and `/api/resources` API endpoints are already built (`api/api/routers/resources.py`).

**Implementation Plan**
1. Write 8 practical, deeply technical, YAP-tailored Markdown guides and an idempotent seeder `scraper/scraper/seed_resources.py`:
   1. Common Audio Engineering Interview Questions
   2. DSP Concepts You Should Know (filters, FFT, fixed-point, sample rates, latency)
   3. Acoustics Fundamentals for Interviews (wave propagation, room modes, dB, RT60, NRC/STC)
   4. Live Sound Practical Assessments (signal flow, gain staging, RF coordination, troubleshooting)
   5. Coding for Audio Software Roles (C++, real-time lock-free safety, JUCE, plugin architecture)
   6. Audio Engineering Portfolio & Demo Reel Preparation
   7. Salary Negotiation & Career Paths in Audio
   8. What Major Audio & Tech Companies Look For
2. Build SSR SvelteKit pages matching the existing design system (`DESIGN.md`):
   - `web/src/routes/resources/+page.server.ts` & `+page.svelte` (hub listing guides by category)
   - `web/src/routes/resources/interview-prep/+page.server.ts` & `+page.svelte` (structured interview prep track)
   - `web/src/routes/resources/[slug]/+page.server.ts` & `+page.svelte` (safe Markdown rendering, TOC, prev/next nav, SEO meta + `Article` JSON-LD)
3. Re-enable `/resources` in header/footer nav (`web/src/routes/+layout.svelte`) and include published resource URLs in `web/src/routes/sitemap.xml/+server.ts`.

**Files**
- `scraper/scraper/seed_resources.py`
- `scraper/tests/test_seed_resources.py`
- `web/src/routes/resources/...`
- `web/src/routes/+layout.svelte`
- `web/src/routes/sitemap.xml/+server.ts`

**Verification**
- Scraper, API, and Web gates pass; seeder runs idempotently on production; all 8 guides render cleanly with SSR + JSON-LD and appear in `sitemap.xml`.
