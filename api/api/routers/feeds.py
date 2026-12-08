from __future__ import annotations

import html
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime
from html.parser import HTMLParser
from typing import Optional, Union
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.database import get_db
from api.query import apply_job_filters, fetch_job_page
from api.routers.categories import load_categories
from scraper.models import Job

router = APIRouter(tags=["feeds"])

DEFAULT_SITE_URL = "https://asoundjob.com"
MAX_FEED_LIMIT = 50
MAX_SNIPPET_CHARS = 300

_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]{0,15}(?:\s[^<>]{0,200})?/?>")

_CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "CAD": "CA$",
    "AUD": "A$",
}

_SENIORITY_LABELS = {
    "internship": "Internship",
    "entry": "Entry-level",
    "mid": "Mid-level",
    "senior": "Senior",
    "lead": "Lead",
    "manager": "Manager",
    "director": "Director",
    "executive": "Executive",
}


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, Optional[str]]]
    ) -> None:
        if tag in ("p", "br", "li", "div", "h1", "h2", "h3", "h4", "tr"):
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if data:
            self._parts.append(data)

    def get_text(self) -> str:
        return " ".join("".join(self._parts).split())


def _site_url() -> str:
    raw = (os.environ.get("SITE_URL") or DEFAULT_SITE_URL).strip()
    return (raw or DEFAULT_SITE_URL).rstrip("/")


def _strip_xml_invalid(text: str) -> str:
    return "".join(ch for ch in text if ch in ("\t", "\n", "\r") or ord(ch) >= 0x20)


def _parse_multi(value: Union[str, list[str], None]) -> Optional[list[str]]:
    if value is None:
        return None
    raw_items = [value] if isinstance(value, str) else list(value)
    parsed: list[str] = []
    for raw in raw_items:
        if not raw:
            continue
        for chunk in raw.split(","):
            item = chunk.strip()
            if item and item not in parsed:
                parsed.append(item)
    return parsed or None


def _category_name_map() -> dict[str, str]:
    try:
        categories = load_categories()
    except OSError:
        return {}
    return {
        str(cat["id"]): str(cat["name"])
        for cat in categories
        if isinstance(cat, dict) and cat.get("id") and cat.get("name")
    }


def _clean_description(raw: Optional[str], max_chars: int = MAX_SNIPPET_CHARS) -> str:
    if not raw:
        return ""
    if _HTML_TAG_RE.search(raw):
        parser = _HTMLTextExtractor()
        parser.feed(raw)
        parser.close()
        cleaned = parser.get_text()
    else:
        cleaned = " ".join(html.unescape(raw).split())
    cleaned = _strip_xml_invalid(cleaned)
    if len(cleaned) <= max_chars:
        return cleaned
    clipped = cleaned[: max_chars - 1].rsplit(" ", 1)[0]
    if len(clipped) < max_chars // 2:
        clipped = cleaned[: max_chars - 1]
    return f"{clipped.rstrip(' .,;:-')}…"


def _format_salary(
    salary_min: Optional[int],
    salary_max: Optional[int],
    currency: Optional[str],
) -> Optional[str]:
    if salary_min is None and salary_max is None:
        return None
    code = (currency or "USD").upper()
    symbol = _CURRENCY_SYMBOLS.get(code)

    def _fmt(amount: int) -> str:
        if symbol:
            return f"{symbol}{amount:,}"
        return f"{code} {amount:,}"

    if salary_min is not None and salary_max is not None and salary_min != salary_max:
        return f"{_fmt(salary_min)}–{_fmt(salary_max)}"
    amount = salary_min if salary_min is not None else salary_max
    assert amount is not None
    return _fmt(amount)


def _format_location(location: Optional[str], remote: bool) -> Optional[str]:
    loc = (location or "").strip()
    if loc and remote:
        if "remote" in loc.lower():
            return loc
        return f"{loc} (Remote)"
    if loc:
        return loc
    if remote:
        return "Remote"
    return None


def _job_pub_datetime(job: Job) -> datetime:
    if job.posted_date is not None:
        return datetime(
            job.posted_date.year,
            job.posted_date.month,
            job.posted_date.day,
            tzinfo=timezone.utc,
        )
    if job.created_at is not None:
        if job.created_at.tzinfo is None:
            return job.created_at.replace(tzinfo=timezone.utc)
        return job.created_at.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def _build_channel_title(
    categories: Optional[list[str]],
    seniorities: Optional[list[str]],
    job_types: Optional[list[str]],
    country: Optional[str],
    remote: Optional[bool],
    search: Optional[str],
    company: Optional[str],
    location: Optional[str],
    salary_min: Optional[int],
    salary_max: Optional[int],
    category_names: dict[str, str],
) -> str:
    base = "ASoundJob — Audio Industry Jobs"
    parts: list[str] = []
    if categories:
        labels = [category_names.get(cat, cat) for cat in categories]
        parts.append(", ".join(labels))
    if seniorities:
        parts.append(", ".join(_SENIORITY_LABELS.get(s.lower(), s) for s in seniorities))
    if job_types:
        parts.append(", ".join(job_types))
    if company and company.strip():
        parts.append(company.strip())
    if country:
        parts.append(country.upper())
    if location and location.strip():
        parts.append(location.strip())
    if remote is True:
        parts.append("Remote")
    elif remote is False:
        parts.append("On-site")
    if salary_min is not None or salary_max is not None:
        if salary_min is not None and salary_max is not None:
            parts.append(f"${salary_min:,}–${salary_max:,}")
        elif salary_min is not None:
            parts.append(f"${salary_min:,}+")
        elif salary_max is not None:
            parts.append(f"Up to ${salary_max:,}")
    if search and search.strip():
        parts.append(f'"{search.strip()}"')
    if not parts:
        return base
    return f"{base} ({' · '.join(parts)})"


