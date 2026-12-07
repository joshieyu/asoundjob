from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Any, Optional
from urllib.parse import urlparse

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, company_budget
from scraper.scrapers.detail_enrichment import (
    apply_structured_detail,
    description_is_thin,
    needs_detail,
)
from scraper.scrapers.fetch import fetch_html
from scraper.scrapers.http_scraper import extract_description
from scraper.scrapers.pagination import collect_paginated
from scraper.scrapers.pdf_description import enrich_pdf_jobs, is_pdf_url

logger = logging.getLogger(__name__)

PDF_ENRICHMENT_BUDGET_FRACTION = 0.85
MIN_PDF_DESCRIPTION_CHARS = 200

MAX_JSONLD_DETAIL_FETCHES = 60
JSONLD_DETAIL_CONCURRENCY = 4
MAX_BROWSER_DETAIL_FETCHES = 25
BROWSER_DETAIL_CONCURRENCY = 2
BROWSER_DETAIL_TIMEOUT_MS = 15000
BROWSER_DETAIL_SETTLE_MS = 1500
MAX_BROWSER_DETAIL_FAILURES = 3

STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
window.chrome = window.chrome || { runtime: {} };
Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
"""


class PlaywrightScraper(BaseScraper):
    name = "playwright"

    def __init__(self, settings, stealth: bool = False) -> None:
        super().__init__(settings)
        self.stealth = stealth
        if stealth:
            self.name = "playwright_stealth"
        self._playwright: Any | None = None
        self._browser: Any | None = None
        self._lock = asyncio.Lock()
        self._page_status: dict[str, int] = {}
        self._final_url: dict[str, str] = {}

    async def _ensure_browser(self):
        if self._browser is None:
            async with self._lock:
                if self._browser is None:
                    from playwright.async_api import async_playwright

                    self._playwright = await async_playwright().start()
                    launch_kwargs: dict = {
                        "headless": True,
                        "args": [
                            "--disable-blink-features=AutomationControlled",
                            "--no-sandbox",
                        ],
                    }
                    self._browser = await self._playwright.chromium.launch(
                        **launch_kwargs
                    )
                    logger.info("playwright browser launched (stealth=%s)", self.stealth)
        return self._browser

    async def fetch_page_html(self, url: str) -> str:
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError

        browser = await self._ensure_browser()
        context = await browser.new_context()
        try:
            if self.stealth:
                await context.add_init_script(STEALTH_INIT_SCRIPT)
            page = await context.new_page()
            timeout_ms = int(self.settings.page_load_timeout * 1000)
            try:
                response = await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            except PlaywrightTimeoutError:
                response = await page.goto(
                    url, wait_until="domcontentloaded", timeout=timeout_ms
                )
                await settle_links(page, timeout_ms)
            self._record_status(url, response)
            await page.wait_for_timeout(500)
            final_url = getattr(page, "url", None)
            if isinstance(final_url, str) and final_url.startswith(("http://", "https://")):
                self._final_url[url] = final_url
            return await page.content()
        finally:
            await context.close()

    def _record_status(self, url: str, response: Any | None) -> None:
        if response is not None:
            self._page_status[url] = response.status

    async def fetch_jobs(self, company) -> list[RawJob]:
        start = monotonic()
        if not company.careers_url:
            raise ValueError(f"Company {company.name} has no careers_url")
        url = company.careers_url.strip()
        status: Optional[int] = None

        landed: list[str] = []

        async def fetch_checked(page_url: str) -> tuple[str, str]:
            html = await self.fetch_page_html(page_url)
            final_url = self._final_url.pop(page_url, page_url)
            landed.append(final_url)
            if page_url != url:
                page_status = self._page_status.pop(page_url, None)
                if page_status is not None and page_status >= 400:
                    raise ScrapeError(
                        f"HTTP {page_status} for {page_url} while paginating {url}"
                    )
            return html, final_url

        try:
            jobs, first_page_html = await collect_paginated(fetch_checked, url)
        finally:
            status = self._page_status.pop(url, None)
        self._last_html = first_page_html
        if not jobs:
            if status is not None and status >= 400:
                raise ScrapeError(f"HTTP {status} for {url}")
            raise ScrapeError("page loaded but no job links found")
        deadline = start + company_budget(self.settings, company) * PDF_ENRICHMENT_BUDGET_FRACTION
        await enrich_pdf_jobs(jobs, self.settings, deadline, MIN_PDF_DESCRIPTION_CHARS)
        listing_url = landed[0] if landed else url
        await self._enrich_from_details(jobs, listing_url, deadline)
        return jobs

    async def _enrich_from_details(
        self, jobs: list[RawJob], listing_url: str, deadline: float
    ) -> None:
        semaphore = asyncio.Semaphore(JSONLD_DETAIL_CONCURRENCY)
        browser_candidates: list[RawJob] = []

        async def enrich(job: RawJob) -> None:
            async with semaphore:
                if monotonic() >= deadline:
                    return
                try:
                    html = await asyncio.to_thread(fetch_html, job.url, self.settings)
                except Exception as exc:
                    logger.warning("playwright: detail fetch failed for %s: %s", job.url, exc)
                    browser_candidates.append(job)
                    return
            apply_structured_detail(job, html)
            if description_is_thin(job):
                body = extract_description(html)
                if body and len(body) > len(job.description or ""):
                    job.description = body
            if description_is_thin(job):
                browser_candidates.append(job)

        all_candidates = [
            job
            for job in jobs
            if needs_detail(job)
            and not is_pdf_url(job.url)
            and not _same_page(job.url, listing_url)
        ]
        if len(all_candidates) > MAX_JSONLD_DETAIL_FETCHES:
            audio = [j for j in all_candidates if AUDIO_TITLE_RE.search(j.title)]
            rest = [j for j in all_candidates if not AUDIO_TITLE_RE.search(j.title)]
            candidates = (audio + rest)[:MAX_JSONLD_DETAIL_FETCHES]
        else:
            candidates = all_candidates
        await asyncio.gather(*(enrich(job) for job in candidates))
        if browser_candidates and self._browser is not None and monotonic() < deadline:
            await self._enrich_via_browser(browser_candidates, deadline)

    async def _enrich_via_browser(
        self, jobs: list[RawJob], deadline: float
    ) -> None:
        if self._browser is None or not jobs:
            return
        audio = [j for j in jobs if AUDIO_TITLE_RE.search(j.title)]
        rest = [j for j in jobs if not AUDIO_TITLE_RE.search(j.title)]
        targets = (audio + rest)[:MAX_BROWSER_DETAIL_FETCHES]

        context = await self._browser.new_context()
        try:
            if self.stealth:
                await context.add_init_script(STEALTH_INIT_SCRIPT)
            semaphore = asyncio.Semaphore(BROWSER_DETAIL_CONCURRENCY)
            state = {"consecutive_failures": 0, "aborted": False}

            async def render_one(job: RawJob) -> None:
                async with semaphore:
                    if state["aborted"] or monotonic() >= deadline:
                        return
                    html, status = await self._render_detail_page(context, job.url)
                    if html is None or (status is not None and status >= 400):
                        state["consecutive_failures"] += 1
                        if state["consecutive_failures"] >= MAX_BROWSER_DETAIL_FAILURES:
                            state["aborted"] = True
                        return
                    state["consecutive_failures"] = 0
                apply_structured_detail(job, html)
                if description_is_thin(job):
                    body = extract_description(html)
                    if body and len(body) > len(job.description or ""):
                        job.description = body

            await asyncio.gather(*(render_one(job) for job in targets))
        finally:
            try:
                await context.close()
            except Exception:
                pass

    async def _render_detail_page(
        self, context: Any, url: str
    ) -> tuple[Optional[str], Optional[int]]:
        page = await context.new_page()
        try:
            timeout_ms = min(
                int(self.settings.page_load_timeout * 1000),
                BROWSER_DETAIL_TIMEOUT_MS,
            )
            response = await page.goto(
                url, wait_until="domcontentloaded", timeout=timeout_ms
            )
            status = response.status if response is not None else None
            if status is not None and status >= 400:
                return None, status
            await page.wait_for_timeout(BROWSER_DETAIL_SETTLE_MS)
            return await page.content(), status
        except Exception as exc:
            logger.warning("playwright: browser detail fetch failed for %s: %s", url, exc)
            return None, None
        finally:
            try:
                await page.close()
            except Exception:
                pass

    async def close(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None


LINK_SETTLE_POLL_MS = 1000
LINK_SETTLE_STABLE_POLLS = 3


async def settle_links(page: Any, timeout_ms: int) -> None:
    remaining = timeout_ms
    last_count = -1
    stable = 0
    while remaining > 0:
        try:
            count = await page.evaluate("document.links.length")
        except Exception:
            return
        if count == last_count and count > 0:
            stable += 1
            if stable >= LINK_SETTLE_STABLE_POLLS:
                return
        else:
            stable = 0
            last_count = count
        await page.wait_for_timeout(LINK_SETTLE_POLL_MS)
        remaining -= LINK_SETTLE_POLL_MS


def _same_page(job_url: str, listing_url: str) -> bool:
    return urlparse(job_url)._replace(fragment="").geturl() == urlparse(
        listing_url
    )._replace(fragment="").geturl()
