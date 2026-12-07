from __future__ import annotations

import asyncio
import html
import json
import re
from typing import TYPE_CHECKING, Any

import requests  # type: ignore[import-untyped]

from scraper.countries import expand_ambiguous_country_code
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    ScrapeError,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import FetchError, parse_date, retry_on_timeout

if TYPE_CHECKING:
    from scraper.config import Settings
    from scraper.models import Company

ORIGIN = "https://jobs.dayforcehcm.com"
BOARD_URL_RE = re.compile(
    r"^https?://jobs\.dayforcehcm\.com/(?:(?P<culture>[a-z]{2}-[A-Za-z]{2})/)?"
    r"(?P<namespace>[A-Za-z0-9_-]{1,60})/(?P<board>[A-Za-z0-9_-]{1,60})(?:[/?#]|$)",
    re.IGNORECASE,
)
MAX_PAGES = 20
BLOCK_TAG_RE = re.compile(
    r"</?(?:p|div|br|li|ul|ol|h[1-6]|tr)\b[^>]{0,500}>", re.IGNORECASE
)
HTML_TAG_RE = re.compile(r"<[^>]{0,2000}>")


class DayforceScraper(BaseScraper):
    name = "dayforce"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "dayforce":
            return True
        return board_parts(company.careers_url or "") is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        parts = board_parts(url)
        return f"{parts[0]}/{parts[1]}" if parts is not None else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        parts = board_parts(company.careers_url or "")
        if parts is None:
            raise ScrapeError(f"No dayforce board in {company.careers_url}")
        jobs = listing()
        await asyncio.to_thread(fetch_board, *parts, self.settings, jobs)
        return jobs


def board_parts(url: str) -> tuple[str, str, str] | None:
    match = BOARD_URL_RE.match(url.strip())
    if not match:
        return None
    return match.group("namespace"), match.group("board"), match.group("culture") or "en-US"


def fetch_board(
    namespace: str,
    board: str,
    culture: str,
    settings: Settings,
    collected: list[RawJob] | None = None,
) -> list[RawJob]:
    with requests.Session() as session:
        session.headers.update({"User-Agent": settings.user_agent, "Accept": "application/json"})
        csrf_resp = retry_on_timeout(
            lambda: session.get(f"{ORIGIN}/api/auth/csrf", timeout=settings.request_timeout)
        )
        token = _json(csrf_resp)
        csrf = token.get("csrfToken") if isinstance(token, dict) else None
        if not csrf:
            raise ScrapeError("dayforce: no CSRF token")
        url = f"{ORIGIN}/api/geo/{namespace}/jobposting/search"
        jobs: list[RawJob] = []
        start = 0
        for _ in range(MAX_PAGES):
            payload = {
                "clientNamespace": namespace,
                "jobBoardCode": board,
                "cultureCode": culture,
                "paginationStart": start,
            }
            def post_page(body: dict[str, Any] = payload) -> Any:
                return session.post(
                    url,
                    json=body,
                    headers={"X-CSRF-TOKEN": csrf},
                    timeout=settings.request_timeout,
                )

            response = retry_on_timeout(post_page)
            data = _json(response)
            postings = data.get("jobPostings") if isinstance(data, dict) else None
            if not isinstance(postings, list):
                raise ScrapeError(f"Unexpected dayforce response from {url}")
            page_jobs = [
                job
                for job in (to_job(p, namespace, board, culture) for p in postings)
                if job is not None
            ]
            jobs.extend(page_jobs)
            if collected is not None:
                collected.extend(page_jobs)
            start += len(postings)
            total = data.get("maxCount")
            if not postings or (isinstance(total, int) and start >= total):
                return jobs
        mark_partial(f"dayforce: hit MAX_PAGES={MAX_PAGES} cap")
        return jobs


def _json(response: Any) -> Any:
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code} for {response.url}", response.status_code)
    try:
        return json.loads(response.text)
    except json.JSONDecodeError as exc:
        raise FetchError(f"Invalid JSON from {response.url}: {exc}") from exc


def to_job(item: Any, namespace: str, board: str, culture: str) -> RawJob | None:
    if not isinstance(item, dict):
        return None
    job_id = item.get("jobPostingId")
    title = " ".join(str(item.get("jobTitle") or "").split())
    if isinstance(job_id, bool) or not isinstance(job_id, int) or not title:
        return None
    description = item.get("jobDescription")
    return RawJob(
        title=title,
        url=f"{ORIGIN}/{culture}/{namespace}/{board}/jobs/{job_id}",
        external_id=str(job_id),
        location=posting_location(item.get("postingLocations")),
        description=_description(description) if isinstance(description, str) else None,
        posted_date=parse_date(item.get("postingStartTimestampUTC")),
        remote_hint=bool(item.get("hasVirtualLocation")),
    )


def posting_location(value: Any) -> str | None:
    if not isinstance(value, list):
        return None
    places: list[str] = []
    for place in value[:20]:
        if not isinstance(place, dict):
            continue
        raw_country = place.get("isoCountryCode")
        country = (
            expand_ambiguous_country_code(str(raw_country))
            if raw_country and str(raw_country).strip()
            else None
        )
        parts = [place.get("cityName"), place.get("stateCode"), country]
        label = ", ".join(str(p).strip() for p in parts if p and str(p).strip())
        if label:
            places.append(label)
    return "; ".join(dict.fromkeys(places)) or None


def _description(value: str) -> str:
    text = BLOCK_TAG_RE.sub("\n", value)
    lines = [
        " ".join(html.unescape(HTML_TAG_RE.sub(" ", line)).split())
        for line in text.split("\n")
    ]
    return "\n".join(line for line in lines if line)
