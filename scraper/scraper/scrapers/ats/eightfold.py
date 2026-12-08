from __future__ import annotations

import asyncio
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote, urljoin, urlparse

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import (
    BaseScraper,
    RateLimitedError,
    RawJob,
    ScrapeError,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import FetchError, fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<slug>[a-z0-9-]{1,63})\.eightfold\.ai",
    re.IGNORECASE,
)

SEARCH_PATH = "/api/pcsx/search"
DETAIL_PATH = "/api/pcsx/position_details"

MAX_PAGES = 20
MAX_DETAIL_FETCHES = 100
ENRICHMENT_BUDGET_FRACTION = 0.70
DETAIL_CONCURRENCY = 6
SEARCH_CONCURRENCY = 2
RATE_LIMIT_STATUS = 429
RATE_LIMIT_BACKOFF_SECONDS = (5.0, 15.0)

SPECIAL_SECOND_LEVEL_LABELS = frozenset({"co", "com", "net", "org", "ac", "gov", "edu"})


def registrable_domain(host: str) -> str:
    cleaned = host.strip().lower().rstrip(".")
    labels = cleaned.split(".")
    if len(labels) <= 2:
        return cleaned
    second_last = labels[-2]
    last = labels[-1]
    if second_last in SPECIAL_SECOND_LEVEL_LABELS and len(last) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_rate_limited(exc: BaseException) -> bool:
    return isinstance(exc, FetchError) and exc.status == RATE_LIMIT_STATUS


