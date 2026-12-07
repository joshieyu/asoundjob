from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode, urlsplit

from scraper.countries import detect_country
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    ScrapeError,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

JOBSYN_HOSTS: frozenset[str] = frozenset({"stantec.jobs"})

API_URL = "https://prod-search-api.jobsyn.org/api/v1/google-talent/search"
PAGE_SIZE = 50
MAX_PAGES = 20
EMP_TYPE_MAP = {
    "FULL_TIME": "full-time",
    "PART_TIME": "part-time",
    "CONTRACTOR": "contract",
    "CONTRACT": "contract",
    "TEMPORARY": "temporary",
    "INTERN": "internship",
    "VOLUNTEER": "volunteer",
}
COMP_UNIT_MULTIPLIERS = {
    "YEARLY": 1,
    "HOURLY": 2080,
}
MIN_ANNUAL_SALARY = 10_000
MAX_ANNUAL_SALARY = 5_000_000


class JobsynScraper(BaseScraper):
    name = "jobsyn"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "jobsyn":
            return True
        if not company.careers_url:
            return False
        return normalize_host(company.careers_url.strip()) in JOBSYN_HOSTS

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        careers_url = (company.careers_url or "").strip()
        host = normalize_host(careers_url)
        if not host:
            raise ScrapeError(f"No jobsyn host in {company.careers_url}")
        collected = listing()
        items: list[dict[str, Any]] = []
        for query in extract_queries(careers_url):
            await self._search(host, query, items, collected)
        grouped = group_jobs(items, host)
        collected[:] = grouped
        return collected

    async def _search(
        self,
        host: str,
        query: str,
        items: list[dict[str, Any]],
        collected: list[RawJob],
    ) -> None:
        headers = {"x-origin": host}
        for page in range(1, MAX_PAGES + 1):
            url = build_api_url(query, page)
            payload = await asyncio.to_thread(
                fetch_json, url, self.settings, None, headers
            )
            page_items, has_more = parse_page(payload, url)
            items.extend(page_items)
            collected[:] = group_jobs(items, host)
            if not has_more or not page_items:
                return
        logger.info(
            "jobsyn: hit MAX_PAGES=%d cap for %s q=%r, jobs may be truncated",
            MAX_PAGES, host, query,
        )
        mark_partial(f"jobsyn: hit MAX_PAGES={MAX_PAGES} cap")


def normalize_host(url: str) -> str:
    netloc = urlsplit(url).netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def extract_queries(url: str) -> list[str]:
    values = parse_qs(urlsplit(url).query).get("q") or []
    queries: list[str] = []
    for value in values:
        query = value.strip()
        if query and query not in queries:
            queries.append(query)
    return queries or [""]


def build_api_url(query: str, page: int) -> str:
    params: dict[str, Any] = {"page": page, "num_items": PAGE_SIZE}
    if query:
        params["q"] = query
    return f"{API_URL}?{urlencode(params)}"


def parse_page(payload: Any, url: str) -> tuple[list[dict[str, Any]], bool]:
    if not isinstance(payload, dict):
        raise ScrapeError(f"Unexpected jobsyn payload from {url}: expected a dict")
    jobs_raw = payload.get("jobs")
    if not isinstance(jobs_raw, list):
        raise ScrapeError(f"Unexpected jobsyn payload from {url}: jobs is not a list")
    items: list[dict[str, Any]] = []
    for wrapper in jobs_raw:
        if not isinstance(wrapper, dict):
            continue
        if isinstance(wrapper.get("job"), dict):
            items.append(wrapper["job"])
        elif isinstance(wrapper.get("guid"), str):
            items.append(_from_solr(wrapper))
    pagination = payload.get("pagination")
    has_more = isinstance(pagination, dict) and pagination.get("has_more_pages") is True
    return items, has_more


