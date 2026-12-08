from __future__ import annotations

import asyncio
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import parse_qs, quote, urlparse

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    ScrapeError,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<host>[a-z0-9-]{1,63}\.fa(?:\.[a-z0-9-]{1,20})?\.oraclecloud\.com)"
    r"/hcmUI/CandidateExperience/(?P<lang>[a-z]{2}(?:-[A-Za-z]{2})?)/sites/(?P<site>[A-Za-z0-9_-]{1,80})",
    re.IGNORECASE,
)
CUSTOM_HOST_PATTERN = re.compile(
    r"^https://(?P<host>[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){1,6})"
    r"/hcmUI/CandidateExperience/(?P<lang>[a-z]{2}(?:-[A-Za-z]{2})?)/sites/(?P<site>[A-Za-z0-9_-]{1,80})",
    re.IGNORECASE,
)

API_ROOT = "https://{host}/hcmRestApi/resources/latest"
LIST_PATH = (
    "/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList"
    "&finder=findReqs;siteNumber={site},{keyword}limit={limit},offset={offset},"
    "sortBy=POSTING_DATES_DESC"
)
DETAIL_PATH = (
    "/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
    '&finder=ById;Id="{job_id}",siteNumber={site}'
)
JOB_URL = "https://{host}/hcmUI/CandidateExperience/{lang}/sites/{site}/job/{job_id}"

PAGE_SIZE = 25
MAX_PAGES = 20
MAX_DETAIL_FETCHES = 60
DETAIL_CONCURRENCY = 6
ENRICHMENT_BUDGET_FRACTION = 0.70
DESCRIPTION_FIELDS = (
    "ExternalDescriptionStr",
    "ExternalResponsibilitiesStr",
    "ExternalQualificationsStr",
)


class OracleScraper(BaseScraper):
    name = "oracle"

    def can_handle(self, company: Company) -> bool:
        if company.ats_type == "oracle":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        careers_url = (company.careers_url or "").strip()
        match = URL_PATTERN.match(careers_url)
        if not match and company.ats_type == "oracle":
            match = CUSTOM_HOST_PATTERN.match(careers_url)
        if not match:
            raise ScrapeError(f"No oracle candidate experience site in {company.careers_url}")
        host = match.group("host").lower()
        lang = match.group("lang")
        site = match.group("site")
        keyword = (parse_qs(urlparse(careers_url).query).get("keyword") or [""])[0].strip()
        keyword_part = f'keyword="{quote(keyword)}",' if keyword else ""

        jobs = listing()
        seen: set[str] = set()
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        for page in range(MAX_PAGES):
            url = API_ROOT.format(host=host) + LIST_PATH.format(
                site=site, keyword=keyword_part, limit=PAGE_SIZE, offset=page * PAGE_SIZE
            )
            if page > 0:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    logger.info(
                        "oracle: pagination budget exhausted for %s/%s at page %d",
                        host,
                        site,
                        page,
                    )
                    mark_partial("oracle: pagination budget exhausted")
                    break
                try:
                    payload = await asyncio.wait_for(
                        asyncio.to_thread(fetch_json, url, self.settings),
                        timeout=remaining,
                    )
                except asyncio.TimeoutError:
                    logger.info(
                        "oracle: pagination timed out at deadline for %s/%s at page %d",
                        host,
                        site,
                        page,
                    )
                    mark_partial("oracle: pagination budget exhausted")
                    break
            else:
                payload = await asyncio.to_thread(fetch_json, url, self.settings)
            page_jobs, total = parse_requisitions(payload, host, lang, site)
            new_jobs = [job for job in page_jobs if job.external_id not in seen]
            seen.update(job.external_id or "" for job in new_jobs)
            jobs.extend(new_jobs)
            if not new_jobs:
                break
            if total is not None and len(seen) >= total:
                break
            if total is None and len(page_jobs) < PAGE_SIZE:
                break
        else:
            logger.info("oracle: hit MAX_PAGES=%d cap for %s/%s", MAX_PAGES, host, site)
            mark_partial(f"oracle: hit MAX_PAGES={MAX_PAGES} cap")

        partial_scope = getattr(company, "audio_scope", None) == "partial"
        fetch_list = _prioritize_detail_jobs(
            jobs, MAX_DETAIL_FETCHES, partial_scope=partial_scope
        )
        semaphore = asyncio.Semaphore(
            min(self.settings.http_concurrency, DETAIL_CONCURRENCY)
        )
        counts = {"enriched": 0, "budget_skipped": 0}
        if fetch_list:
            await asyncio.gather(
                *(
                    self._describe(job, host, site, semaphore, deadline, counts)
                    for job in fetch_list
                )
            )
        if counts["budget_skipped"] > 0:
            logger.info(
                "oracle: enrichment budget exhausted for %s/%s, enriched %d/%d jobs",
                host,
                site,
                counts["enriched"],
                len(fetch_list),
            )
        return jobs

    async def _describe(
        self,
        job: RawJob,
        host: str,
        site: str,
        semaphore: asyncio.Semaphore,
        deadline: Optional[float] = None,
        counts: Optional[dict[str, int]] = None,
    ) -> None:
        if not job.external_id:
            return
        url = API_ROOT.format(host=host) + DETAIL_PATH.format(
            job_id=quote(job.external_id, safe=""), site=quote(site, safe="")
        )
        async with semaphore:
            remaining: Optional[float] = None
            if deadline is not None:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    if counts is not None:
                        counts["budget_skipped"] += 1
                    return
            try:
                coro = asyncio.to_thread(fetch_json, url, self.settings)
                payload = (
                    await asyncio.wait_for(coro, timeout=remaining)
                    if remaining is not None
                    else await coro
                )
            except asyncio.TimeoutError:
                if counts is not None:
                    counts["budget_skipped"] += 1
                return
            except Exception as exc:
                logger.warning("oracle: detail fetch failed for %s: %s", job.url, exc)
                return
        apply_detail(job, payload)
        if counts is not None:
            counts["enriched"] += 1


