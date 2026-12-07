from __future__ import annotations

import argparse
import asyncio
import fcntl
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import func, select

from scraper.company_loader import careers_urls_for, deactivate_expired_jobs
from scraper.config import REPO_ROOT, Settings, load_settings
from scraper.database import dispose_engine, init_db, session_scope
from scraper.deduplicator import (
    ReconcileStats,
    identity_for_job,
    identity_for_raw,
    reconcile_company_jobs,
)
from scraper.models import Company, Job, ScrapeLog
from scraper.normalizer import Normalizer
from scraper.scrapers.ats_discovery import discover
from scraper.scrapers.base import RawJob, ScrapeResult
from scraper.scrapers.pipeline import ScrapePipeline

logger = logging.getLogger(__name__)

PROGRESS_EVERY = 25


@dataclass
class CycleStats:
    companies_attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    blocked_skipped: int = 0
    jobs_found: int = 0
    inserted: int = 0
    updated: int = 0
    reactivated: int = 0
    deactivated: int = 0
    deactivations_skipped: int = 0
    expired: int = 0
    salvaged: int = 0
    method_counts: dict = field(default_factory=dict)

    def summary(self) -> str:
        methods = " ".join(
            f"{method}={count}" for method, count in sorted(self.method_counts.items())
        )
        return (
            f"companies={self.companies_attempted} ok={self.succeeded} "
            f"failed={self.failed} blocked_skipped={self.blocked_skipped} "
            f"jobs_found={self.jobs_found} | "
            f"db: inserted={self.inserted} updated={self.updated} "
            f"reactivated={self.reactivated} deactivated={self.deactivated} "
            f"deactivation_skips={self.deactivations_skipped} expired={self.expired} "
            f"cut_short={self.salvaged}"
            + (f" | via {methods}" if methods else "")
        )


async def _scrape_with_company(
    pipeline: ScrapePipeline, company: Company
) -> tuple[Company, ScrapeResult]:
    result = await pipeline.scrape_company(company)
    return company, result


def persist_result(
    normalizer: Normalizer,
    company: Company,
    result: ScrapeResult,
) -> tuple[int, ReconcileStats | None]:
    if not result.success:
        with session_scope() as session:
            managed = session.get(Company, company.id)
            if managed is not None:
                managed.consecutive_failures = (managed.consecutive_failures or 0) + 1
            session.add(
                ScrapeLog(
                    company_id=company.id,
                    started_at=datetime.now(timezone.utc),
                    finished_at=datetime.now(timezone.utc),
                    status="failed",
                    jobs_found=0,
                    error_message=(result.error or "unknown error")[:500],
                    scrape_method=result.method,
                )
            )
        return 0, None

    with session_scope() as session:
        managed = session.get(Company, company.id)
        if managed is None:
            return 0, None
        keep_stored_descriptions(session, company.id, result.jobs)
        normalized_jobs = [
            normalizer.normalize(
                raw,
                audio_scope=managed.audio_scope or "native",
                company_category=managed.category,
                company_name=managed.name,
            )
            for raw in result.jobs
        ]
        stats = reconcile_company_jobs(
            session,
            managed,
            normalized_jobs,
            result.trust_empty,
            allow_deactivation=not result.partial,
        )
        finished_at = datetime.now(timezone.utc)
        session.add(
            ScrapeLog(
                company_id=company.id,
                started_at=finished_at,
                finished_at=finished_at,
                status="success",
                jobs_found=len(normalized_jobs),
                error_message=(result.error or "")[:500] or None,
                scrape_method=result.method,
            )
        )
        managed.last_scraped_at = finished_at
        managed.consecutive_failures = 0
        return len(normalized_jobs), stats


