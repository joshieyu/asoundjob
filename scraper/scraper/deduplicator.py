from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from scraper.models import Company, Job
from scraper.normalizer import NormalizedJob
from scraper.overrides import effective_categories, effective_is_active, effective_is_audio
from scraper.scrapers.base import RawJob


@dataclass
class ReconcileStats:
    inserted: int = 0
    updated: int = 0
    reactivated: int = 0
    deactivated: int = 0
    skipped_deactivation: bool = False

    def summary(self) -> str:
        parts = [
            f"inserted={self.inserted}",
            f"updated={self.updated}",
            f"reactivated={self.reactivated}",
            f"deactivated={self.deactivated}",
        ]
        if self.skipped_deactivation:
            parts.append("skipped_deactivation=True")
        return " ".join(parts)


def _url_identity(url: str) -> str:
    cleaned = url.strip().lower().split("#", 1)[0].rstrip("/")
    return cleaned


LOCALE_SEGMENT_RE = re.compile(r"^[a-z]{2}(?:[-_][a-z]{2})?$")


def loose_url_identity(url: str) -> str:
    parts = urlsplit(url.strip().lower())
    segments = [
        segment
        for segment in parts.path.split("/")
        if segment and not LOCALE_SEGMENT_RE.match(segment)
    ]
    return f"{parts.netloc}/{'/'.join(segments)}"


def _loose_index(rows: list[Job]) -> dict[str, Job]:
    index: dict[str, Job] = {}
    ambiguous: set[str] = set()
    for row in rows:
        if not row.external_id or not row.url:
            continue
        key = loose_url_identity(row.url)
        if key in index:
            ambiguous.add(key)
        index[key] = row
    for key in ambiguous:
        index.pop(key, None)
    return index


def _fill_blanks(row: Job, normalized: NormalizedJob) -> None:
    for field in ("description", "location", "country", "job_type"):
        if not getattr(row, field) and getattr(normalized, field):
            setattr(row, field, getattr(normalized, field))
    if row.salary_min is None and normalized.salary_min is not None:
        row.salary_min = normalized.salary_min
        row.salary_max = normalized.salary_max
        row.salary_currency = normalized.salary_currency
    if row.posted_date is None and normalized.posted_date is not None:
        row.posted_date = settled_posted_date(row, normalized.posted_date)


FIRST_SEEN_SLACK = timedelta(days=1)


def settled_posted_date(row: Job, posted: date) -> date:
    if row.created_at is None:
        return posted
    first_seen = row.created_at.date()
    if posted <= first_seen + FIRST_SEEN_SLACK:
        return posted
    if row.posted_date is not None and row.posted_date <= first_seen + FIRST_SEEN_SLACK:
        return row.posted_date
    return first_seen


def identity_for_raw(raw: RawJob | NormalizedJob) -> str:
    if getattr(raw, "external_id", None):
        return f"ext:{raw.external_id}"
    return f"url:{_url_identity(raw.url)}"


PAGINATION_QUERY_KEYS = frozenset({"page", "pg", "offset", "start"})


def seed_query_keys(urls: list[str]) -> frozenset:
    if len(urls) < 2:
        return frozenset()
    keys = set(PAGINATION_QUERY_KEYS)
    for url in urls:
        query = urlsplit(url.strip()).query
        for key, _ in parse_qsl(query, keep_blank_values=True):
            keys.add(key.strip().lower())
    return frozenset(keys)


def merge_identity(raw: RawJob | NormalizedJob, seed_keys: frozenset) -> str:
    if getattr(raw, "external_id", None):
        return f"ext:{raw.external_id}"
    if not seed_keys:
        return f"url:{_url_identity(raw.url)}"
    parts = urlsplit(raw.url.strip())
    kept = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.strip().lower() not in seed_keys
    ]
    rebuilt = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment)
    )
    return f"url:{_url_identity(rebuilt)}"


def identity_for_job(job: Job) -> Optional[str]:
    if job.external_id:
        return f"ext:{job.external_id}"
    if job.url:
        return f"url:{_url_identity(job.url)}"
    return None


def reconcile_company_jobs(
    session: Session,
    company: Company,
    fetched: list[NormalizedJob],
    trust_empty: bool,
    allow_deactivation: bool = True,
) -> ReconcileStats:
    stats = ReconcileStats()

    existing_rows = (
        session.execute(
            select(Job).where(Job.company_id == company.id, Job.source == "scraper")
        )
        .scalars()
        .all()
    )
    by_identity = {
        ident: row
        for row in existing_rows
        if (ident := identity_for_job(row)) is not None
    }

    by_bare_url = {
        _url_identity(row.url): row
        for row in existing_rows
        if not row.external_id and row.url
    }

    by_loose_url = _loose_index(list(existing_rows))

    fetched_identities: set[str] = set()
    for normalized in fetched:
        ident = identity_for_raw(normalized)
        fetched_identities.add(ident)
        row = by_identity.get(ident)
        if row is None and not normalized.external_id:
            sighted = by_loose_url.get(loose_url_identity(normalized.url))
            if sighted is not None:
                sighted_ident = identity_for_job(sighted)
                if sighted_ident is not None:
                    fetched_identities.add(sighted_ident)
                _fill_blanks(sighted, normalized)
                if not sighted.is_active and effective_is_active(sighted, True):
                    sighted.is_active = True
                    stats.reactivated += 1
                stats.updated += 1
                continue
        if row is None and normalized.external_id:
            row = by_bare_url.pop(_url_identity(normalized.url), None)
            if row is not None:
                row.external_id = normalized.external_id
                by_identity[ident] = row
        if row is None:
            row = Job(
                company_id=company.id,
                title=normalized.title,
                description=normalized.description,
                url=normalized.url,
                location=normalized.location,
                country=normalized.country,
                remote=normalized.remote,
                job_type=normalized.job_type,
                seniority=normalized.seniority,
                salary_min=normalized.salary_min,
                salary_max=normalized.salary_max,
                salary_currency=normalized.salary_currency,
                job_categories=normalized.job_categories,
                posted_date=normalized.posted_date,
                relevance_score=normalized.relevance_score,
                is_audio_related=normalized.is_audio_related,
                expires_date=None,
                is_active=True,
                external_id=normalized.external_id,
                source="scraper",
            )
            session.add(row)
            by_identity[ident] = row
            stats.inserted += 1
            continue

        row.title = normalized.title
        row.description = normalized.description
        row.url = normalized.url
        row.location = normalized.location
        row.country = normalized.country
        row.remote = normalized.remote
        row.job_type = normalized.job_type
        row.seniority = normalized.seniority
        row.salary_min = normalized.salary_min
        row.salary_max = normalized.salary_max
        row.salary_currency = normalized.salary_currency
        row.job_categories = effective_categories(row, normalized.job_categories)
        row.relevance_score = normalized.relevance_score
        row.is_audio_related = effective_is_audio(row, normalized.is_audio_related)
        if normalized.posted_date is not None:
            row.posted_date = settled_posted_date(row, normalized.posted_date)
        if not row.is_active and effective_is_active(row, True):
            row.is_active = True
            stats.reactivated += 1
        stats.updated += 1

    can_deactivate = allow_deactivation and (trust_empty or len(fetched) > 0)
    for row in existing_rows:
        if not row.is_active:
            continue
        ident = identity_for_job(row)
        if ident is not None and ident in fetched_identities:
            continue
        if can_deactivate:
            next_active = effective_is_active(row, False)
            if next_active != row.is_active:
                row.is_active = next_active
                stats.deactivated += 1
        else:
            stats.skipped_deactivation = True

    return stats
