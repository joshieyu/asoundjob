from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from scraper.countries import detect_country
from scraper.scrapers.base import (
    BaseScraper,
    RateLimitedError,
    RawJob,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import (
    FetchError,
    _send,
    extract_query,
    parse_date,
)

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<tenant>[a-z0-9-]{1,63})\.(?P<dc>wd\d{1,3})\.myworkdayjobs\.com"
    r"(?:/[a-z]{2}(?:-[a-z]{2})?)?/(?P<site>[^/?#]{1,120})",
    re.IGNORECASE,
)

SITE_URL_PATTERN = re.compile(
    r"^https?://(?P<dc>wd\d{1,3})\.myworkdaysite\.com(?:/[a-z]{2}(?:-[a-z]{2})?)?"
    r"/recruiting/(?P<tenant>[a-z0-9-]{1,63})/(?P<site>[^/?#]{1,120})",
    re.IGNORECASE,
)

HOST_WITH_DC_RE = re.compile(r"^[a-z0-9-]{1,63}\.wd\d{1,3}$", re.IGNORECASE)
LOCATION_COUNT_RE = re.compile(r"^\s{0,3}\d{1,4}\s{1,3}Locations?\s{0,3}$", re.IGNORECASE)
MAX_EXTRA_LOCATIONS = 20

LIST_BODY = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""}
PAGE_SIZE = 20
MAX_PAGES = 50
MAX_DETAIL_FETCHES = 100
DETAIL_CONCURRENCY = 12
ENRICHMENT_BUDGET_FRACTION = 0.85

AUDIO_TITLE_RE = re.compile(
    r"(audio|sound|acoustic|dsp|transducer|microphone|loudspeaker|speaker|"
    r"headphone|noise|vibration|nvh|music|recording|mixing|mastering|"
    r"speech|voice|hearing|cochlear|sonar|ultrasound|signal\s+processing|"
    r"spatial|immersive|dolby|broadcast|foley|dubbing|"
    r"live sound|foh|monitor|amplifier|codec|juce|plugin|synth)",
    re.IGNORECASE,
)

WORKDAY_FACET_KEYS = frozenset(
    {
        "locationCountry",
        "locations",
        "locationHierarchy1",
        "locationHierarchy2",
        "primaryLocation",
        "jobFamilyGroup",
        "jobFamily",
        "timeType",
        "workerSubType",
        "remoteType",
        "locationRemoteFlag",
        "skills",
        "distance",
    }
)
WORKDAY_IGNORED_PARAMS = frozenset(
    {
        "q",
        "searchtext",
        "query",
        "keywords",
        "offset",
        "limit",
        "lang",
        "locale",
        "source",
        "shared_id",
        "referralcode",
    }
)
WORKDAY_FACET_ID_RE = re.compile(r"^[0-9a-fA-F]{32}$")

RELATIVE_DATE_RE = re.compile(
    r"posted\s{1,3}(?:(?P<today>today)|"
    r"(?P<yesterday>yesterday)|"
    r"(?P<days>\d{1,3})\s{1,3}day(?:s)?\s{1,3}ago|"
    r"(?P<weeks>\d{1,2})\s{1,3}week(?:s)?\s{1,3}ago|"
    r"(?P<hours>\d{1,3})\s{1,3}hour(?:s)?\s{1,3}ago)",
    re.IGNORECASE,
)


