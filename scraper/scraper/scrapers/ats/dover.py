from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urljoin

from scraper.scrapers.base import BaseScraper, RawJob, listing, mark_partial
from scraper.scrapers.fetch import fetch_json, parse_date
from scraper.scrapers.keyword_scope import scope_to_keywords

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?:app|jobs)\.dover\.com/"
    r"(?:dover/careers|apply|careers)/(?P<slug>[a-z0-9_-]{1,120})",
    re.IGNORECASE,
)

META_URL = "https://app.dover.com/api/v1/careers-page/{board_id}"
JOBS_URL = "https://app.dover.com/api/v1/careers-page/{board_id}/jobs"
APPLY_URL = "https://app.dover.com/apply/{slug}/{job_id}"
MAX_PAGES = 20
MAX_LOCATIONS = 20

EMPLOYMENT_TYPE_MAP = {
    "fulltime": "full-time",
    "full_time": "full-time",
    "full-time": "full-time",
    "full time": "full-time",
    "parttime": "part-time",
    "part_time": "part-time",
    "part-time": "part-time",
    "part time": "part-time",
    "contract": "contract",
    "contractor": "contract",
    "internship": "internship",
    "temporary": "temporary",
}


class DoverScraper(BaseScraper):
    name = "dover"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "dover":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> Optional[str]:
        match = URL_PATTERN.match(url.strip())
        return match.group("slug") if match else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        board_id = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not board_id:
            raise ValueError(f"No dover slug in {company.careers_url}")
        apply_slug = await self._resolve_apply_slug(board_id)
        jobs = await self._fetch_all(board_id, apply_slug)
        return scope_to_keywords(jobs, company.careers_url or "")

    async def _resolve_apply_slug(self, board_id: str) -> str:
        try:
            meta = await asyncio.to_thread(
                fetch_json, META_URL.format(board_id=board_id), self.settings
            )
        except Exception as exc:
            logger.debug("dover: metadata lookup failed for %s: %s", board_id, exc)
            return board_id
        if isinstance(meta, dict):
            slug = meta.get("slug")
            if isinstance(slug, str) and slug.strip():
                return slug.strip()
        return board_id

    async def _fetch_all(self, board_id: str, apply_slug: str) -> list[RawJob]:
        jobs = listing()
        seen_ids: set[str] = set()
        visited_urls: set[str] = set()
        next_url: Optional[str] = JOBS_URL.format(board_id=board_id)
        for page_index in range(MAX_PAGES):
            if not next_url or next_url in visited_urls:
                break
            visited_urls.add(next_url)
            data = await asyncio.to_thread(fetch_json, next_url, self.settings)
            page_jobs = parse_jobs(data, apply_slug)
            for job in page_jobs:
                key = job.external_id or job.url
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                jobs.append(job)
            raw_next = data.get("next") if isinstance(data, dict) else None
            if isinstance(raw_next, str) and raw_next.strip():
                resolved = urljoin(next_url, raw_next.strip())
                if resolved in visited_urls:
                    break
                if page_index == MAX_PAGES - 1:
                    logger.info(
                        "dover: hit MAX_PAGES=%d cap for %s, jobs may be truncated",
                        MAX_PAGES,
                        board_id,
                    )
                    mark_partial(f"dover: hit MAX_PAGES={MAX_PAGES} cap")
                    break
                next_url = resolved
            else:
                break
        return jobs


def parse_jobs(data: Any, apply_slug: str) -> list[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("Unexpected dover payload: expected a dict")
    results = data.get("results")
    if not isinstance(results, list):
        raise ValueError("Unexpected dover results field: expected a list")
    jobs: list[RawJob] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        if item.get("is_published") is False or item.get("is_sample") is True:
            continue
        job_id = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        if not title or not job_id:
            continue
        locations = item.get("locations")
        location = _format_locations(locations)
        remote = _is_remote(item, locations)
        raw_desc = item.get("description")
        description = (
            raw_desc if isinstance(raw_desc, str) and raw_desc.strip() else None
        )
        job_type = _normalize_employment_type(
            item.get("employment_type") or item.get("job_type")
        )
        posted_date = parse_date(
            item.get("published_at")
            or item.get("created_at")
            or item.get("updated_at")
        )
        jobs.append(
            RawJob(
                title=title,
                url=APPLY_URL.format(slug=apply_slug, job_id=job_id),
                external_id=job_id,
                location=location,
                description=description,
                job_type=job_type,
                posted_date=posted_date,
                remote_hint=remote,
            )
        )
    return jobs


def _format_locations(locations: Any) -> Optional[str]:
    if not isinstance(locations, list):
        return None
    primary: list[dict[str, Any]] = []
    secondary: list[dict[str, Any]] = []
    for entry in locations[:MAX_LOCATIONS]:
        if not isinstance(entry, dict):
            continue
        if entry.get("is_primary") is True:
            primary.append(entry)
        else:
            secondary.append(entry)
    places: list[str] = []
    for entry in primary + secondary:
        label = _location_label(entry)
        if label and label not in places:
            places.append(label)
    return "; ".join(places) or None


def _location_label(entry: dict[str, Any]) -> Optional[str]:
    name = str(entry.get("name") or "").strip()
    if name:
        return name
    option = entry.get("location_option")
    if isinstance(option, dict):
        display = str(option.get("display_name") or "").strip()
        if display:
            return display
        parts = [
            str(option.get(key) or "").strip()
            for key in ("city", "state", "country")
            if option.get(key)
        ]
        joined = ", ".join(part for part in parts if part)
        if joined:
            return joined
    return None


def _is_remote(item: dict[str, Any], locations: Any) -> bool:
    workplace = str(item.get("workplace_type") or "").strip().upper()
    if workplace == "REMOTE":
        return True
    if isinstance(locations, list):
        for entry in locations[:MAX_LOCATIONS]:
            if (
                isinstance(entry, dict)
                and str(entry.get("location_type") or "").strip().upper() == "REMOTE"
            ):
                return True
    return False


def _normalize_employment_type(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    lower = value.lower().strip()
    if not lower:
        return None
    return EMPLOYMENT_TYPE_MAP.get(lower, lower.replace(" ", "-"))