def keep_stored_descriptions(session, company_id: int, jobs: list[RawJob]) -> None:
    missing = [job for job in jobs if not (job.description or "").strip()]
    if not missing:
        return
    rows = session.execute(
        select(Job).where(
            Job.company_id == company_id,
            Job.source == "scraper",
            Job.description.is_not(None),
        )
    ).scalars()
    stored = {
        ident: row
        for row in rows
        if row.description and (ident := identity_for_job(row)) is not None
    }
    for job in missing:
        row = stored.get(identity_for_raw(job))
        if row is None:
            continue
        job.description = row.description
        if not job.location and row.location:
            job.location = row.location
        if not job.job_type and row.job_type:
            job.job_type = row.job_type
        if job.posted_date is None and row.posted_date is not None:
            job.posted_date = row.posted_date
        if job.salary_min is None and job.salary_max is None and (
            row.salary_min is not None or row.salary_max is not None
        ):
            job.salary_min = row.salary_min
            job.salary_max = row.salary_max
            job.salary_currency = row.salary_currency


async def run_cycle(
    settings: Settings,
    limit: int | None,
    only_slug: str | None,
    skip_load: bool,
) -> CycleStats:
    from scraper.company_loader import load_companies, read_companies_file

    if not skip_load:
        companies_data = read_companies_file(
            settings.data_dir / "audio_companies_final.json"
        )
        with session_scope() as session:
            stats = load_companies(session, companies_data)
        logger.info("company sync: %s", stats.summary())

    query = select(Company).where(Company.verified.is_(True), Company.careers_url.is_not(None))
    if only_slug:
        query = query.where(Company.slug == only_slug)
    else:
        query = query.where(Company.scrape_blocked.is_not(True))
    query = query.order_by(Company.name)
    with session_scope() as session:
        blocked_skipped = 0
        if not only_slug:
            blocked_skipped = session.execute(
                select(func.count(Company.id)).where(
                    Company.verified.is_(True),
                    Company.careers_url.is_not(None),
                    Company.scrape_blocked.is_(True),
                )
            ).scalar_one()
        companies = session.execute(query).scalars().all()
        detached = [
            Company(
                id=c.id,
                name=c.name,
                slug=c.slug,
                category=c.category,
                careers_url=c.careers_url,
                extra_careers_urls=c.extra_careers_urls,
                website_url=c.website_url,
                verified=c.verified,
                source=c.source,
                scrape_method=c.scrape_method,
                audio_scope=c.audio_scope,
                ats_type=c.ats_type,
                ats_slug=c.ats_slug,
                priority=bool(c.priority),
            )
            for c in companies
        ]
    if limit:
        detached = detached[:limit]

    scrape_list, skip_list = _dedupe_shared_urls(detached)
    scrape_list.sort(key=lambda c: not c.priority)
    if skip_list:
        _deactivate_duplicate_jobs(skip_list)
        logger.info(
            "dedup: %d companies share URLs with already-scraped companies, "
            "deactivated their jobs",
            len(skip_list),
        )

    cycle = CycleStats(companies_attempted=len(scrape_list), blocked_skipped=blocked_skipped)
    with session_scope() as session:
        cycle.expired = deactivate_expired_jobs(session)
    if cycle.expired:
        logger.info("expiry: deactivated %d expired community job(s)", cycle.expired)
    if not scrape_list:
        return cycle

    normalizer = Normalizer(settings)
    pipeline = ScrapePipeline(settings)
    total = len(scrape_list)
    completed = 0
    started = time.monotonic()

    try:
        tasks = [
            asyncio.ensure_future(_scrape_with_company(pipeline, c)) for c in scrape_list
        ]
        for fut in asyncio.as_completed(tasks):
            company, result = await fut
            completed += 1
            try:
                found, detail = persist_result(normalizer, company, result)
            except Exception:
                logger.exception("persist failed for %s", company.name)
                cycle.failed += 1
                continue

            if result.success:
                cycle.succeeded += 1
                cycle.jobs_found += found
                cycle.method_counts[result.method] = (
                    cycle.method_counts.get(result.method, 0) + 1
                )
                if result.salvaged:
                    cycle.salvaged += 1
                if detail is not None:
                    cycle.inserted += detail.inserted
                    cycle.updated += detail.updated
                    cycle.reactivated += detail.reactivated
                    cycle.deactivated += detail.deactivated
                    if detail.skipped_deactivation:
                        cycle.deactivations_skipped += 1
                logger.debug(
                    "%s ok via %s: %d jobs (%s)",
                    company.name,
                    result.method,
                    found,
                    detail.summary() if detail else "n/a",
                )
            else:
                cycle.failed += 1
                logger.info("%s FAILED via %s: %s", company.name, result.method, result.error)

            if completed % PROGRESS_EVERY == 0 or completed == total:
                elapsed = time.monotonic() - started
                print(
                    f"progress {completed}/{total} ({elapsed:.0f}s) — "
                    f"ok={cycle.succeeded} failed={cycle.failed}",
                    flush=True,
                )
    finally:
        await pipeline.close()

    return cycle


