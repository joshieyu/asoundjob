from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from scraper.countries import detect_country
from scraper.scrapers.base import BaseScraper, RawJob, listing
from scraper.scrapers.fetch import FetchError, extract_query, retry_on_timeout

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<tenant>[a-z0-9]+)\.(?P<dc>wd\d+)\.myworkdayjobs\.com"
    r"(?:/[a-z]{2}-[a-z]{2})?/(?P<site>[^/?#]+)",
    re.IGNORECASE,
)

SITE_URL_PATTERN = re.compile(
    r"^https?://(?P<dc>wd\d{1,3})\.myworkdaysite\.com(?:/[a-z]{2}-[a-z]{2})?"
    r"/recruiting/(?P<tenant>[a-z0-9]{1,63})/(?P<site>[^/?#]{1,120})",
    re.IGNORECASE,
)

HOST_WITH_DC_RE = re.compile(r"^[a-z0-9]{1,63}\.wd\d+$", re.IGNORECASE)
LOCATION_COUNT_RE = re.compile(r"^\s{0,3}\d{1,4}\s{1,3}Locations?\s{0,3}$", re.IGNORECASE)
MAX_EXTRA_LOCATIONS = 20

LIST_BODY = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""}
PAGE_SIZE = 20
MAX_PAGES = 50
MAX_DETAIL_FETCHES = 100

AUDIO_TITLE_RE = re.compile(
    r"(audio|sound|acoustic|dsp|transducer|microphone|loudspeaker|speaker|"
    r"headphone|noise|vibration|nvh|music|recording|mixing|mastering|"
    r"live sound|foh|monitor|amplifier|codec|juce|plugin|synth)",
    re.IGNORECASE,
)

RELATIVE_DATE_RE = re.compile(
    r"posted\s+(?:(?P<today>today)|"
    r"(?P<days>\d+)\s+day(?:s)?\s+ago|"
    r"(?P<weeks>\d+)\s+week(?:s)?\s+ago|"
    r"(?P<hours>\d+)\s+hour(?:s)?\s+ago)",
    re.IGNORECASE,
)


class WorkdayScraper(BaseScraper):
    name = "workday"

    def can_handle(self, company: Company) -> bool:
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
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No workday slug in {company.careers_url}")
        host, site = slug.split("/", 1)
        tenant = host.split(".")[0]
        base = _build_base(company.careers_url or "", host)
        query = extract_query(company.careers_url or "")
        jobs = await self._fetch_all(base, tenant, site, query)
        should_fetch_details = company.audio_scope == "native"
        await self._fetch_descriptions(
            base, tenant, site, jobs, should_fetch_details
        )
        return jobs

    async def _fetch_all(
        self, base: str, tenant: str, site: str, query: str = ""
    ) -> list[RawJob]:
        jobs = listing()
        offset = 0
        total: int | None = None
        for page_index in range(MAX_PAGES):
            body = {**LIST_BODY, "offset": offset, "searchText": query}
            url = f"{base}/wday/cxs/{tenant}/{site}/jobs"
            data = await asyncio.to_thread(
                _post_json, url, body, self.settings
            )
            postings = data.get("jobPostings", [])
            if not postings:
                break
            for item in postings:
                parsed = _parse_list_item(item, base, site, tenant)
                if parsed:
                    jobs.append(parsed)
            page_total = data.get("total", 0)
            if total is None and page_total:
                total = page_total
            offset += len(postings)
            if (total is not None and offset >= total) or len(postings) < PAGE_SIZE:
                break
            if page_index == MAX_PAGES - 1:
                logger.info(
                    "workday: hit MAX_PAGES=%d cap for %s/%s, jobs may be truncated",
                    MAX_PAGES, tenant, site,
                )
        return jobs

    async def _fetch_descriptions(
        self, base: str, tenant: str, site: str,
        jobs: list[RawJob], force_all: bool,
    ) -> None:
        if force_all:
            fetch_list = jobs[:MAX_DETAIL_FETCHES]
        else:
            fetch_list = [
                j for j in jobs if AUDIO_TITLE_RE.search(j.title)
            ][:MAX_DETAIL_FETCHES]

        sem = asyncio.Semaphore(self.settings.http_concurrency)

        async def fetch_one(job: RawJob) -> None:
            if not job.external_id:
                return
            async with sem:
                try:
                    detail = await asyncio.to_thread(
                        _fetch_detail, base, tenant, site,
                        job.external_id, self.settings,
                    )
                    job.description = _extract_description(detail)
                    apply_detail_location(job, detail)
                except Exception:
                    pass

        await asyncio.gather(*(fetch_one(j) for j in fetch_list))


def job_root(base: str, tenant: str, site: str) -> str:
    if base.lower().endswith(".myworkdaysite.com"):
        return f"{base}/recruiting/{tenant}/{site}"
    return f"{base}/{site}"


def match_board_url(url: str) -> re.Match[str] | None:
    cleaned = url.strip()
    return URL_PATTERN.match(cleaned) or SITE_URL_PATTERN.match(cleaned)


def _build_base(url: str, host: str) -> str:
    site_match = SITE_URL_PATTERN.match(url.strip())
    if site_match:
        return f"https://{site_match.group('dc').lower()}.myworkdaysite.com"
    m = re.match(
        r"^(https?://[a-z0-9]+\.wd\d+\.myworkdayjobs\.com)",
        url.strip(),
        re.IGNORECASE,
    )
    if m:
        return m.group(1)
    if HOST_WITH_DC_RE.match(host):
        return f"https://{host}.myworkdayjobs.com"
    return f"https://{host}.wd1.myworkdayjobs.com"


def _post_json(url: str, body: dict, settings) -> Any:
    import requests as req

    response = retry_on_timeout(
        lambda: req.post(
            url,
            json=body,
            timeout=settings.request_timeout,
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
    )
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code} for {url}")
    try:
        return response.json()
    except Exception as exc:
        raise FetchError(f"Invalid JSON from {url}: {exc}") from exc


def _fetch_detail(
    base: str, tenant: str, site: str, external_path: str, settings
) -> Any:
    import requests as req

    url = f"{base}/wday/cxs/{tenant}/{site}{external_path}"
    response = req.get(
        url,
        timeout=settings.request_timeout,
        headers={
            "User-Agent": settings.user_agent,
            "Accept": "application/json",
        },
    )
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code} for {url}")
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
    return RawJob(
        title=title,
        url=url,
        external_id=external_path,
        location=item.get("locationsText"),
        description=None,
        job_type=job_type,
        posted_date=posted,
    )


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
            "temporary": "contract",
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
    if m.group("today"):
        return today
    if m.group("hours"):
        return today
    days = m.group("days")
    if days:
        return today - timedelta(days=int(days))
    weeks = m.group("weeks")
    if weeks:
        return today - timedelta(weeks=int(weeks))
    return None
