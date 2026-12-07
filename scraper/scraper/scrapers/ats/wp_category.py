from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode, urlsplit

from scraper.scrapers.ats.awsm import parse_jobs
from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, listing, mark_partial
from scraper.scrapers.fetch import FetchError, fetch_json

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

CATEGORY_PATH_RE = re.compile(r"^/category/(?:[\w-]{1,80}/){0,4}?([\w-]{1,80})/?$")
PAGE_SIZE = 100
MAX_PAGES = 5
POST_FIELDS = "id,date,date_gmt,link,title,content,class_list"


class WpCategoryScraper(BaseScraper):
    name = "wp_category"

    def can_handle(self, company: Company) -> bool:
        return company.ats_type == "wp_category"

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        parts = category_parts(company.careers_url or "")
        if parts is None:
            raise ScrapeError(f"No WordPress category in {company.careers_url}")
        origin, slug = parts
        categories = await asyncio.to_thread(
            fetch_json, category_lookup_url(origin, slug), self.settings
        )
        category_id = category_id_from(categories, slug)
        if category_id is None:
            raise ScrapeError(f"WordPress category {slug!r} not found at {origin}")
        jobs = listing()
        for page in range(1, MAX_PAGES + 1):
            url = posts_url(origin, category_id, page)
            try:
                payload = await asyncio.to_thread(fetch_json, url, self.settings)
            except FetchError as exc:
                if page > 1 and exc.status == 400:
                    return jobs
                raise
            jobs.extend(parse_jobs(payload, url))
            if not isinstance(payload, list) or len(payload) < PAGE_SIZE:
                return jobs
        logger.info("wp_category: hit MAX_PAGES=%d cap for %s", MAX_PAGES, origin)
        mark_partial(f"wp_category: hit MAX_PAGES={MAX_PAGES} cap")
        return jobs


def category_parts(url: str) -> tuple[str, str] | None:
    parsed = urlsplit(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    match = CATEGORY_PATH_RE.match(parsed.path)
    if match is None:
        return None
    return f"{parsed.scheme}://{parsed.netloc}", match.group(1)


def category_lookup_url(origin: str, slug: str) -> str:
    return f"{origin}/wp-json/wp/v2/categories?{urlencode({'slug': slug})}"


def category_id_from(payload: Any, slug: str) -> int | None:
    if not isinstance(payload, list):
        return None
    target = slug.strip().lower()
    for item in payload:
        if isinstance(item, dict) and str(item.get("slug") or "").strip().lower() == target:
            value = item.get("id")
            if isinstance(value, int):
                return value
    return None


def posts_url(origin: str, category_id: int, page: int) -> str:
    query = urlencode(
        {"categories": category_id, "per_page": PAGE_SIZE, "page": page, "_fields": POST_FIELDS}
    )
    return f"{origin}/wp-json/wp/v2/posts?{query}"
