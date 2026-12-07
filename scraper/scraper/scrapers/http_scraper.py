from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, company_budget
from scraper.scrapers.detail_enrichment import (
    MIN_DESCRIPTION_CHARS,
    apply_structured_detail,
    description_is_thin,
    needs_detail,
)
from scraper.scrapers.fetch import fetch_html, fetch_page, new_session
from scraper.scrapers.pagination import collect_paginated
from scraper.scrapers.pdf_description import enrich_pdf_jobs, is_pdf_url

logger = logging.getLogger(__name__)

MAX_DETAIL_FETCHES = 150
DETAIL_FETCH_CONCURRENCY = 8
ENRICHMENT_BUDGET_FRACTION = 0.85

STRIP_TAGS = ("script", "style", "nav", "header", "footer", "aside", "form")


class HttpScraper(BaseScraper):
    name = "http"

    async def fetch_jobs(self, company) -> list[RawJob]:
        start = monotonic()
        if not company.careers_url:
            raise ValueError(f"Company {company.name} has no careers_url")
        url = company.careers_url.strip()

        landed: list[str] = []
        listing_session = new_session(self.settings)

        async def fetch(page_url: str) -> tuple[str, str]:
            html, final_url = await asyncio.to_thread(
                fetch_page, page_url, self.settings, None, listing_session
            )
            landed.append(final_url)
            return html, final_url

        try:
            jobs, first_page_html = await collect_paginated(fetch, url)
        finally:
            listing_session.close()
        self._last_html = first_page_html
        if not jobs:
            raise ScrapeError("page loaded but no job links found")

        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        await enrich_pdf_jobs(jobs, self.settings, deadline, MIN_DESCRIPTION_CHARS)

        listing_url = landed[0] if landed else url
        host = urlparse(listing_url).netloc.lower()
        candidates = [
            job
            for job in jobs
            if needs_detail(job)
            and not is_pdf_url(job.url)
            and urlparse(job.url).netloc.lower() == host
            and not _is_same_page_anchor(job.url, listing_url)
        ][:MAX_DETAIL_FETCHES]

        semaphore = asyncio.Semaphore(DETAIL_FETCH_CONCURRENCY)
        counts = {"enriched": 0, "budget_skipped": 0}
        await asyncio.gather(
            *(self._enrich_job(job, semaphore, deadline, counts) for job in candidates)
        )
        if counts["budget_skipped"] > 0:
            logger.info(
                "http: enrichment budget exhausted, enriched %d/%d jobs",
                counts["enriched"],
                len(candidates),
            )
        return jobs

    async def _enrich_job(
        self,
        job: RawJob,
        semaphore: asyncio.Semaphore,
        deadline: float,
        counts: dict[str, int],
    ) -> None:
        async with semaphore:
            if monotonic() >= deadline:
                counts["budget_skipped"] += 1
                return
            try:
                detail_html = await asyncio.to_thread(fetch_html, job.url, self.settings)
            except Exception as exc:
                logger.warning("http: detail fetch failed for %s: %s", job.url, exc)
                return
        apply_structured_detail(job, detail_html)
        if description_is_thin(job):
            description = extract_description(detail_html)
            if description:
                job.description = description
        counts["enriched"] += 1


def _is_same_page_anchor(job_url: str, listing_url: str) -> bool:
    job_no_fragment = urlparse(job_url)._replace(fragment="").geturl()
    listing_no_fragment = urlparse(listing_url)._replace(fragment="").geturl()
    return job_no_fragment == listing_no_fragment


def extract_description(html_text: str) -> Optional[str]:
    soup = BeautifulSoup(html_text, "html.parser")
    for tag_name in STRIP_TAGS:
        for tag in soup.find_all(tag_name):
            tag.decompose()

    candidates: list[Optional[Tag]] = [
        soup.find("main"),
        soup.find(True, attrs={"role": "main"}),
        soup.find("article"),
        _largest_text_div(soup),
        soup.find("body"),
    ]
    best = ""
    for container in candidates:
        if not isinstance(container, Tag):
            continue
        text = "\n".join(
            line.strip()
            for line in container.get_text("\n", strip=True).splitlines()
            if line.strip()
        )
        if len(text) >= MIN_DESCRIPTION_CHARS:
            return text
        if len(text) > len(best):
            best = text
    return best or None


def _largest_text_div(soup: BeautifulSoup) -> Optional[Tag]:
    best: Optional[Tag] = None
    best_len = 0
    for div in soup.find_all("div"):
        length = len(div.get_text(strip=True))
        if length > best_len:
            best = div
            best_len = length
    return best
