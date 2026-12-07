from __future__ import annotations

import asyncio
import json
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, company_budget, listing
from scraper.scrapers.detail_enrichment import apply_structured_detail
from scraper.scrapers.fetch import fetch_html

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

NEXT_DATA_RE = re.compile(
    r'<script[^>]{0,200}\bid="__NEXT_DATA__"[^>]{0,200}>(.{1,5000000}?)</script>',
    re.DOTALL,
)
MAX_DETAIL_FETCHES = 40
DETAIL_FETCH_CONCURRENCY = 4
ENRICHMENT_BUDGET_FRACTION = 0.75


class OpenPositionsScraper(BaseScraper):
    name = "open_positions"

    def can_handle(self, company: Company) -> bool:
        return getattr(company, "ats_type", None) == "open_positions"

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        url = company.careers_url or ""
        page = await asyncio.to_thread(fetch_html, url, self.settings)
        jobs = listing()
        jobs.extend(parse_page(page, url))
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        semaphore = asyncio.Semaphore(DETAIL_FETCH_CONCURRENCY)
        audio = [job for job in jobs if AUDIO_TITLE_RE.search(job.title)]
        if getattr(company, "audio_scope", None) == "native":
            others = [job for job in jobs if not AUDIO_TITLE_RE.search(job.title)]
            targets = (audio + others)[:MAX_DETAIL_FETCHES]
        else:
            targets = audio[:MAX_DETAIL_FETCHES]
        await asyncio.gather(
            *(self._describe(job, semaphore, deadline) for job in targets)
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
                logger.warning("open_positions: detail fetch failed for %s: %s", job.url, exc)
                return
        apply_structured_detail(job, page)


def parse_page(page: str, url: str) -> list[RawJob]:
    match = NEXT_DATA_RE.search(page)
    if not match:
        raise ScrapeError(f"No page data in {url}")
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ScrapeError(f"Unreadable page data in {url}: {exc}") from exc
    jobs: dict[str, RawJob] = {}
    for item in _positions(data):
        job = to_job(item, url)
        if job is not None:
            jobs.setdefault(job.url, job)
    if not jobs:
        raise ScrapeError(f"No open positions in {url}")
    return list(jobs.values())


def _positions(value: Any, depth: int = 0) -> list[dict[str, Any]]:
    if depth > 30:
        return []
    if isinstance(value, dict):
        if isinstance(value.get("openPositionMeta"), dict):
            return [value]
        found: list[dict[str, Any]] = []
        for child in value.values():
            found.extend(_positions(child, depth + 1))
        return found
    if isinstance(value, list):
        found = []
        for child in value:
            found.extend(_positions(child, depth + 1))
        return found
    return []


def to_job(item: dict[str, Any], base_url: str = "") -> RawJob | None:
    meta = item["openPositionMeta"]
    title = " ".join(str(item.get("title") or "").split())
    raw_link = str(meta.get("advertisementUrl") or "").strip()
    link = urljoin(base_url, raw_link) if base_url and raw_link else raw_link
    if not title or not link.startswith("http"):
        return None
    job_id = str(meta.get("apiId") or "").strip()
    pos_type = str(meta.get("type") or "").strip().lower()
    return RawJob(
        title=title,
        url=link,
        external_id=job_id or None,
        location=position_location(item.get("openPositionLocations")),
        remote_hint=pos_type == "remote",
    )


def position_location(value: Any) -> str | None:
    nodes = value.get("nodes") if isinstance(value, dict) else None
    if not isinstance(nodes, list):
        return None
    cities: list[str] = []
    countries: list[str] = []
    city_countries: set[str] = set()
    for node in nodes[:20]:
        if not isinstance(node, dict) or not node.get("name"):
            continue
        parent = node.get("parent")
        parent_node = parent.get("node") if isinstance(parent, dict) else None
        country = parent_node.get("name") if isinstance(parent_node, dict) else None
        if country:
            cities.append(f"{node['name']}, {country}")
            city_countries.add(str(country).strip().lower())
        else:
            countries.append(str(node["name"]))
    extra_countries = [c for c in countries if c.strip().lower() not in city_countries]
    places = cities + extra_countries if cities else countries
    return "; ".join(dict.fromkeys(places)) or None