def _prioritize_detail_jobs(
    jobs: list[RawJob], limit: int, partial_scope: bool = False
) -> list[RawJob]:
    audio = [job for job in jobs if AUDIO_TITLE_RE.search(job.title)]
    if partial_scope:
        return audio[:limit]
    others = [job for job in jobs if not AUDIO_TITLE_RE.search(job.title)]
    return (audio + others)[:limit]


def parse_requisitions(
    payload: Any, host: str, lang: str, site: str
) -> tuple[list[RawJob], int | None]:
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ScrapeError("Unexpected oracle payload: items is not a list")
    if not items:
        return [], 0
    search = items[0] if isinstance(items[0], dict) else {}
    rows = search.get("requisitionList")
    if not isinstance(rows, list):
        raise ScrapeError("Unexpected oracle payload: requisitionList is not a list")
    total = search.get("TotalJobsCount")
    jobs: list[RawJob] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        job_id = str(row.get("Id") or "").strip()
        title = str(row.get("Title") or "").strip()
        if not job_id or not title:
            continue
        location = _format_locations(row)
        workplace = str(row.get("WorkplaceTypeCode") or "").upper()
        jobs.append(
            RawJob(
                title=title,
                url=JOB_URL.format(host=host, lang=lang, site=site, job_id=job_id),
                external_id=job_id,
                location=location,
                description=row.get("ShortDescriptionStr") or None,
                posted_date=parse_date(row.get("PostedDate")),
                remote_hint=workplace == "ORA_REMOTE" or "REMOTE" in workplace,
            )
        )
    return jobs, total if isinstance(total, int) else None


def _format_locations(row: dict[str, Any]) -> str | None:
    places: list[str] = []
    primary = str(row.get("PrimaryLocation") or "").strip()
    if primary:
        places.append(primary)
    for key in ("secondaryLocations", "otherWorkLocations"):
        extra = row.get(key)
        if not isinstance(extra, list):
            continue
        for entry in extra[:20]:
            if isinstance(entry, dict):
                name = str(entry.get("Name") or entry.get("LocationName") or "").strip()
                if name and name not in places:
                    places.append(name)
            elif isinstance(entry, str) and entry.strip() and entry.strip() not in places:
                places.append(entry.strip())
    return "; ".join(places) or None


def apply_detail(job: RawJob, payload: Any) -> None:
    description = parse_detail_description(payload)
    if description:
        job.description = description
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return
    detail = items[0]
    if not job.job_type:
        schedule = (
            detail.get("JobSchedule")
            or detail.get("WorkerType")
            or detail.get("ContractType")
        )
        if isinstance(schedule, str) and schedule.strip():
            job.job_type = schedule.strip()
    workplace = str(detail.get("WorkplaceTypeCode") or "").upper()
    if workplace == "ORA_REMOTE" or "REMOTE" in workplace:
        job.remote_hint = True


def parse_detail_description(payload: Any) -> str | None:
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return None
    detail = items[0]
    parts = [str(detail.get(field) or "").strip() for field in DESCRIPTION_FIELDS]
    text = "\n".join(part for part in parts if part)
    return text or None