class WorkdayScraper(BaseScraper):
    name = "workday"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "workday":
            return True
        if not company.careers_url:
            return False
        return match_board_url(company.careers_url) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = match_board_url(url)
        if not match:
            return None
        tenant = match.group("tenant")
        site = match.group("site").rstrip("/")
        if site.lower() == "jobs":
            return None
        return f"{tenant}.{match.group('dc')}/{site}"

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No workday slug in {company.careers_url}")
        host, site = slug.split("/", 1)
        tenant = host.split(".")[0]
        base = _build_base(company.careers_url or "", host)
        query = extract_query(company.careers_url or "")
        facets = extract_facets(company.careers_url or "")
        jobs = await self._fetch_all(base, tenant, site, query, facets)
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        should_fetch_details = company.audio_scope == "native"
        await self._fetch_descriptions(
            base, tenant, site, jobs, should_fetch_details, deadline
        )
        return jobs

    async def _fetch_all(
        self,
        base: str,
        tenant: str,
        site: str,
        query: str = "",
        facets: dict[str, list[str]] | None = None,
    ) -> list[RawJob]:
        jobs = listing()
        offset = 0
        total: int | None = None
        applied_facets = facets or {}
        for page_index in range(MAX_PAGES):
            body = {
                **LIST_BODY,
                "appliedFacets": applied_facets,
                "offset": offset,
                "searchText": query,
            }
            url = f"{base}/wday/cxs/{tenant}/{site}/jobs"
            data = await asyncio.to_thread(
                _post_json, url, body, self.settings
            )
            postings = data.get("jobPostings")
            if not isinstance(postings, list):
                raise FetchError(f"Unexpected workday payload from {url}: missing jobPostings")
            if not postings:
                break
            for item in postings:
                if not isinstance(item, dict):
                    continue
                parsed = _parse_list_item(item, base, site, tenant)
                if parsed:
                    jobs.append(parsed)
            page_total = data.get("total", 0)
            if total is None and isinstance(page_total, int) and page_total:
                total = page_total
            offset += len(postings)
            if (total is not None and offset >= total) or len(postings) < PAGE_SIZE:
                break
            if page_index == MAX_PAGES - 1:
                logger.info(
                    "workday: hit MAX_PAGES=%d cap for %s/%s, jobs may be truncated",
                    MAX_PAGES, tenant, site,
                )
                mark_partial(f"workday: hit MAX_PAGES={MAX_PAGES} cap")
        return jobs

    async def _fetch_descriptions(
        self,
        base: str,
        tenant: str,
        site: str,
        jobs: list[RawJob],
        force_all: bool,
        deadline: float | None = None,
    ) -> None:
        if force_all:
            fetch_list = jobs[:MAX_DETAIL_FETCHES]
        else:
            fetch_list = [
                j for j in jobs if AUDIO_TITLE_RE.search(j.title)
            ][:MAX_DETAIL_FETCHES]

        sem = asyncio.Semaphore(min(self.settings.http_concurrency, DETAIL_CONCURRENCY))
        counts = {"enriched": 0, "budget_skipped": 0}

        async def fetch_one(job: RawJob) -> None:
            if not job.external_id:
                return
            async with sem:
                if deadline is not None and monotonic() >= deadline:
                    counts["budget_skipped"] += 1
                    return
                try:
                    detail = await asyncio.to_thread(
                        _fetch_detail, base, tenant, site,
                        job.external_id, self.settings,
                    )
                    apply_detail(job, detail)
                    counts["enriched"] += 1
                except Exception:
                    pass

        await asyncio.gather(*(fetch_one(j) for j in fetch_list))
        if counts["budget_skipped"] > 0:
            logger.info(
                "workday: enrichment budget exhausted for %s/%s, enriched %d/%d jobs",
                tenant,
                site,
                counts["enriched"],
                len(fetch_list),
            )


def job_root(base: str, tenant: str, site: str) -> str:
    if base.lower().endswith(".myworkdaysite.com"):
        return f"{base}/recruiting/{tenant}/{site}"
    return f"{base}/{site}"


def match_board_url(url: str) -> re.Match[str] | None:
    cleaned = url.strip()
    return URL_PATTERN.match(cleaned) or SITE_URL_PATTERN.match(cleaned)


def extract_facets(url: str) -> dict[str, list[str]]:
    if not url:
        return {}
    params = parse_qs(urlsplit(url.strip()).query)
    facets: dict[str, list[str]] = {}
    for key, values in params.items():
        lowered = key.lower()
        if lowered in WORKDAY_IGNORED_PARAMS or lowered.startswith("utm_"):
            continue
        cleaned = [v.strip() for v in values if v and v.strip()]
        if not cleaned:
            continue
        if key in WORKDAY_FACET_KEYS or all(WORKDAY_FACET_ID_RE.match(v) for v in cleaned):
            facets[key] = cleaned
    return facets


def _build_base(url: str, host: str) -> str:
    site_match = SITE_URL_PATTERN.match(url.strip())
    if site_match:
        return f"https://{site_match.group('dc').lower()}.myworkdaysite.com"
    m = re.match(
        r"^(https?://[a-z0-9-]{1,63}\.wd\d{1,3}\.myworkdayjobs\.com)",
        url.strip(),
        re.IGNORECASE,
    )
    if m:
        return m.group(1)
    if HOST_WITH_DC_RE.match(host):
        return f"https://{host}.myworkdayjobs.com"
    return f"https://{host}.wd1.myworkdayjobs.com"


