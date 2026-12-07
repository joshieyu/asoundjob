from __future__ import annotations

import asyncio
import base64
import html
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError
from scraper.scrapers.fetch import fetch_json, parse_date
from scraper.scrapers.keyword_scope import scope_to_keywords

if TYPE_CHECKING:
    from scraper.models import Company

URL_PATTERN = re.compile(
    r"^https?://(?:[a-z0-9-]{1,63}\.){0,3}(?:job-)?boards(?:\.[a-z]{2,4})?"
    r"\.greenhouse\.io/(?P<slug>[^/?#]{1,120})",
    re.IGNORECASE,
)

BASE64_ONLY_RE = re.compile(r"^[A-Za-z0-9+/=\s]{8,200000}$")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]")
GENERIC_LOCATION_RE = re.compile(r"^(?:multiple\s+locations?|various|tbd|n/a)$", re.IGNORECASE)

API_URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"

GH_JID_JOB_PAGES = {"careers.nintendo.com": "https://careers.nintendo.com/jobs/{job_id}/"}


class GreenhouseScraper(BaseScraper):
    name = "greenhouse"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "greenhouse":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        cleaned = url.strip()
        match = URL_PATTERN.match(cleaned)
        if not match:
            return None
        slug = match.group("slug")
        if slug.lower() == "embed":
            for_values = parse_qs(urlsplit(cleaned).query).get("for") or []
            if for_values and for_values[0].strip():
                return for_values[0].strip()
        return slug

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No greenhouse slug in {company.careers_url}")
        data = await asyncio.to_thread(
            fetch_json, API_URL.format(slug=slug), self.settings
        )
        return scope_to_keywords(parse_board(data), company.careers_url or "")


def parse_board(data: Any) -> list[RawJob]:
    if not isinstance(data, dict):
        raise ScrapeError("Unexpected greenhouse payload: expected a dict")
    raw_jobs = data.get("jobs")
    if not isinstance(raw_jobs, list):
        raise ScrapeError("Unexpected greenhouse payload: jobs is not a list")
    jobs: list[RawJob] = []
    for item in raw_jobs:
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        url = job_page_url(item.get("absolute_url") or "")
        if not title or not url:
            continue
        location = _extract_location(item)
        content = item.get("content")
        description = decode_content(content)
        jobs.append(
            RawJob(
                title=title,
                url=url,
                external_id=str(item["id"]) if item.get("id") is not None else None,
                location=location,
                description=description,
                job_type=_extract_job_type(item),
                posted_date=parse_date(
                    item.get("first_published") or item.get("updated_at")
                ),
            )
        )
    return jobs


def _extract_location(item: dict[str, Any]) -> str | None:
    location_obj = item.get("location")
    primary = (
        str(location_obj.get("name") or "").strip()
        if isinstance(location_obj, dict)
        else ""
    )
    if primary and not GENERIC_LOCATION_RE.match(primary):
        return primary
    offices = item.get("offices")
    if isinstance(offices, list):
        names: list[str] = []
        for office in offices[:20]:
            if not isinstance(office, dict):
                continue
            loc = str(office.get("location") or office.get("name") or "").strip()
            if loc and loc not in names:
                names.append(loc)
        if names:
            return "; ".join(names)
    return primary or None


def _extract_job_type(item: dict[str, Any]) -> str | None:
    metadata = item.get("metadata")
    if not isinstance(metadata, list):
        return None
    for entry in metadata[:20]:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip().lower()
        if "employment" in name or "job type" in name or "time type" in name:
            value = entry.get("value")
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def job_page_url(url: str) -> str:
    parts = urlsplit(url)
    template = GH_JID_JOB_PAGES.get(parts.netloc.lower())
    job_id = (parse_qs(parts.query).get("gh_jid") or [""])[0]
    if template and job_id.isdigit():
        return template.format(job_id=job_id)
    return url


def decode_content(content: str | None) -> str | None:
    if not content:
        return None
    stripped = content.strip()
    if (
        "<" not in stripped
        and "&" not in stripped
        and " " not in stripped
        and BASE64_ONLY_RE.match(stripped)
    ):
        try:
            decoded = base64.b64decode(stripped, validate=True).decode("utf-8")
            if decoded and not CONTROL_CHAR_RE.search(decoded):
                return _unescape_html(decoded)
        except Exception:
            pass
    return _unescape_html(content)


def _unescape_html(text: str) -> str:
    current = text
    for _ in range(3):
        unescaped = html.unescape(current)
        if unescaped == current:
            break
        current = unescaped
    return current