def _dedupe_shared_urls(
    companies: list[Company],
) -> tuple[list[Company], list[Company]]:
    seen_urls: set[str] = set()
    seen_boards: set[tuple[str, str]] = set()
    scrape_list: list[Company] = []
    skip_list: list[Company] = []
    for c in companies:
        url = (c.careers_url or "").strip().lower()
        board = (
            ((c.ats_type or "").strip().lower(), (c.ats_slug or "").strip().lower())
            if c.ats_type
            else None
        )
        if url in seen_urls:
            skip_list.append(c)
            continue
        if board is not None and board in seen_boards:
            logger.info(
                "dedup: skipping %s, board %s/%s already claimed",
                c.name,
                board[0],
                board[1],
            )
            skip_list.append(c)
            continue
        for extra in careers_urls_for(c):
            seen_urls.add(extra.strip().lower())
        seen_urls.add(url)
        if board is not None and _url_corroborates_board(c.careers_url, board):
            seen_boards.add(board)
        scrape_list.append(c)
    return scrape_list, skip_list


def _url_corroborates_board(careers_url: Optional[str], board: tuple[str, str]) -> bool:
    url = (careers_url or "").strip()
    if not url:
        return False
    for ats_type, ats_slug in discover(url, url):
        if (ats_type.strip().lower(), ats_slug.strip().lower()) == board:
            return True
    return False


def _deactivate_duplicate_jobs(companies: list[Company]) -> None:
    if not companies:
        return
    from sqlalchemy import update as sa_update

    company_ids = [c.id for c in companies]
    with session_scope() as session:
        session.execute(
            sa_update(Company)
            .where(Company.id.in_(company_ids))
            .values(last_scraped_at=datetime.now(timezone.utc))
        )
        session.execute(
            sa_update(Job)
            .where(
                Job.company_id.in_(company_ids),
                Job.source == "scraper",
                Job.is_active.is_(True),
                Job.is_active_override.is_not(True),
            )
            .values(is_active=False)
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ASoundJob scraper")
    parser.add_argument("--once", action="store_true", help="Run a single scrape cycle (default)")
    parser.add_argument("--limit", type=int, default=None, help="Scrape at most N companies")
    parser.add_argument("--company", type=str, default=None, help="Scrape a single company by slug")
    parser.add_argument("--skip-load", action="store_true", help="Skip company JSON sync")
    parser.add_argument("--verbose", action="store_true", help="Debug logging")
    return parser.parse_args(argv)


SCRAPE_LOCK_PATH = REPO_ROOT / ".scrape.lock"
ALREADY_RUNNING_EXIT_CODE = 75


@contextmanager
def scrape_lock(path: Path) -> Iterator[bool]:
    handle = open(path, "w")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        handle.close()


def main(argv: list[str] | None = None) -> int:
    with scrape_lock(SCRAPE_LOCK_PATH) as acquired:
        if not acquired:
            print("Another scrape is already running; not starting a second one.", flush=True)
            return ALREADY_RUNNING_EXIT_CODE
        return _run(argv)


def _run(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    settings = load_settings()
    init_db()
    started = time.monotonic()
    try:
        cycle = asyncio.run(run_cycle(settings, args.limit, args.company, args.skip_load))
    except KeyboardInterrupt:
        print("\nInterrupted", flush=True)
        return 130
    finally:
        dispose_engine()

    elapsed = time.monotonic() - started
    print(f"\nCycle complete in {elapsed:.0f}s\n{cycle.summary()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
