from __future__ import annotations

import asyncio
import json
import re
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError
from scraper.scrapers.fetch import fetch_html, fetch_json

if TYPE_CHECKING:
    from scraper.models import Company

RESULTS_PATH = "/search/searchresultslist"
PAGES_PER_KEYWORD = 2
DETAIL_CONCURRENCY = 6
US_DATE = re.compile(r"^(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4})$")


def is_results_list_url(url: str) -> bool:
    return urlsplit((url or "").strip()).path.rstrip("/").lower() == RESULTS_PATH


class ResultsListScraper(BaseScraper):
    name = "results_list"

    def can_handle(self, company: Company) -> bool:
        return company.ats_type == "results_list" or is_results_list_url(
            company.careers_url or ""
        )

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        careers_url = (company.careers_url or "").strip()
        parts = urlsplit(careers_url)
        if not parts.netloc:
            raise ScrapeError(f"No results-list host in {company.careers_url}")
        origin = f"{parts.scheme or 'https'}://{parts.netloc}"
        keywords = parse_qs(parts.query).get("keyword") or [""]
        jobs: dict[str, RawJob] = {}
        for keyword in keywords:
            for page in range(1, PAGES_PER_KEYWORD + 1):
                url = page_url(origin, keyword, page)
                payload = await asyncio.to_thread(fetch_json, url, self.settings)
                page_jobs, has_more = parse_results(payload, origin)
                for job in page_jobs:
                    jobs.setdefault(job.url, job)
                if not has_more:
                    break
        if not jobs:
            raise ScrapeError("results list returned no jobs")
        semaphore = asyncio.Semaphore(DETAIL_CONCURRENCY)
        await asyncio.gather(*(self._enrich(job, semaphore) for job in jobs.values()))
        return list(jobs.values())

    async def _enrich(self, job: RawJob, semaphore: asyncio.Semaphore) -> None:
        async with semaphore:
            try:
                html = await asyncio.to_thread(fetch_html, job.url, self.settings)
            except Exception:
                return
        posting = job_posting(html)
        if posting is None:
            return
        description = posting.get("description")
        if isinstance(description, str) and description.strip():
            job.description = description.strip()
        posted = parse_posted(posting.get("datePosted"))
        if posted:
            job.posted_date = posted


def page_url(origin: str, keyword: str, page: int) -> str:
    params: dict[str, Any] = {"keyword": keyword}
    if page > 1:
        params["page"] = page
    return f"{origin}{RESULTS_PATH}?{urlencode(params)}"


def parse_results(payload: Any, origin: str) -> tuple[list[RawJob], bool]:
    if not isinstance(payload, dict):
        raise ScrapeError("results list payload is not an object")
    if not payload.get("hasResults"):
        return [], False
    soup = BeautifulSoup(str(payload.get("jobsHtml") or ""), "html.parser")
    jobs: list[RawJob] = []
    for item in soup.find_all("li", class_="job-item"):
        if not isinstance(item, Tag):
            continue
        job = _parse_item(item, origin)
        if job is not None:
            jobs.append(job)
    pagination = BeautifulSoup(str(payload.get("paginationHtml") or ""), "html.parser")
    has_more = any(
        "next" in link.get_text(" ", strip=True).lower()
        for link in pagination.find_all("a", href=True)
        if link.get("href") != "#"
    )
    return jobs, has_more


def _parse_item(item: Tag, origin: str) -> Optional[RawJob]:
    heading = item.find(class_="job-title")
    link = item.find("a", href=True)
    if heading is None or not isinstance(link, Tag):
        return None
    title = heading.get_text(" ", strip=True)
    href = str(link.get("href") or "").strip()
    if not title or not href:
        return None
    location_node = item.find(class_="city-state-column")
    location = None
    if isinstance(location_node, Tag):
        value = location_node.find("dd")
        if value is not None:
            location = value.get_text(" ", strip=True) or None
    return RawJob(
        title=title,
        url=urljoin(origin, href),
        external_id=str(item.get("data-record-key") or "") or None,
        location=location,
    )


def job_posting(html: str) -> Optional[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (TypeError, ValueError):
            continue
        for candidate in data if isinstance(data, list) else [data]:
            if isinstance(candidate, dict) and candidate.get("@type") == "JobPosting":
                return candidate
    return None


def parse_posted(value: Any) -> Optional[date]:
    text = str(value or "").strip()
    match = US_DATE.match(text)
    if match:
        try:
            return date(int(match["y"]), int(match["m"]), int(match["d"]))
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None
