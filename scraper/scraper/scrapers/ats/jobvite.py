from __future__ import annotations

import asyncio
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    company_budget,
    listing,
)
from scraper.scrapers.fetch import fetch_html
from scraper.scrapers.keyword_scope import scope_to_keywords
from scraper.scrapers.link_extraction import extract_jsonld_jobs

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://jobs\.jobvite\.com/(?:careers/)?(?P<slug>[a-z0-9_-]{1,120})",
    re.IGNORECASE,
)
JOB_PATH_RE = re.compile(
    r"^(?:/(?P<slug>[a-z0-9_-]{1,120}))?/job/(?P<id>[a-z0-9_-]{1,64})/?$",
    re.IGNORECASE,
)
META_SPLIT_RE = re.compile(r"\s{0,10}[|•·\n]\s{0,10}")

NON_BOARD_SLUGS = frozenset({"job", "jobs", "search", "apply"})
ORIGIN = "https://jobs.jobvite.com"
LIST_URL = "https://jobs.jobvite.com/{slug}"
LIST_JOBS_URL = "https://jobs.jobvite.com/{slug}/jobs"
JOB_URL = "https://jobs.jobvite.com/{slug}/job/{job_id}"
MAX_DETAIL_FETCHES = 100
DETAIL_CONCURRENCY = 12
ENRICHMENT_BUDGET_FRACTION = 0.85

EMPLOYMENT_TYPE_MAP = {
    "full-time": "full-time",
    "full time": "full-time",
    "full_time": "full-time",
    "fulltime": "full-time",
    "part-time": "part-time",
    "part time": "part-time",
    "part_time": "part-time",
    "parttime": "part-time",
    "contract": "contract",
    "contractor": "contract",
    "temporary": "temporary",
    "temp": "temporary",
    "internship": "internship",
    "intern": "internship",
}