def _post_json(url: str, body: dict, settings) -> Any:
    response = _send(
        "POST",
        url,
        settings,
        None,
        json=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    if response.status_code == 429:
        raise RateLimitedError(f"HTTP 429 for {url}")
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code} for {url}", response.status_code)
    try:
        return response.json()
    except Exception as exc:
        raise FetchError(f"Invalid JSON from {url}: {exc}") from exc


def _fetch_detail(
    base: str, tenant: str, site: str, external_path: str, settings
) -> Any:
    url = f"{base}/wday/cxs/{tenant}/{site}{external_path}"
    response = _send(
        "GET",
        url,
        settings,
        None,
        headers={"Accept": "application/json"},
    )
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code} for {url}", response.status_code)
    return response.json()


def _parse_list_item(
    item: dict[str, Any], base: str, site: str, tenant: str = ""
) -> RawJob | None:
    title = (item.get("title") or "").strip()
    external_path = item.get("externalPath") or ""
    if not title or not external_path:
        return None
    url = f"{job_root(base, tenant, site)}{external_path}"
    job_type = _parse_time_type(item.get("timeType"))
    posted = _parse_relative_date(item.get("postedOn"))
    remote = _is_remote_type(item.get("remoteType"))
    return RawJob(
        title=title,
        url=url,
        external_id=external_path,
        location=item.get("locationsText"),
        description=None,
        job_type=job_type,
        posted_date=posted,
        remote_hint=remote,
    )


def apply_detail(job: RawJob, detail: Any) -> None:
    if not isinstance(detail, dict):
        return
    description = _extract_description(detail)
    if description:
        job.description = description
    apply_detail_location(job, detail)
    info = detail.get("jobPostingInfo")
    if not isinstance(info, dict):
        return
    if not job.job_type:
        job.job_type = _parse_time_type(info.get("timeType"))
    if job.posted_date is None:
        job.posted_date = parse_date(info.get("startDate"))
    if _is_remote_type(info.get("remoteType")):
        job.remote_hint = True


def _is_remote_type(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    lowered = value.strip().lower()
    return lowered == "remote" or lowered.startswith("remote ")


def _extract_description(detail: dict[str, Any]) -> str | None:
    info = detail.get("jobPostingInfo")
    if not isinstance(info, dict):
        return None
    return info.get("jobDescription")


def apply_detail_location(job: RawJob, detail: Any) -> None:
    info = detail.get("jobPostingInfo") if isinstance(detail, dict) else None
    if not isinstance(info, dict):
        return
    primary = _text(info.get("location"))
    country = _descriptor(info.get("country")) or _descriptor(
        (info.get("jobRequisitionLocation") or {}).get("country")
        if isinstance(info.get("jobRequisitionLocation"), dict)
        else None
    )
    placeholder = not job.location or LOCATION_COUNT_RE.match(job.location) is not None
    if not primary:
        if placeholder:
            job.location = country or job.location
        elif country and detect_country(job.location) is None:
            job.location = f"{job.location}, {country}"
        return
    located = primary
    if country and detect_country(primary) is None:
        located = f"{primary}, {country}"
    if placeholder:
        extra = info.get("additionalLocations")
        others = [_text(e) for e in extra] if isinstance(extra, list) else []
        names = [located, *(o for o in others[:MAX_EXTRA_LOCATIONS] if o and o != primary)]
        job.location = "; ".join(dict.fromkeys(names))
    elif job.location == primary:
        job.location = located


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()) or None


def _descriptor(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    return _text(value.get("descriptor"))


def _parse_time_type(value: Any) -> str | None:
    if not value:
        return None
    if isinstance(value, str):
        lower = value.lower().strip()
        mapping = {
            "full time": "full-time",
            "part time": "part-time",
            "fixed term": "contract",
            "contract": "contract",
            "temporary": "temporary",
            "internship": "internship",
        }
        return mapping.get(lower, lower.replace(" ", "-"))
    return None


def _parse_relative_date(value: str | None) -> date | None:
    if not value:
        return None
    m = RELATIVE_DATE_RE.search(value)
    if not m:
        return None
    today = date.today()
    if m.group("today") or m.group("hours"):
        return today
    if m.group("yesterday"):
        return today - timedelta(days=1)
    days = m.group("days")
    if days:
        return today - timedelta(days=int(days))
    weeks = m.group("weeks")
    if weeks:
        return today - timedelta(weeks=int(weeks))
    return None
