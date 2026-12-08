from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import parse_qsl, quote, urlsplit

from scraper.countries import detect_country
from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    ScrapeError,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import fetch_html, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

SEARCH_URL = "https://jobs.apple.com/en-us/search?search={term}&page={page}"
DEFAULT_SEARCH_TERM = "audio"
MAX_SEARCH_TERM_LEN = 40
DETAIL_URL = "https://jobs.apple.com/en-us/details/{job_id}/{slug}"
HYDRATION_START_RE = re.compile(
    r'__staticRouterHydrationData\s{0,10}=\s{0,10}JSON\.parse\("'
)
PAGE_SIZE = 20
MAX_PAGES = 20
MAX_DETAIL_FETCHES = 100
DETAIL_FETCH_CONCURRENCY = 8
ENRICHMENT_BUDGET_FRACTION = 0.70

EMPLOYMENT_TYPE_MAP = {
    "standard": "full-time",
    "part time": "part-time",
    "part-time": "part-time",
    "intern": "internship",
    "internship": "internship",
    "contractor": "contract",
    "contract": "contract",
    "temporary": "temporary",
}


class AppleScraper(BaseScraper):
    name = "apple"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "apple":
            return True
        if not company.careers_url:
            return False
        return urlsplit(company.careers_url.strip()).netloc.lower() == "jobs.apple.com"

    @staticmethod
    def extract_slug(url: str) -> str | None:
        return "apple" if urlsplit(url.strip()).netloc.lower() == "jobs.apple.com" else None

    @staticmethod
    def search_term(careers_url: str | None) -> str:
        if not careers_url:
            return DEFAULT_SEARCH_TERM
        query = urlsplit(careers_url.strip()).query
        for key, value in parse_qsl(query, keep_blank_values=True):
            if key.strip().lower() != "search":
                continue
            term = value.strip()
            if term:
                return term[:MAX_SEARCH_TERM_LEN]
        return DEFAULT_SEARCH_TERM

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        term = self.search_term(company.careers_url)
        pairs: list[tuple[RawJob, Optional[str]]] = []
        collected = listing()
        for page in range(1, MAX_PAGES + 1):
            url = SEARCH_URL.format(term=quote(term, safe=""), page=page)
            if page > 1:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    logger.info(
                        "apple: pagination budget exhausted for term=%r at page %d",
                        term,
                        page,
                    )
                    mark_partial("apple: pagination budget exhausted")
                    break
                try:
                    html_text = await asyncio.wait_for(
                        asyncio.to_thread(fetch_html, url, self.settings),
                        timeout=remaining,
                    )
                except asyncio.TimeoutError:
                    logger.info(
                        "apple: pagination timed out at deadline for term=%r at page %d",
                        term,
                        page,
                    )
                    mark_partial("apple: pagination budget exhausted")
                    break
            else:
                html_text = await asyncio.to_thread(fetch_html, url, self.settings)
            page_pairs, raw_count, total = _parse_search_page_meta(html_text)
            if not page_pairs:
                break
            pairs.extend(page_pairs)
            collected.extend(job for job, _team in page_pairs)
            if total is not None and len(pairs) >= total:
                break
            if raw_count < PAGE_SIZE:
                break
        else:
            logger.info("apple: hit MAX_PAGES=%d cap for term=%r", MAX_PAGES, term)
            mark_partial(f"apple: hit MAX_PAGES={MAX_PAGES} cap")

        partial_scope = getattr(company, "audio_scope", None) == "partial"
        fetch_pairs = _select_detail_pairs(pairs, partial_scope, MAX_DETAIL_FETCHES)
        semaphore = asyncio.Semaphore(
            min(self.settings.http_concurrency, DETAIL_FETCH_CONCURRENCY)
        )
        counts = {"enriched": 0, "budget_skipped": 0}
        if fetch_pairs:
            await asyncio.gather(
                *(
                    self._enrich_job(job, team_name, semaphore, deadline, counts)
                    for job, team_name in fetch_pairs
                )
            )
        if counts["budget_skipped"] > 0:
            logger.info(
                "apple: enrichment budget exhausted, enriched %d/%d jobs",
                counts["enriched"],
                len(fetch_pairs),
            )
        return [job for job, _team_name in pairs]

    async def _enrich_job(
        self,
        job: RawJob,
        team_name: Optional[str],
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
                jobs_data = _extract_jobs_data(detail_html)
            except asyncio.TimeoutError:
                counts["budget_skipped"] += 1
                return
            except Exception as exc:
                logger.warning(
                    "apple: detail fetch failed for %s: %s", job.url, exc
                )
                return
        if jobs_data is None:
            logger.warning("apple: detail page had no job data for %s", job.url)
            return
        _apply_jobs_data(job, team_name, jobs_data)
        counts["enriched"] += 1


def _select_detail_pairs(
    pairs: list[tuple[RawJob, Optional[str]]],
    partial_scope: bool,
    limit: int = MAX_DETAIL_FETCHES,
) -> list[tuple[RawJob, Optional[str]]]:
    audio = [pair for pair in pairs if AUDIO_TITLE_RE.search(pair[0].title)]
    if partial_scope:
        return audio[:limit]
    others = [pair for pair in pairs if not AUDIO_TITLE_RE.search(pair[0].title)]
    return (audio + others)[:limit]


def _parse_search_page(html_text: str) -> list[RawJob]:
    return [job for job, _team_name in _parse_search_page_with_teams(html_text)]


def _parse_search_page_meta(
    html_text: str,
) -> tuple[list[tuple[RawJob, str | None]], int, int | None]:
    data = _extract_hydration_data(html_text)
    if data is None:
        raise ScrapeError("Apple page missing router hydration data")
    loader = data.get("loaderData")
    search = loader.get("search") if isinstance(loader, dict) else None
    if not isinstance(search, dict) or not isinstance(search.get("searchResults"), list):
        raise ScrapeError("Apple hydration data missing searchResults")
    results = search["searchResults"]
    total = search.get("totalRecords")
    pairs: list[tuple[RawJob, str | None]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        job = _parse_result(item)
        if job is None:
            continue
        team = item.get("team") or {}
        team_name = team.get("teamName") if isinstance(team, dict) else None
        pairs.append((job, team_name))
    return pairs, len(results), total if isinstance(total, int) else None


def _parse_search_page_with_teams(html_text: str) -> list[tuple[RawJob, str | None]]:
    try:
        pairs, _raw_count, _total = _parse_search_page_meta(html_text)
        return pairs
    except ScrapeError:
        return []


def _extract_hydration_data(html_text: str) -> dict[str, Any] | None:
    m = HYDRATION_START_RE.search(html_text)
    if not m:
        return None
    start = m.end() - 1
    try:
        raw_str, _ = json.JSONDecoder().raw_decode(html_text, start)
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning("failed to decode apple hydration string: %s", exc)
        return None
    if not isinstance(raw_str, str):
        return None
    try:
        parsed = json.loads(raw_str, strict=False)
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning("failed to parse apple hydration data: %s", exc)
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_jobs_data(html_text: str) -> dict[str, Any] | None:
    data = _extract_hydration_data(html_text)
    if data is None:
        return None
    job_details = data.get("loaderData", {}).get("jobDetails")
    if not isinstance(job_details, dict):
        return None
    jobs_data = job_details.get("jobsData")
    if not isinstance(jobs_data, dict):
        return None
    return jobs_data


def _parse_result(item: dict[str, Any]) -> RawJob | None:
    title = (item.get("postingTitle") or "").strip()
    if not title:
        return None
    job_id = item.get("id") or item.get("reqId") or ""
    slug = item.get("transformedPostingTitle") or ""
    url = DETAIL_URL.format(job_id=job_id, slug=slug) if job_id else ""
    if not url:
        return None
    locations = item.get("locations") or []
    location = _format_location(locations)
    team = item.get("team") or {}
    team_name = team.get("teamName") if isinstance(team, dict) else None
    description = _compose_description(
        team_name=team_name, job_summary=item.get("jobSummary")
    )
    posted = _parse_apple_date(item.get("postingDate"))
    return RawJob(
        title=title,
        url=url,
        external_id=job_id,
        location=location,
        description=description,
        posted_date=posted,
    )


def _apply_jobs_data(
    job: RawJob, team_name: str | None, jobs_data: dict[str, Any]
) -> None:
    composed = _compose_description(
        team_name=team_name,
        job_summary=jobs_data.get("jobSummary"),
        description=jobs_data.get("description"),
        responsibilities=jobs_data.get("responsibilities"),
        minimum_qualifications=jobs_data.get("minimumQualifications"),
        preferred_qualifications=jobs_data.get("preferredQualifications"),
        pay_benefits=_extract_pay_benefits(jobs_data.get("postingFooters")),
    )
    if composed:
        job.description = composed
    job_type = _map_employment_type(jobs_data.get("employmentType"))
    if job_type:
        job.job_type = job_type


def _compose_description(
    team_name: str | None,
    job_summary: str | None,
    description: str | None = None,
    responsibilities: str | None = None,
    minimum_qualifications: str | None = None,
    preferred_qualifications: str | None = None,
    pay_benefits: str | None = None,
) -> str | None:
    parts: list[str] = []
    if team_name:
        parts.append(f"<p>Team: {html.escape(team_name)}</p>")
    if job_summary:
        parts.append(f"<p>{html.escape(job_summary)}</p>")
    if description:
        parts.append(f"<p>{html.escape(description)}</p>")
    _append_bullet_section(parts, "Responsibilities", responsibilities)
    _append_bullet_section(parts, "Minimum Qualifications", minimum_qualifications)
    _append_bullet_section(parts, "Preferred Qualifications", preferred_qualifications)
    if pay_benefits:
        parts.append(f"<h3>Pay &amp; Benefits</h3>\n{pay_benefits}")
    if not parts:
        return None
    return "\n".join(parts)


def _append_bullet_section(parts: list[str], heading: str, text: str | None) -> None:
    if not text:
        return
    items = [line.strip() for line in text.split("\n") if line.strip()]
    if not items:
        return
    list_items = "\n".join(f"<li>{html.escape(item)}</li>" for item in items)
    parts.append(f"<h3>{heading}</h3>\n<ul>\n{list_items}\n</ul>")


def _extract_pay_benefits(footers: Any) -> str | None:
    if not isinstance(footers, list):
        return None
    for footer in footers:
        if not isinstance(footer, dict):
            continue
        localizations = footer.get("localizations")
        if not isinstance(localizations, dict):
            continue
        for entries in localizations.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict) and entry.get("name") == "Pay & Benefits":
                    content = entry.get("content")
                    if content:
                        return str(content)
    return None


def _map_employment_type(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return EMPLOYMENT_TYPE_MAP.get(value.strip().lower())


def _format_location(locations: list[dict[str, Any]]) -> str | None:
    if not isinstance(locations, list) or not locations:
        return None
    formatted: list[str] = []
    for entry in locations[:20]:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        city = str(entry.get("city") or "").strip()
        state = str(entry.get("stateProvince") or "").strip()
        country = str(entry.get("countryName") or "").strip()
        if name:
            place = name
            if detect_country(place) is None:
                extras = [
                    p for p in (state, country)
                    if p and p.lower() not in place.lower()
                ]
                if extras:
                    place = ", ".join([place, *extras])
        else:
            parts = [p for p in (city, state, country) if p]
            place = ", ".join(parts)
        if place and place not in formatted:
            formatted.append(place)
    return "; ".join(formatted) or None


def _parse_apple_date(value: str | None) -> Any:
    if not value:
        return None
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            from datetime import datetime

            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return parse_date(value)
