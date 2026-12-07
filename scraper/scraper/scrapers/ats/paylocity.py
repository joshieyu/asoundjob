from __future__ import annotations

import asyncio
import json
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any

from scraper.countries import expand_ambiguous_country_code
from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, company_budget, listing
from scraper.scrapers.detail_enrichment import apply_structured_detail
from scraper.scrapers.fetch import fetch_html, parse_date
from scraper.scrapers.link_extraction import extract_jsonld_jobs

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<host>recruiting2?\.paylocity\.com)/recruiting/jobs/all/"
    r"(?P<board>[0-9a-f-]{36})",
    re.IGNORECASE,
)

PAGE_DATA_START_RE = re.compile(r"window\.pageData\s{0,10}=\s{0,10}")

DETAIL_URL = "https://{host}/Recruiting/Jobs/Details/{job_id}"

MAX_DETAIL_FETCHES = 80
DETAIL_CONCURRENCY = 6
ENRICHMENT_BUDGET_FRACTION = 0.75


class PaylocityScraper(BaseScraper):
    name = "paylocity"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "paylocity":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        careers_url = (company.careers_url or "").strip()
        match = URL_PATTERN.match(careers_url)
        if not match:
            raise ScrapeError(f"No paylocity board in {company.careers_url}")
        host = match.group("host").lower()
        deadline = monotonic() + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        page = await asyncio.to_thread(fetch_html, careers_url, self.settings)
        jobs = listing()
        jobs.extend(parse_board(page, host))
        semaphore = asyncio.Semaphore(DETAIL_CONCURRENCY)
        await asyncio.gather(
            *(self._describe(job, semaphore, deadline) for job in jobs[:MAX_DETAIL_FETCHES])
        )
        return jobs

    async def _describe(
        self, job: RawJob, semaphore: asyncio.Semaphore, deadline: float
    ) -> None:
        async with semaphore:
            if monotonic() >= deadline:
                return
            try:
                page = await asyncio.to_thread(fetch_html, job.url, self.settings)
            except Exception as exc:
                logger.warning("paylocity: detail fetch failed for %s: %s", job.url, exc)
                return
        apply_structured_detail(job, page)
        for detail in extract_jsonld_jobs(page, job.url):
            if detail.description and not job.description:
                job.description = detail.description
            if detail.job_type and not job.job_type:
                job.job_type = detail.job_type
            if detail.remote_hint:
                job.remote_hint = True
            if job.salary_min is None and job.salary_max is None and (
                detail.salary_min is not None or detail.salary_max is not None
            ):
                job.salary_min = detail.salary_min
                job.salary_max = detail.salary_max
                job.salary_currency = detail.salary_currency
            return


def parse_board(page: str, host: str = "recruiting.paylocity.com") -> list[RawJob]:
    match = PAGE_DATA_START_RE.search(page)
    if not match:
        raise ScrapeError("No paylocity pageData on the board page")
    try:
        data, _ = json.JSONDecoder().raw_decode(page, match.end())
    except json.JSONDecodeError as exc:
        raise ScrapeError(f"Invalid paylocity pageData: {exc}") from exc
    rows = data.get("Jobs") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ScrapeError("Unexpected paylocity pageData: Jobs is not a list")
    jobs: list[RawJob] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("IsInternal"):
            continue
        title = str(row.get("JobTitle") or "").strip()
        job_id = row.get("JobId")
        if not title or not job_id:
            continue
        jobs.append(
            RawJob(
                title=title,
                url=DETAIL_URL.format(host=host, job_id=job_id),
                external_id=str(job_id),
                location=_location(row),
                description=row.get("Description") or None,
                posted_date=parse_date(row.get("PublishedDate")),
                remote_hint=bool(row.get("IsRemote")),
            )
        )
    return jobs


def _location(row: dict[str, Any]) -> str | None:
    place = row.get("JobLocation")
    if isinstance(place, dict):
        country_raw = place.get("Country")
        country = (
            expand_ambiguous_country_code(str(country_raw))
            if country_raw and str(country_raw).strip()
            else None
        )
        parts = [place.get("City"), place.get("State"), country]
        text = ", ".join(str(p).strip() for p in parts if p and str(p).strip())
        if text:
            return text
    name = row.get("LocationName")
    return str(name).strip() if name and str(name).strip() else None