def _build_channel_link(
    site_url: str,
    categories: Optional[list[str]],
    seniorities: Optional[list[str]],
    job_types: Optional[list[str]],
    country: Optional[str],
    remote: Optional[bool],
    search: Optional[str],
    company: Optional[str],
    location: Optional[str],
    salary_min: Optional[int],
    salary_max: Optional[int],
    include_unrelated: bool,
) -> str:
    params: list[tuple[str, str]] = []
    if categories:
        params.append(("category", ",".join(categories)))
    if seniorities:
        params.append(("seniority", ",".join(seniorities)))
    if job_types:
        params.append(("job_type", ",".join(job_types)))
    if country:
        params.append(("country", country.upper()))
    if remote is not None:
        params.append(("remote", "true" if remote else "false"))
    if search and search.strip():
        params.append(("search", search.strip()))
    if company and company.strip():
        params.append(("company", company.strip()))
    if location and location.strip():
        params.append(("location", location.strip()))
    if salary_min is not None:
        params.append(("salary_min", str(salary_min)))
    if salary_max is not None:
        params.append(("salary_max", str(salary_max)))
    if include_unrelated:
        params.append(("include_unrelated", "true"))
    if not params:
        return f"{site_url}/jobs"
    return f"{site_url}/jobs?{urlencode(params)}"


def _build_item_description(job: Job) -> str:
    meta: list[str] = []
    company_name = job.company.name if job.company is not None else None
    if company_name:
        meta.append(company_name)
    loc = _format_location(job.location, bool(job.remote))
    if loc:
        meta.append(loc)
    salary = _format_salary(job.salary_min, job.salary_max, job.salary_currency)
    if salary:
        meta.append(salary)
    if job.seniority:
        meta.append(_SENIORITY_LABELS.get(job.seniority.lower(), job.seniority))
    if job.job_type:
        meta.append(job.job_type)
    snippet = _clean_description(job.description)
    header = " | ".join(_strip_xml_invalid(part) for part in meta)
    if header and snippet:
        return f"{header}\n\n{snippet}"
    return header or snippet


@router.get("/api/jobs/rss")
def jobs_rss(
    category: Optional[list[str]] = Query(None),
    seniority: Optional[list[str]] = Query(None),
    job_type: Optional[list[str]] = Query(None),
    country: Optional[str] = Query(None, min_length=2, max_length=2),
    remote: Optional[bool] = None,
    search: Optional[str] = None,
    company: Optional[str] = Query(None, max_length=120),
    location: Optional[str] = None,
    salary_min: Optional[int] = Query(None, ge=0),
    salary_max: Optional[int] = Query(None, ge=0),
    include_unrelated: bool = False,
    limit: int = Query(MAX_FEED_LIMIT, ge=1, le=MAX_FEED_LIMIT),
    db: Session = Depends(get_db),
) -> Response:
    categories = _parse_multi(category)
    seniorities = _parse_multi(seniority)
    job_types = _parse_multi(job_type)
    safe_limit = min(max(1, limit), MAX_FEED_LIMIT)

    stmt = apply_job_filters(
        select(Job),
        category=categories,
        seniority=seniorities,
        job_type=job_types,
        salary_min=salary_min,
        salary_max=salary_max,
        company=company,
        location=location,
        country=country,
        remote=remote,
        search=search,
        include_unrelated=include_unrelated,
    )
    jobs, _ = fetch_job_page(
        db,
        stmt,
        1,
        safe_limit,
        sort="newest",
        country_first=country,
        search=search,
    )

    site_url = _site_url()
    category_names = _category_name_map()
    channel_title = _build_channel_title(
        categories=categories,
        seniorities=seniorities,
        job_types=job_types,
        country=country,
        remote=remote,
        search=search,
        company=company,
        location=location,
        salary_min=salary_min,
        salary_max=salary_max,
        category_names=category_names,
    )
    channel_link = _build_channel_link(
        site_url=site_url,
        categories=categories,
        seniorities=seniorities,
        job_types=job_types,
        country=country,
        remote=remote,
        search=search,
        company=company,
        location=location,
        salary_min=salary_min,
        salary_max=salary_max,
        include_unrelated=include_unrelated,
    )

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = _strip_xml_invalid(channel_title)
    ET.SubElement(channel, "link").text = channel_link
    ET.SubElement(channel, "description").text = (
        f"Latest roles from {_strip_xml_invalid(channel_title)}."
    )
    ET.SubElement(channel, "language").text = "en-us"

    item_dates = [_job_pub_datetime(job) for job in jobs]
    last_build = max(item_dates) if item_dates else datetime.now(timezone.utc)
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(last_build, usegmt=True)

    for job, pub_dt in zip(jobs, item_dates):
        item = ET.SubElement(channel, "item")
        company_name = job.company.name if job.company is not None else None
        raw_title = f"{job.title} — {company_name}" if company_name else job.title
        item_url = f"{site_url}/jobs/{job.id}"

        ET.SubElement(item, "title").text = _strip_xml_invalid(raw_title)
        ET.SubElement(item, "link").text = item_url
        ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = item_url
        ET.SubElement(item, "pubDate").text = format_datetime(pub_dt, usegmt=True)
        ET.SubElement(item, "description").text = _build_item_description(job)

        for cat_id in job.job_categories or []:
            if not cat_id:
                continue
            ET.SubElement(item, "category").text = _strip_xml_invalid(
                category_names.get(cat_id, cat_id)
            )

    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return Response(
        content=xml_bytes,
        media_type="application/rss+xml; charset=utf-8",
        headers={"Cache-Control": "public, max-age=900"},
    )
