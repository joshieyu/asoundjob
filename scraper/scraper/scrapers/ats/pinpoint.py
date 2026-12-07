from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any

from scraper.countries import detect_country
from scraper.scrapers.base import BaseScraper, RawJob
from scraper.scrapers.fetch import fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

URL_PATTERN = re.compile(
    r"^https?://(?P<slug>[a-z0-9-]{1,63})\.pinpointhq\.com",
    re.IGNORECASE,
)

API_PATH = "/postings.json"
COMP_MULTIPLIERS = {
    "yearly": 1,
    "annual": 1,
    "annually": 1,
    "per_year": 1,
    "hourly": 2080,
    "per_hour": 2080,
}
MIN_ANNUAL_SALARY = 10_000
MAX_ANNUAL_SALARY = 5_000_000


class PinpointScraper(BaseScraper):
    name = "pinpoint"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "pinpoint":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = URL_PATTERN.match(url.strip())
        return match.group("slug") if match else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No pinpoint slug in {company.careers_url}")
        base = f"https://{slug}.pinpointhq.com"
        data = await asyncio.to_thread(
            fetch_json, f"{base}{API_PATH}", self.settings
        )
        return parse_postings(data)


def parse_postings(data: Any) -> list[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("Unexpected pinpoint payload: expected a dict")
    postings = data.get("data")
    if not isinstance(postings, list):
        raise ValueError("Unexpected pinpoint data field: expected a list")
    jobs: list[RawJob] = []
    for item in postings:
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        url = item.get("url") or ""
        if not title or not url:
            continue
        location = _format_location(item.get("location"))
        description_parts: list[str] = []
        for field in (
            "description",
            "key_responsibilities",
            "skills_knowledge_expertise",
            "benefits_description",
        ):
            text = item.get(field)
            if isinstance(text, str) and text.strip():
                description_parts.append(text)
        description = "\n\n".join(description_parts) if description_parts else None
        emp_type = item.get("employment_type")
        job_type = _normalize_employment_type(emp_type)
        workplace = str(item.get("workplace_type") or "").strip().lower()
        remote = workplace == "remote"
        external_id = str(item.get("id") or "")
        salary_min, salary_max, salary_currency = _parse_compensation(item)
        jobs.append(
            RawJob(
                title=title,
                url=url,
                external_id=external_id or None,
                location=location,
                description=description,
                job_type=job_type,
                posted_date=parse_date(
                    item.get("published_at")
                    or item.get("created_at")
                    or item.get("updated_at")
                ),
                remote_hint=remote,
                salary_min=salary_min,
                salary_max=salary_max,
                salary_currency=salary_currency,
            )
        )
    return jobs


def _format_location(location_obj: Any) -> str | None:
    if isinstance(location_obj, str):
        return location_obj.strip() or None
    if not isinstance(location_obj, dict):
        return None
    base = str(location_obj.get("name") or location_obj.get("city") or "").strip()
    if not base:
        parts = [
            str(location_obj.get(k) or "").strip()
            for k in ("city", "province", "country")
            if location_obj.get(k)
        ]
        return ", ".join(p for p in parts if p) or None
    if detect_country(base) is not None:
        return base
    extras = [
        str(location_obj.get(k) or "").strip()
        for k in ("province", "country")
        if location_obj.get(k)
        and str(location_obj.get(k) or "").strip().lower() not in base.lower()
    ]
    return ", ".join([base, *extras]) if extras else base


def _parse_compensation(item: dict[str, Any]) -> tuple[int | None, int | None, str | None]:
    freq = str(item.get("compensation_frequency") or "yearly").strip().lower()
    multiplier = COMP_MULTIPLIERS.get(freq)
    if multiplier is None:
        return None, None, None
    low = _annual_amount(item.get("compensation_minimum"), multiplier)
    high = _annual_amount(item.get("compensation_maximum"), multiplier)
    if low is None and high is None:
        return None, None, None
    if low is not None and high is not None and high < low:
        return None, None, None
    currency_raw = item.get("compensation_currency")
    currency = (
        currency_raw.strip().upper()
        if isinstance(currency_raw, str) and currency_raw.strip()
        else None
    )
    return low, high, currency


def _annual_amount(value: Any, multiplier: int) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(str(value).replace(",", "").strip())
    except ValueError:
        return None
    if num <= 0:
        return None
    annual = int(round(num * multiplier))
    return annual if MIN_ANNUAL_SALARY <= annual <= MAX_ANNUAL_SALARY else None


def _normalize_employment_type(value: str | None) -> str | None:
    if not value:
        return None
    lower = value.lower().strip()
    mapping = {
        "full_time": "full-time",
        "full-time": "full-time",
        "part_time": "part-time",
        "part-time": "part-time",
        "contract": "contract",
        "temporary": "temporary",
        "internship": "internship",
    }
    return mapping.get(lower, lower.replace(" ", "-"))
