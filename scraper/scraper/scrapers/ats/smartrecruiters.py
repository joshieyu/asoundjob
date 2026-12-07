from __future__ import annotations

import asyncio
import re
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from scraper.countries import expand_ambiguous_country_code
from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, company_budget, listing
from scraper.scrapers.fetch import extract_query, fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

URL_PATTERN = re.compile(
    r"^https?://(?:careers|jobs)\.smartrecruiters\.com/(?P<slug>[^/?#]{1,120})",
    re.IGNORECASE,
)

PUBLIC_URL = "https://jobs.smartrecruiters.com/{slug}/{job_id}"

API_URL = "https://api.smartrecruiters.com/v1/companies/{slug}/postings"
DETAIL_URL = "https://api.smartrecruiters.com/v1/companies/{slug}/postings/{job_id}"
PAGE_SIZE = 100
MAX_PAGES = 50
MAX_DETAIL_FETCHES = 100
DETAIL_CONCURRENCY = 12
ENRICHMENT_BUDGET_FRACTION = 0.85

AUDIO_TITLE_RE = re.compile(
    r"(audio|sound|acoustic|dsp|transducer|microphone|loudspeaker|speaker|"
    r"headphone|noise|vibration|nvh|music|recording|mixing|mastering|"
    r"live sound|foh|monitor|amplifier|codec|juce|plugin|synth)",
    re.IGNORECASE,
)


class SmartRecruitersScraper(BaseScraper):
    name = "smartrecruiters"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "smartrecruiters":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = URL_PATTERN.match(url.strip())
        return match.group("slug") if match else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No smartrecruiters slug in {company.careers_url}")
        query = extract_query(company.careers_url or "")
        jobs = await self._fetch_all(slug, query)
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        await self._fetch_descriptions(jobs, slug, deadline)
        return jobs

    async def _fetch_all(self, slug: str, query: str = "") -> list[RawJob]:
        jobs = listing()
        offset = 0
        search = f"&q={quote(query)}" if query else ""
        encoded_slug = quote(slug, safe="")
        for _ in range(MAX_PAGES):
            url = (
                f"{API_URL.format(slug=encoded_slug)}"
                f"?limit={PAGE_SIZE}&offset={offset}{search}"
            )
            data = await asyncio.to_thread(fetch_json, url, self.settings)
            if not isinstance(data, dict) or not isinstance(data.get("content"), list):
                raise ScrapeError(f"Unexpected smartrecruiters payload from {url}")
            content = data["content"]
            if not content:
                break
            for item in content:
                if not isinstance(item, dict):
                    continue
                parsed = _parse_list_item(item, slug)
                if parsed is not None:
                    jobs.append(parsed)
            total = data.get("totalFound", 0)
            offset += len(content)
            if (isinstance(total, int) and offset >= total) or len(content) < PAGE_SIZE:
                break
        return jobs

    async def _fetch_descriptions(
        self, jobs: list[RawJob], slug: str, deadline: float | None = None
    ) -> None:
        fetch_list = jobs[:MAX_DETAIL_FETCHES]
        if len(jobs) > MAX_DETAIL_FETCHES:
            fetch_list = [
                j for j in jobs if AUDIO_TITLE_RE.search(j.title)
            ][:MAX_DETAIL_FETCHES]

        sem = asyncio.Semaphore(min(self.settings.http_concurrency, DETAIL_CONCURRENCY))
        encoded_slug = quote(slug, safe="")

        async def fetch_one(job: RawJob) -> None:
            if not job.external_id:
                return
            async with sem:
                if deadline is not None and monotonic() >= deadline:
                    return
                try:
                    detail = await asyncio.to_thread(
                        fetch_json,
                        DETAIL_URL.format(
                            slug=encoded_slug,
                            job_id=quote(job.external_id, safe=""),
                        ),
                        self.settings,
                    )
                    job.description = _extract_detail_description(detail)
                except Exception:
                    pass

        await asyncio.gather(*(fetch_one(j) for j in fetch_list))


def _company_identifier(item: dict[str, Any]) -> str | None:
    company = item.get("company")
    if not isinstance(company, dict):
        return None
    identifier = company.get("identifier")
    return identifier.strip() if isinstance(identifier, str) and identifier.strip() else None


def _parse_list_item(item: dict[str, Any], slug: str | None = None) -> RawJob | None:
    title = (item.get("name") or "").strip()
    if not title:
        return None
    job_id = item.get("id")
    external_id = str(job_id) if job_id is not None else None
    identifier = _company_identifier(item) or slug
    if identifier and external_id:
        posting_url = PUBLIC_URL.format(slug=identifier, job_id=external_id)
    else:
        posting_url = str(item.get("ref") or "")
    if not posting_url:
        return None
    location_obj = item.get("location") or {}
    location = _format_location(location_obj)
    remote = bool(location_obj.get("remote")) if isinstance(location_obj, dict) else False
    emp_type = item.get("typeOfEmployment") or {}
    job_type = None
    if isinstance(emp_type, dict):
        job_type = _normalize_employment_type(emp_type.get("label"))
    return RawJob(
        title=title,
        url=posting_url,
        external_id=external_id,
        location=location,
        description=None,
        job_type=job_type,
        posted_date=parse_date(item.get("releasedDate")),
        remote_hint=remote,
    )


def _format_location(loc: Any) -> str | None:
    if isinstance(loc, str):
        return loc.strip() or None
    if not isinstance(loc, dict):
        return None
    city = str(loc.get("city") or "").strip()
    region = str(loc.get("region") or "").strip()
    raw_country = str(loc.get("country") or "").strip()
    country = expand_ambiguous_country_code(raw_country) or raw_country
    if len(country) == 2:
        country = country.upper()
    parts = [p for p in (city, region, country) if p]
    return ", ".join(dict.fromkeys(parts)) or None


def _extract_detail_description(detail: dict[str, Any]) -> str | None:
    job_ad = detail.get("jobAd")
    if not isinstance(job_ad, dict):
        return None
    sections = job_ad.get("sections")
    if not isinstance(sections, dict):
        return None
    parts: list[str] = []
    for key in (
        "jobDescription",
        "companyDescription",
        "qualifications",
        "additionalInformation",
    ):
        section = sections.get(key)
        if isinstance(section, dict):
            text = section.get("text")
            if text:
                parts.append(text)
    return "\n\n".join(parts) if parts else None


def _normalize_employment_type(label: str | None) -> str | None:
    if not label:
        return None
    lower = label.lower().strip()
    mapping = {
        "full-time": "full-time",
        "part-time": "part-time",
        "contract": "contract",
        "temporary": "temporary",
        "internship": "internship",
    }
    return mapping.get(lower, lower)
