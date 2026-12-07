from __future__ import annotations

import asyncio
import json
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    ScrapeError,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import fetch_html, parse_date, post_json

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<host>recruiting\d{0,2}\.ultipro\.com|[a-z0-9-]{1,63}\.rec\.pro\.ukg\.net)/"
    r"(?P<tenant>[A-Za-z0-9]{1,64})/JobBoard/"
    r"(?P<board>[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})",
    re.IGNORECASE,
)

SEARCH_URL = "https://{host}/{tenant}/JobBoard/{board}/JobBoardView/LoadSearchResults"
DETAIL_URL = (
    "https://{host}/{tenant}/JobBoard/{board}/OpportunityDetail"
    "?opportunityId={opportunity_id}"
)

PAGE_SIZE = 100
MAX_PAGES = 10
MAX_DETAIL_FETCHES = 100
DETAIL_CONCURRENCY = 8
ENRICHMENT_BUDGET_FRACTION = 0.85
DETAIL_MARKER = "CandidateOpportunityDetail("
MIN_ANNUAL_SALARY = 10000
MAX_ANNUAL_SALARY = 2000000
MAX_HOURLY_RATE = 500
HOURS_PER_YEAR = 2080

LOCATION_SEPARATOR = "; "


class UltiproScraper(BaseScraper):
    name = "ultipro"

    def can_handle(self, company: Company) -> bool:
        if company.ats_type == "ultipro":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = URL_PATTERN.match(url.strip())
        if not match:
            return None
        return f"{match.group('tenant')}/{match.group('board')}"

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        careers_url = (company.careers_url or "").strip()
        parsed = urlparse(careers_url)
        host = parsed.netloc
        if not host:
            raise ScrapeError(f"No ultipro host in {company.careers_url}")
        slug = company.ats_slug or self.extract_slug(careers_url)
        if not slug or "/" not in slug:
            raise ScrapeError(f"No ultipro slug in {company.careers_url}")
        tenant, board = slug.split("/", 1)
        query = (parse_qs(parsed.query).get("q") or [""])[0]

        search_url = SEARCH_URL.format(host=host, tenant=tenant, board=board)
        collected = listing()
        seen_ids: set[str] = set()
        raw_seen = 0
        total_count: int | None = None
        for page_index in range(MAX_PAGES):
            payload = _build_payload(query, page_index * PAGE_SIZE)
            response = await asyncio.to_thread(
                post_json, search_url, payload, self.settings
            )
            try:
                page_jobs = parse_opportunities(response, host, tenant, board)
            except ValueError as exc:
                raise ScrapeError(
                    f"Unexpected ultipro search response for "
                    f"{tenant}/{board} page={page_index}: {exc}"
                ) from exc
            opportunities = response["opportunities"]
            if not opportunities:
                break
            for job in page_jobs:
                key = job.external_id or job.url
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                collected.append(job)
            raw_seen += len(opportunities)
            count = response.get("totalCount")
            if isinstance(count, int):
                total_count = count
            if isinstance(total_count, int) and raw_seen >= total_count:
                break
            if len(opportunities) < PAGE_SIZE:
                break
        else:
            logger.info("ultipro: hit MAX_PAGES=%d cap for %s/%s", MAX_PAGES, tenant, board)
            mark_partial(f"ultipro: hit MAX_PAGES={MAX_PAGES} cap")

        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        await self._enrich_details(collected, company, deadline)
        return collected

    async def _enrich_details(
        self, jobs: list[RawJob], company: Company, deadline: float
    ) -> None:
        if not jobs:
            return
        if getattr(company, "audio_scope", "native") == "native":
            fetch_list = jobs[:MAX_DETAIL_FETCHES]
        else:
            audio = [job for job in jobs if AUDIO_TITLE_RE.search(job.title)]
            rest = [job for job in jobs if not AUDIO_TITLE_RE.search(job.title)]
            fetch_list = (audio + rest)[:MAX_DETAIL_FETCHES]
        semaphore = asyncio.Semaphore(min(self.settings.http_concurrency, DETAIL_CONCURRENCY))

        async def fetch_one(job: RawJob) -> None:
            async with semaphore:
                if monotonic() >= deadline:
                    return
                try:
                    detail_html = await asyncio.to_thread(fetch_html, job.url, self.settings)
                except Exception as exc:
                    logger.warning("ultipro: detail fetch failed for %s: %s", job.url, exc)
                    return
            detail = extract_opportunity_detail(detail_html)
            if detail is not None:
                apply_opportunity_detail(job, detail)

        await asyncio.gather(*(fetch_one(job) for job in fetch_list))


def _build_payload(query: str, skip: int) -> dict[str, Any]:
    return {
        "opportunitySearch": {
            "Top": PAGE_SIZE,
            "Skip": skip,
            "QueryString": query,
            "OrderBy": [{"Value": "postedDateDesc"}],
            "Filters": [],
        }
    }


def parse_opportunities(payload: Any, host: str, tenant: str, board: str) -> list[RawJob]:
    if not isinstance(payload, dict):
        raise ValueError("Unexpected ultipro payload: expected a dict")
    opportunities = payload.get("opportunities")
    if not isinstance(opportunities, list):
        raise ValueError("Unexpected ultipro payload: opportunities is not a list")
    jobs: list[RawJob] = []
    for item in opportunities:
        job = _parse_opportunity(item, host, tenant, board)
        if job is not None:
            jobs.append(job)
    return jobs