class JobviteScraper(BaseScraper):
    name = "jobvite"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "jobvite":
            return True
        if not company.careers_url:
            return False
        return self.extract_slug(company.careers_url) is not None

    @staticmethod
    def extract_slug(url: str) -> Optional[str]:
        match = URL_PATTERN.match(url.strip())
        if not match:
            return None
        slug = match.group("slug")
        if slug.lower() in NON_BOARD_SLUGS:
            return None
        return slug

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No jobvite slug in {company.careers_url}")
        jobs = listing()
        html_text = await asyncio.to_thread(
            fetch_html, LIST_URL.format(slug=slug), self.settings
        )
        parsed = parse_listing_page(html_text, slug)
        if not parsed:
            try:
                alt_html = await asyncio.to_thread(
                    fetch_html, LIST_JOBS_URL.format(slug=slug), self.settings
                )
                parsed = parse_listing_page(alt_html, slug)
            except Exception as exc:
                logger.debug(
                    "jobvite: /jobs fallback failed for %s: %s", slug, exc
                )
        jobs.extend(parsed)
        scope_to_keywords(jobs, company.careers_url or "")
        deadline = (
            start
            + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        )
        partial_scope = getattr(company, "audio_scope", None) == "partial"
        fetch_list = _select_detail_jobs(jobs, partial_scope, MAX_DETAIL_FETCHES)
        semaphore = asyncio.Semaphore(
            min(self.settings.http_concurrency, DETAIL_CONCURRENCY)
        )
        counts = {"enriched": 0, "budget_skipped": 0}
        if fetch_list:
            await asyncio.gather(
                *(
                    self._enrich_job(job, semaphore, deadline, counts)
                    for job in fetch_list
                )
            )
        if counts["budget_skipped"] > 0:
            logger.info(
                "jobvite: enrichment budget exhausted for %s, enriched %d/%d jobs",
                slug,
                counts["enriched"],
                len(fetch_list),
            )
        return jobs

    async def _enrich_job(
        self,
        job: RawJob,
        semaphore: asyncio.Semaphore,
        deadline: float,
        counts: dict[str, int],
    ) -> None:
        async with semaphore:
            remaining = deadline - monotonic()
            if remaining <= 0:
                counts["budget_skipped"] += 1
                return
            try:
                detail_html = await asyncio.wait_for(
                    asyncio.to_thread(fetch_html, job.url, self.settings),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                counts["budget_skipped"] += 1
                return
            except Exception as exc:
                logger.warning(
                    "jobvite: detail fetch failed for %s: %s", job.url, exc
                )
                return
        apply_detail_html(job, detail_html)
        counts["enriched"] += 1


def _select_detail_jobs(
    jobs: list[RawJob], partial_scope: bool, limit: int = MAX_DETAIL_FETCHES
) -> list[RawJob]:
    audio = [job for job in jobs if AUDIO_TITLE_RE.search(job.title)]
    if partial_scope:
        return audio[:limit]
    others = [job for job in jobs if not AUDIO_TITLE_RE.search(job.title)]
    return (audio + others)[:limit]


def parse_listing_page(html_text: str, slug: str) -> list[RawJob]:
    soup = BeautifulSoup(html_text, "html.parser")
    jobs: list[RawJob] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href:
            continue
        resolved = urljoin(ORIGIN, href)
        parts = urlsplit(resolved)
        if parts.netloc.lower() != "jobs.jobvite.com":
            continue
        match = JOB_PATH_RE.match(parts.path)
        if not match:
            continue
        job_id = match.group("id")
        if job_id in seen:
            continue
        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title:
            continue
        seen.add(job_id)
        link_slug = match.group("slug") or slug
        location = _row_location(anchor)
        jobs.append(
            RawJob(
                title=title,
                url=JOB_URL.format(slug=link_slug, job_id=job_id),
                external_id=job_id,
                location=location,
            )
        )
    return jobs


def _row_location(anchor: Any) -> Optional[str]:
    row = anchor.find_parent("tr")
    if isinstance(row, Tag):
        cell = row.find(class_="jv-job-list-location")
        if isinstance(cell, Tag):
            return _clean_text(cell.get_text(" ", strip=True))
    parent = anchor.parent
    if isinstance(parent, Tag):
        sibling = parent.find_next_sibling(class_="jv-job-list-location")
        if isinstance(sibling, Tag):
            return _clean_text(sibling.get_text(" ", strip=True))
    return None


def apply_detail_html(job: RawJob, detail_html: str) -> None:
    postings = extract_jsonld_jobs(detail_html, job.url)
    if postings:
        detail = postings[0]
        if detail.description:
            job.description = detail.description
        if detail.location:
            job.location = detail.location
        if detail.posted_date:
            job.posted_date = detail.posted_date
        if detail.job_type:
            job.job_type = detail.job_type
        if detail.remote_hint:
            job.remote_hint = True
        if job.salary_min is None and job.salary_max is None and (
            detail.salary_min is not None or detail.salary_max is not None
        ):
            job.salary_min = detail.salary_min
            job.salary_max = detail.salary_max
            job.salary_currency = detail.salary_currency
    if not job.description or not job.location or not job.job_type:
        _apply_html_fallback(job, detail_html)


def _apply_html_fallback(job: RawJob, detail_html: str) -> None:
    soup = BeautifulSoup(detail_html, "html.parser")
    if not job.description:
        desc_node = soup.find(class_="jv-job-detail-description")
        if isinstance(desc_node, Tag) and desc_node.get_text(" ", strip=True):
            job.description = desc_node.decode_contents().strip()
    if not job.location or not job.job_type:
        meta_node = soup.find(class_="jv-job-detail-meta")
        if isinstance(meta_node, Tag):
            _parse_meta_node(job, meta_node)


def _parse_meta_node(job: RawJob, meta_node: Tag) -> None:
    for sep in meta_node.find_all(class_="jv-inline-separator"):
        sep.replace_with(" | ")
    raw = meta_node.get_text(" ", strip=True)
    segments = [
        cleaned
        for part in META_SPLIT_RE.split(raw)
        if (cleaned := _clean_text(part)) is not None
    ]
    non_type_segments: list[str] = []
    for segment in segments:
        mapped = EMPLOYMENT_TYPE_MAP.get(segment.lower())
        if mapped:
            if not job.job_type:
                job.job_type = mapped
        else:
            non_type_segments.append(segment)
    if not job.location and non_type_segments:
        candidate = non_type_segments[-1]
        if "remote" in candidate.lower():
            job.remote_hint = True
        job.location = candidate


def _clean_text(value: str) -> Optional[str]:
    text = " ".join(value.split()).strip(" ,|-•·")
    return text or None