def group_jobs(items: list[dict[str, Any]], host: str) -> list[RawJob]:
    grouped: dict[str, RawJob] = {}
    locations: dict[str, list[str]] = {}
    seen: set[str] = set()
    for item in items:
        guid = item.get("requisitionId")
        title = item.get("title")
        if not isinstance(guid, str) or not guid or guid in seen:
            continue
        if not isinstance(title, str) or not title.strip():
            continue
        seen.add(guid)
        attributes = item.get("customAttributes")
        attributes = attributes if isinstance(attributes, dict) else {}
        key = _attribute(attributes, "reqid") or guid
        location = _best_location(attributes, item)
        if key not in grouped:
            salary_min, salary_max, salary_currency = _compensation(
                item.get("compensationInfo")
            )
            grouped[key] = RawJob(
                title=title.strip(),
                url=_job_url(host, attributes, guid),
                external_id=key,
                description=item.get("description"),
                job_type=_employment_type(item.get("employmentTypes")),
                posted_date=parse_date(
                    item.get("postingPublishTime") or item.get("postingCreateTime")
                ),
                salary_min=salary_min,
                salary_max=salary_max,
                salary_currency=salary_currency,
            )
            locations[key] = []
        if location and location not in locations[key]:
            locations[key].append(location)
    for key, job in grouped.items():
        job.location = "; ".join(locations[key]) or None
    return list(grouped.values())


def _best_location(attributes: dict[str, Any], item: dict[str, Any]) -> str | None:
    city = _attribute(attributes, "city_display")
    address = _first_address(item)
    if city and detect_country(city) is not None:
        return city
    return address or city


def _employment_type(value: Any) -> str | None:
    if not isinstance(value, list):
        return None
    for entry in value:
        mapped = EMP_TYPE_MAP.get(str(entry).strip().upper())
        if mapped:
            return mapped
    return None


def _compensation(value: Any) -> tuple[int | None, int | None, str | None]:
    if not isinstance(value, dict):
        return None, None, None
    entries = value.get("entries")
    if not isinstance(entries, list):
        return None, None, None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        unit = str(entry.get("unit") or "").strip().upper()
        multiplier = COMP_UNIT_MULTIPLIERS.get(unit)
        if multiplier is None:
            continue
        comp_range = entry.get("range")
        if isinstance(comp_range, dict):
            low, cur1 = _money(comp_range.get("minCompensation"), multiplier)
            high, cur2 = _money(comp_range.get("maxCompensation"), multiplier)
            currency = cur1 or cur2
        else:
            low, currency = _money(entry.get("amount"), multiplier)
            high = None
        if low is None and high is None:
            continue
        if low is not None and high is not None and high < low:
            continue
        return low, high, currency
    return None, None, None


def _money(obj: Any, multiplier: int) -> tuple[int | None, str | None]:
    if not isinstance(obj, dict):
        return None, None
    raw_units = obj.get("units")
    if raw_units is None or isinstance(raw_units, bool):
        return None, None
    try:
        units = float(raw_units)
    except (TypeError, ValueError):
        return None, None
    if units <= 0:
        return None, None
    annual = int(round(units * multiplier))
    if not (MIN_ANNUAL_SALARY <= annual <= MAX_ANNUAL_SALARY):
        return None, None
    code = obj.get("currencyCode")
    currency = code.strip().upper() if isinstance(code, str) and code.strip() else None
    return annual, currency


def _from_solr(doc: dict[str, Any]) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    for name, field in (("reqid", "reqid"), ("city_display", "location_exact")):
        value = doc.get(field)
        if isinstance(value, (str, int)) and str(value).strip():
            attributes[name] = {"stringValues": [str(value).strip()]}
    return {
        "requisitionId": doc["guid"],
        "title": doc.get("title_exact") or doc.get("title"),
        "description": doc.get("description"),
        "postingPublishTime": doc.get("date_new") or doc.get("date_added"),
        "customAttributes": attributes,
    }


def _attribute(attributes: dict[str, Any], name: str) -> str | None:
    entry = attributes.get(name)
    if not isinstance(entry, dict):
        return None
    values = entry.get("stringValues")
    if isinstance(values, list) and values and isinstance(values[0], str):
        return values[0].strip() or None
    return None


def _first_address(item: dict[str, Any]) -> str | None:
    addresses = item.get("addresses")
    if isinstance(addresses, list) and addresses and isinstance(addresses[0], str):
        return addresses[0].strip() or None
    return None


def _job_url(host: str, attributes: dict[str, Any], guid: str) -> str:
    city = _attribute(attributes, "city_display_slug")
    title = _attribute(attributes, "title_slug")
    if city and title:
        return f"https://{host}/{city}/{title}/{guid}/job/"
    return f"https://{host}/{guid}/job/"