def _parse_opportunity(item: Any, host: str, tenant: str, board: str) -> RawJob | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("Title") or "").strip()
    opportunity_id = item.get("Id")
    if not title or not opportunity_id:
        return None
    url = DETAIL_URL.format(
        host=host, tenant=tenant, board=board, opportunity_id=opportunity_id
    )
    description = item.get("BriefDescription")
    description = (
        description if isinstance(description, str) and description.strip() else None
    )
    job_type = "full-time" if item.get("FullTime") is True else None
    return RawJob(
        title=title,
        url=url,
        external_id=str(opportunity_id),
        location=format_location(item.get("Locations")),
        description=description,
        job_type=job_type,
        posted_date=parse_date(item.get("PostedDate")),
    )


def format_location(locations: Any) -> str | None:
    if not isinstance(locations, list) or not locations:
        return None
    entries = [_format_location_entry(loc) for loc in locations]
    joined = [entry for entry in entries if entry]
    return LOCATION_SEPARATOR.join(joined) if joined else None


def _format_location_entry(location: Any) -> str | None:
    if not isinstance(location, dict):
        return None
    address = location.get("Address")
    if isinstance(address, dict):
        formatted = _format_address(address)
        if formatted:
            return formatted
    localized = location.get("LocalizedDescription")
    return str(localized).strip() or None if localized else None


def _format_address(address: dict[str, Any]) -> str | None:
    parts: list[str] = []
    city = address.get("City")
    if city:
        parts.append(str(city))
    state = address.get("State")
    state_val = (
        (state.get("Code") or state.get("Name")) if isinstance(state, dict) else None
    )
    if state_val:
        parts.append(str(state_val))
    country = address.get("Country")
    country_val = (
        (country.get("Code") or country.get("Name"))
        if isinstance(country, dict)
        else None
    )
    if country_val:
        parts.append(str(country_val))
    return ", ".join(parts) if parts else None


def extract_opportunity_detail(html_text: str) -> dict[str, Any] | None:
    idx = html_text.find(DETAIL_MARKER)
    if idx == -1:
        return None
    brace = html_text.find("{", idx + len(DETAIL_MARKER))
    if brace == -1:
        return None
    decoder = json.JSONDecoder(strict=False)
    try:
        parsed, _ = decoder.raw_decode(html_text, brace)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def apply_opportunity_detail(job: RawJob, detail: dict[str, Any]) -> None:
    description = detail.get("Description")
    if isinstance(description, str) and description.strip():
        if not job.description or len(description.strip()) > len(job.description):
            job.description = description.strip()
    if not job.location:
        job.location = format_location(detail.get("Locations"))
    if not job.job_type and detail.get("FullTime") is True:
        job.job_type = "full-time"
    if job.posted_date is None:
        job.posted_date = parse_date(detail.get("PostedDate"))
    location_type = detail.get("JobLocationType")
    if isinstance(location_type, str) and "remote" in location_type.lower():
        job.remote_hint = True
    if job.salary_min is None and job.salary_max is None:
        sal_min, sal_max, currency = _extract_salary(detail)
        if sal_min is not None or sal_max is not None:
            job.salary_min = sal_min
            job.salary_max = sal_max
            job.salary_currency = currency


def _extract_salary(detail: dict[str, Any]) -> tuple[int | None, int | None, str | None]:
    currency = (
        _clean_currency(detail.get("CompensationCurrencyCode"))
        or _clean_currency(detail.get("PayRangeCurrencyCode"))
        or _clean_currency(detail.get("CompensationCurrency"))
    )
    annual = _pair(
        detail.get("CompensationAnnualMinimum"),
        detail.get("CompensationAnnualMaximum"),
        hourly=False,
    )
    if annual is not None:
        return annual[0], annual[1], currency or "USD"
    hourly = _pair(
        detail.get("CompensationHourlyMinimum"),
        detail.get("CompensationHourlyMaximum"),
        hourly=True,
    )
    if hourly is not None:
        return hourly[0], hourly[1], currency or "USD"
    pay_range = detail.get("PayRange")
    if isinstance(pay_range, dict):
        is_hourly = detail.get("Salaried") is False
        ranged = _pair(
            pay_range.get("PayRangeMinimum"),
            pay_range.get("PayRangeMaximum"),
            hourly=is_hourly,
        )
        if ranged is not None:
            return ranged[0], ranged[1], currency or "USD"
    return None, None, None


def _pair(
    raw_min: Any, raw_max: Any, hourly: bool
) -> tuple[int | None, int | None] | None:
    lo = _to_annual(raw_min, hourly)
    hi = _to_annual(raw_max, hourly)
    if lo is None and hi is None:
        return None
    if lo is not None and hi is not None and hi < lo:
        lo, hi = hi, lo
    return lo, hi


def _to_annual(value: Any, hourly: bool) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    amount = float(value)
    if amount <= 0:
        return None
    if hourly and amount <= MAX_HOURLY_RATE:
        amount *= HOURS_PER_YEAR
    rounded = int(round(amount))
    if MIN_ANNUAL_SALARY <= rounded <= MAX_ANNUAL_SALARY:
        return rounded
    return None


def _clean_currency(value: Any) -> str | None:
    if isinstance(value, str) and len(value.strip()) == 3 and value.strip().isalpha():
        return value.strip().upper()
    return None