class EightfoldScraper(BaseScraper):
    name = "eightfold"

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self._search_slots: asyncio.Semaphore | None = None
        self._detail_slots: asyncio.Semaphore | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _slots(self, kind: str) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop = loop
            self._search_slots = None
            self._detail_slots = None
        if kind == "search":
            if self._search_slots is None:
                self._search_slots = asyncio.Semaphore(SEARCH_CONCURRENCY)
            return self._search_slots
        if self._detail_slots is None:
            self._detail_slots = asyncio.Semaphore(
                min(self.settings.http_concurrency, DETAIL_CONCURRENCY)
            )
        return self._detail_slots

    async def _get_json(self, url: str, kind: str) -> Any:
        async with self._slots(kind):
            return await asyncio.to_thread(fetch_json, url, self.settings)

    async def _search_page(self, url: str) -> Any:
        for delay in (*RATE_LIMIT_BACKOFF_SECONDS, None):
            try:
                return await self._get_json(url, "search")
            except FetchError as exc:
                if not is_rate_limited(exc):
                    raise
                if delay is None:
                    raise RateLimitedError(
                        f"eightfold rate limited (HTTP 429) after "
                        f"{len(RATE_LIMIT_BACKOFF_SECONDS)} retries: {url}"
                    ) from exc
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "eightfold":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        parsed = urlparse(url.strip())
        query_domain = (parse_qs(parsed.query).get("domain") or [""])[0].strip()
        if query_domain:
            return query_domain
        if not parsed.netloc:
            return None
        match = URL_PATTERN.match(url.strip())
        if match:
            return f"{match.group('slug').lower()}.com"
        return registrable_domain(parsed.netloc)

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        deadline = monotonic() + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        careers_url = (company.careers_url or "").strip()
        parsed = urlparse(careers_url)
        host = parsed.netloc
        if not host:
            raise ScrapeError(f"No eightfold host in {company.careers_url}")
        query_params = parse_qs(parsed.query)
        url_domain = (query_params.get("domain") or [""])[0].strip()
        domain = (
            company.ats_slug
            or url_domain
            or self.extract_slug(careers_url)
            or registrable_domain(host)
        )
        query = (query_params.get("query") or [""])[0]

        collected = listing()
        seen_ids: set[str] = set()
        total_seen = 0
        start = 0
        for page_index in range(MAX_PAGES):
            url = (
                f"https://{host}{SEARCH_PATH}?domain={quote(domain)}"
                f"&query={quote(query)}&location=&start={start}&sort_by=relevance"
            )
            if page_index > 0:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    logger.info(
                        "eightfold: pagination budget exhausted for domain=%s at page=%d",
                        domain,
                        page_index,
                    )
                    mark_partial("eightfold: pagination budget exhausted")
                    break
                try:
                    payload = await asyncio.wait_for(
                        self._search_page(url), timeout=remaining
                    )
                except asyncio.TimeoutError:
                    logger.info(
                        "eightfold: pagination timed out at deadline for domain=%s at page=%d",
                        domain,
                        page_index,
                    )
                    mark_partial("eightfold: pagination budget exhausted")
                    break
            else:
                payload = await self._search_page(url)
            try:
                page_jobs = parse_positions(payload, host)
            except ValueError as exc:
                raise ScrapeError(
                    f"Unexpected eightfold search response for domain="
                    f"{domain} page={page_index}: {exc}"
                ) from exc
            data = payload["data"]
            page_positions = data["positions"]
            if not page_positions:
                break
            for job in page_jobs:
                key = job.external_id or job.url
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                collected.append(job)
            total_seen += len(page_positions)
            count = data.get("count")
            start += len(page_positions)
            if isinstance(count, int) and total_seen >= count:
                break
        else:
            mark_partial(f"eightfold: hit MAX_PAGES={MAX_PAGES} cap")

        partial_scope = getattr(company, "audio_scope", None) == "partial"
        await self._enrich_descriptions(
            collected, host, domain, deadline, partial_scope=partial_scope
        )
        return collected

    async def _enrich_descriptions(
        self,
        jobs: list[RawJob],
        host: str,
        domain: str,
        deadline: float,
        partial_scope: bool = False,
    ) -> None:
        fetch_list = _select_detail_jobs(jobs, partial_scope, MAX_DETAIL_FETCHES)
        if not fetch_list:
            return
        timeout = deadline - monotonic()
        if timeout <= 0:
            logger.info(
                "eightfold: enrichment budget exhausted for %s, enriched 0/%d jobs",
                domain,
                len(fetch_list),
            )
            return
        throttled = False
        counts = {"enriched": 0, "budget_skipped": 0}

        async def fetch_one(job: RawJob) -> None:
            nonlocal throttled
            if not job.external_id or throttled:
                return
            async with self._slots("detail"):
                if throttled:
                    return
                remaining = deadline - monotonic()
                if remaining <= 0:
                    counts["budget_skipped"] += 1
                    return
                try:
                    detail = await asyncio.wait_for(
                        asyncio.to_thread(
                            fetch_json,
                            f"https://{host}{DETAIL_PATH}?position_id="
                            f"{quote(job.external_id)}&domain={quote(domain)}&hl=en",
                            self.settings,
                        ),
                        timeout=remaining,
                    )
                except asyncio.TimeoutError:
                    counts["budget_skipped"] += 1
                    return
                except Exception as exc:
                    if is_rate_limited(exc):
                        throttled = True
                    return
            job.description = _extract_description(detail)
            counts["enriched"] += 1

        try:
            await asyncio.wait_for(
                asyncio.gather(*(fetch_one(j) for j in fetch_list)),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            counts["budget_skipped"] = max(
                counts["budget_skipped"], len(fetch_list) - counts["enriched"]
            )
        if counts["budget_skipped"] > 0:
            logger.info(
                "eightfold: enrichment budget exhausted for %s, enriched %d/%d jobs",
                domain,
                counts["enriched"],
                len(fetch_list),
            )


def _select_detail_jobs(
    jobs: list[RawJob], partial_scope: bool, limit: int = MAX_DETAIL_FETCHES
) -> list[RawJob]:
    audio = [job for job in jobs if AUDIO_TITLE_RE.search(job.title)]
    if partial_scope:
        return audio[:limit]
    others = [job for job in jobs if not AUDIO_TITLE_RE.search(job.title)]
    return (audio + others)[:limit]


def parse_positions(payload: Any, host: str) -> list[RawJob]:
    if not isinstance(payload, dict):
        raise ValueError("Unexpected eightfold payload: expected a dict")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("Unexpected eightfold payload: missing data")
    positions = data.get("positions")
    if not isinstance(positions, list):
        raise ValueError("Unexpected eightfold data: positions is not a list")
    jobs: list[RawJob] = []
    for item in positions:
        job = _parse_position(item, host)
        if job is not None:
            jobs.append(job)
    return jobs


def _parse_position(item: Any, host: str) -> RawJob | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("name") or "").strip()
    position_url = str(item.get("positionUrl") or "").strip()
    url = urljoin(f"https://{host}/", position_url) if position_url else ""
    if not title or not url:
        return None
    locations = item.get("locations")
    clean_locs = (
        list(dict.fromkeys(str(loc).strip() for loc in locations if loc and str(loc).strip()))
        if isinstance(locations, list)
        else []
    )
    location = "; ".join(clean_locs) if clean_locs else None
    position_id = item.get("id")
    external_id = str(position_id) if position_id is not None else None
    work_option = str(item.get("workLocationOption") or "").strip().lower()
    return RawJob(
        title=title,
        url=url,
        external_id=external_id,
        location=location,
        description=None,
        job_type=None,
        posted_date=parse_date(item.get("postedTs")),
        remote_hint=work_option == "remote",
    )


def _extract_description(detail: Any) -> str | None:
    if not isinstance(detail, dict):
        return None
    data = detail.get("data")
    if not isinstance(data, dict):
        return None
    description = data.get("jobDescription")
    return description if isinstance(description, str) and description.strip() else None
