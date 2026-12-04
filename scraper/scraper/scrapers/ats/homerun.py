from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError
from scraper.scrapers.fetch import fetch_html

if TYPE_CHECKING:
    from scraper.models import Company

HOST_PATTERN = re.compile(r"^(?P<slug>[a-z0-9-]{1,63})\.homerun\.co$", re.IGNORECASE)
ATOM = "{http://www.w3.org/2005/Atom}"
GENERAL_APPLICATION = re.compile(r"^(?:general|open|spontaneous) applications?$", re.IGNORECASE)


def homerun_slug(company: Company) -> str | None:
    if company.ats_type == "homerun" and company.ats_slug:
        return company.ats_slug
    host = urlsplit((company.careers_url or "").strip()).netloc
    match = HOST_PATTERN.match(host)
    return match.group("slug").lower() if match else None


class HomerunScraper(BaseScraper):
    name = "homerun"

    def can_handle(self, company: Company) -> bool:
        return homerun_slug(company) is not None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        slug = homerun_slug(company)
        if not slug:
            raise ScrapeError(f"No homerun board in {company.careers_url}")
        feed = await asyncio.to_thread(
            fetch_html, f"https://feed.homerun.co/{slug}", self.settings
        )
        return parse_feed(feed)


def parse_feed(feed: str) -> list[RawJob]:
    if "<!ENTITY" in feed or "<!DOCTYPE" in feed:
        raise ScrapeError("homerun feed declares entities; refusing to parse")
    try:
        root = ElementTree.fromstring(feed.strip())
    except ElementTree.ParseError as exc:
        raise ScrapeError(f"homerun feed is not valid XML: {exc}") from exc
    if root.tag != f"{ATOM}feed":
        raise ScrapeError("homerun feed is not an atom feed")
    jobs: list[RawJob] = []
    for entry in root.findall(f"{ATOM}entry"):
        title = (entry.findtext(f"{ATOM}title") or "").strip()
        link = _link(entry)
        if not title or not link or GENERAL_APPLICATION.match(title):
            continue
        description = (entry.findtext(f"{ATOM}description") or "").strip()
        summary = (entry.findtext(f"{ATOM}summary") or "").strip()
        jobs.append(
            RawJob(
                title=title,
                url=link,
                external_id=(entry.findtext(f"{ATOM}id") or "").strip() or link,
                location=_name(entry, "location"),
                description=description or summary or None,
                posted_date=_updated(entry.findtext(f"{ATOM}updated")),
                job_type=_name(entry, "type"),
            )
        )
    return jobs


def _link(entry: ElementTree.Element) -> str:
    for link in entry.findall(f"{ATOM}link"):
        href = (link.get("href") or "").strip()
        if href and link.get("rel", "alternate") == "alternate":
            return href
    return ""


def _name(entry: ElementTree.Element, tag: str) -> str | None:
    value = (entry.findtext(f"{ATOM}{tag}/{ATOM}name") or "").strip()
    return value or None


def _updated(value: str | None) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None
