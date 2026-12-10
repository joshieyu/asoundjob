from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

import requests
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from scraper.config import REPO_ROOT, load_settings
from scraper.database import dispose_engine, init_db, session_scope
from scraper.models import Company, Job

logger = logging.getLogger(__name__)

DEFAULT_SITE_URL = "https://asoundjob.com"
DEFAULT_HOURS = 24
DEFAULT_MAX_JOBS = 20
DISCORD_USERNAME = "ASoundJob"
HTTP_TIMEOUT_SECONDS = 15

MAX_DISCORD_EMBEDS = 10
MAX_EMBED_TITLE = 256
MAX_EMBED_DESCRIPTION = 4096
MAX_TOTAL_EMBED_CHARS = 6000
MAX_FOOTER_TEXT = 2048

EARLY_CAREER_SENIORITIES = ("internship", "entry")
INTERNSHIP_GROUP = "Internships"
EARLY_CAREER_GROUP = "Entry-Level"
OTHER_CATEGORY_GROUP = "Other Audio Roles"
MORE_ROLES_GROUP = "More Audio Roles"
EXCLUDED_CATEGORIES = frozenset({"audiology_hearing"})
MERGED_CATEGORIES = {
    "sales_marketing_cs": "Sales, Marketing & Business",
    "business_operations": "Sales, Marketing & Business",
    "audio_systems": "Audio Systems",
    "transducers": "Audio Systems",
}
CATEGORY_PRIORITY: dict[str, int] = {
    cat_id: idx
    for idx, cat_id in enumerate(
        (
            "transducers",
            "audio_systems",
            "microphones_recording",
            "acoustics_consulting",
            "audio_dsp_embedded",
            "audio_ee",
            "audio_product_mechanical",
            "automotive_audio",
            "nvh",
            "psychoacoustics_perception",
            "live_sound_events",
            "av_systems_integration",
            "game_audio_interactive",
            "sound_design",
            "music_technology",
            "music_production_recording",
            "test_measurement_qa",
            "audio_research",
            "audio_software",
            "audio_aiml",
            "sales_marketing_cs",
            "business_operations",
        )
    )
}

EARLY_CAREER_COLOR = 0x2F6F4E
CATEGORY_COLOR = 0x3B5998

_CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "CAD": "CA$",
    "AUD": "A$",
}


def stale_after_failures() -> int:
    raw = os.environ.get("STALE_AFTER_FAILURES", "3")
    try:
        return int(raw)
    except ValueError:
        return 3


def site_url() -> str:
    raw = (os.environ.get("SITE_URL") or DEFAULT_SITE_URL).strip()
    return (raw or DEFAULT_SITE_URL).rstrip("/")


def load_category_names() -> dict[str, str]:
    settings = load_settings()
    path = settings.data_dir / "audio_job_categories.json"
    if not path.exists():
        path = REPO_ROOT / "data" / "audio_job_categories.json"
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError:
        return {}
    return {
        str(cat["id"]): str(cat["name"])
        for cat in data.get("job_categories", [])
        if isinstance(cat, dict) and cat.get("id") and cat.get("name")
    }


def listable_clause(threshold: Optional[int] = None):
    limit = stale_after_failures() if threshold is None else threshold
    return or_(
        Job.source == "community",
        Job.is_active_override.is_(True),
        Job.company_id.is_(None),
        Job.company.has(Company.consecutive_failures < limit),
    )


def query_recent_jobs(
    session: Session,
    hours: float = DEFAULT_HOURS,
    early_career_only: bool = False,
    now: Optional[datetime] = None,
) -> list[Job]:
    reference = now if now is not None else datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    cutoff_utc = reference.astimezone(timezone.utc) - timedelta(hours=hours)
    cutoff = cutoff_utc.replace(tzinfo=None)

    stmt = (
        select(Job)
        .where(
            Job.is_active.is_(True),
            Job.is_audio_related.is_(True),
            listable_clause(),
            Job.created_at >= cutoff,
        )
        .options(selectinload(Job.company))
        .order_by(Job.created_at.desc(), Job.id.desc())
    )
    if early_career_only:
        stmt = stmt.where(Job.seniority.in_(EARLY_CAREER_SENIORITIES))

    return list(session.execute(stmt).scalars().all())


def _is_internship(job: Job) -> bool:
    return (job.seniority or "").strip().lower() == "internship"


def _is_entry_level(job: Job) -> bool:
    return (job.seniority or "").strip().lower() == "entry"


def _is_excluded_category(job: Job) -> bool:
    cats = [c for c in (job.job_categories or []) if c]
    return bool(cats) and all(c in EXCLUDED_CATEGORIES for c in cats)


def _digest_category_label(job: Job, category_names: dict[str, str]) -> str:
    cats = [c for c in (job.job_categories or []) if c and c not in EXCLUDED_CATEGORIES]
    if not cats:
        return OTHER_CATEGORY_GROUP
    primary = min(cats, key=lambda c: (CATEGORY_PRIORITY.get(c, len(CATEGORY_PRIORITY)), c))
    if primary in MERGED_CATEGORIES:
        return MERGED_CATEGORIES[primary]
    return category_names.get(primary, OTHER_CATEGORY_GROUP)


def _select_round_robin(
    by_category: dict[str, list[Job]],
    ordered_labels: Sequence[str],
    limit: int,
) -> dict[str, list[Job]]:
    if limit <= 0 or not ordered_labels:
        return {}
    selected: dict[str, list[Job]] = defaultdict(list)
    cursors = {label: 0 for label in ordered_labels}
    picked = 0
    while picked < limit:
        progressed = False
        for label in ordered_labels:
            if picked >= limit:
                break
            idx = cursors[label]
            bucket = by_category[label]
            if idx < len(bucket):
                selected[label].append(bucket[idx])
                cursors[label] = idx + 1
                picked += 1
                progressed = True
        if not progressed:
            break
    return selected


def group_jobs(
    jobs: Sequence[Job],
    category_names: dict[str, str],
    max_jobs: int = DEFAULT_MAX_JOBS,
) -> tuple[list[tuple[str, list[Job]]], int]:
    eligible = [job for job in jobs if not _is_excluded_category(job)]
    total_available = len(eligible)
    intern_all = [job for job in eligible if _is_internship(job)]
    entry_all = [job for job in eligible if _is_entry_level(job)]
    other_all = [
        job for job in eligible if not _is_internship(job) and not _is_entry_level(job)
    ]

    cap = max(1, max_jobs)
    selected_intern = intern_all[:cap]
    remaining_after_intern = max(0, cap - len(selected_intern))
    selected_entry = entry_all[:remaining_after_intern]
    remaining_slots = max(0, remaining_after_intern - len(selected_entry))

    groups: list[tuple[str, list[Job]]] = []
    if selected_intern:
        groups.append((INTERNSHIP_GROUP, selected_intern))
    if selected_entry:
        groups.append((EARLY_CAREER_GROUP, selected_entry))

    all_by_category: dict[str, list[Job]] = defaultdict(list)
    for job in other_all:
        label = _digest_category_label(job, category_names)
        all_by_category[label].append(job)

    label_priority: dict[str, int] = {}
    for cat_id, rank in CATEGORY_PRIORITY.items():
        lbl = MERGED_CATEGORIES.get(cat_id) or category_names.get(cat_id)
        if lbl and lbl not in label_priority:
            label_priority[lbl] = rank

    def _bucket_sort_key(label: str) -> tuple[bool, int, int, str]:
        return (
            label == OTHER_CATEGORY_GROUP,
            -len(all_by_category[label]),
            label_priority.get(label, len(CATEGORY_PRIORITY)),
            label,
        )

    bucket_order = sorted(all_by_category.keys(), key=_bucket_sort_key)
    by_category = _select_round_robin(all_by_category, bucket_order, remaining_slots)

    ordered_labels = sorted(
        by_category.keys(),
        key=lambda label: (
            label == OTHER_CATEGORY_GROUP,
            -len(by_category[label]),
            label_priority.get(label, len(CATEGORY_PRIORITY)),
            label,
        ),
    )
    for label in ordered_labels:
        groups.append((label, by_category[label]))

    return groups, total_available


def _escape_link_label(text: str) -> str:
    return text.replace("[", "(").replace("]", ")")


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return f"{text[: limit - 1].rstrip()}…"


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
            return _truncate(loc, 80)
        return f"{_truncate(loc, 70)} (Remote)"
    if loc:
        return _truncate(loc, 80)
    if remote:
        return "Remote"
    return None


def _format_job_line(job: Job, base_url: str) -> str:
    title = _truncate(_escape_link_label(" ".join((job.title or "Untitled Role").split())), 110)
    url = f"{base_url}/jobs/{job.id}"
    company_name = job.company.name if job.company is not None else None
    prefix = f"• [{title}]({url})"
    if company_name:
        safe_company = _truncate(" ".join(company_name.split()), 60)
        prefix = f"{prefix} — **{safe_company}**"

    details: list[str] = []
    if (job.seniority or "").strip().lower() == "internship":
        details.append("Internship")
    loc = _format_location(job.location, bool(job.remote))
    if loc:
        details.append(loc)
    salary = _format_salary(job.salary_min, job.salary_max, job.salary_currency)
    if salary:
        details.append(salary)

    if details:
        return f"{prefix} · {' · '.join(details)}"
    return prefix


def embed_char_count(embed: dict[str, Any]) -> int:
    total = len(str(embed.get("title", "")))
    total += len(str(embed.get("description", "")))
    footer = embed.get("footer")
    if isinstance(footer, dict):
        total += len(str(footer.get("text", "")))
    author = embed.get("author")
    if isinstance(author, dict):
        total += len(str(author.get("name", "")))
    for field in embed.get("fields", []):
        if isinstance(field, dict):
            total += len(str(field.get("name", "")))
            total += len(str(field.get("value", "")))
    return total


def payload_embed_chars(embeds: Sequence[dict[str, Any]]) -> int:
    return sum(embed_char_count(embed) for embed in embeds)


def _collapse_groups(
    groups: list[tuple[str, list[Job]]],
    max_embeds: int = MAX_DISCORD_EMBEDS,
) -> list[tuple[str, list[Job]]]:
    if len(groups) <= max_embeds:
        return groups
    kept = list(groups[: max_embeds - 1])
    overflow: list[Job] = []
    for _, group_items in groups[max_embeds - 1 :]:
        overflow.extend(group_items)
    kept.append((MORE_ROLES_GROUP, overflow))
    return kept


def build_discord_payload(
    jobs: Sequence[Job],
    category_names: dict[str, str],
    hours: float = DEFAULT_HOURS,
    max_jobs: int = DEFAULT_MAX_JOBS,
    base_url: Optional[str] = None,
) -> dict[str, Any]:
    resolved_base = (base_url or site_url()).rstrip("/")
    grouped, total_available = group_jobs(jobs, category_names, max_jobs=max_jobs)
    collapsed = _collapse_groups(grouped, max_embeds=MAX_DISCORD_EMBEDS)

    hours_label = f"{int(hours)}h" if float(hours).is_integer() else f"{hours:g}h"
    footer_template = (
        f"Showing {{shown}} of {total_available} new audio role(s) in the last {hours_label} "
        f"• Browse all at {resolved_base}/jobs"
    )
    reserved_footer_budget = min(MAX_FOOTER_TEXT, len(footer_template) + 16)

    embeds: list[dict[str, Any]] = []
    used_chars = 0
    shown_jobs = 0

    for label, group_items in collapsed:
        if len(embeds) >= MAX_DISCORD_EMBEDS:
            break
        title = _truncate(f"{label} ({len(group_items)})", MAX_EMBED_TITLE)
        remaining_total = MAX_TOTAL_EMBED_CHARS - reserved_footer_budget - used_chars - len(title)
        if remaining_total <= 0:
            break

        desc_limit = min(MAX_EMBED_DESCRIPTION, remaining_total)
        lines: list[str] = []
        desc_len = 0
        for job in group_items:
            line = _format_job_line(job, resolved_base)
            extra = len(line) + (1 if lines else 0)
            if desc_len + extra > desc_limit:
                if not lines:
                    clipped = _truncate(line, desc_limit)
                    if clipped:
                        lines.append(clipped)
                        desc_len = len(clipped)
                        shown_jobs += 1
                break
            lines.append(line)
            desc_len += extra
            shown_jobs += 1

        if not lines:
            continue

        description = "\n".join(lines)
        embed: dict[str, Any] = {
            "title": title,
            "description": description,
            "color": (
                EARLY_CAREER_COLOR
                if label in (INTERNSHIP_GROUP, EARLY_CAREER_GROUP)
                else CATEGORY_COLOR
            ),
        }
        embeds.append(embed)
        used_chars += len(title) + len(description)

    if embeds:
        if shown_jobs < total_available:
            footer_text = (
                f"Showing {shown_jobs} of {total_available} new audio roles in the last "
                f"{hours_label} • {resolved_base}/jobs"
            )
        else:
            noun = "role" if total_available == 1 else "roles"
            footer_text = (
                f"{total_available} new audio {noun} in the last {hours_label} • "
                f"{resolved_base}/jobs"
            )
        available_for_footer = MAX_TOTAL_EMBED_CHARS - payload_embed_chars(embeds)
        if available_for_footer > 0:
            embeds[-1]["footer"] = {
                "text": _truncate(footer_text, min(MAX_FOOTER_TEXT, available_for_footer))
            }

    return {
        "username": DISCORD_USERNAME,
        "embeds": embeds,
    }


def post_webhook(webhook_url: str, payload: dict[str, Any]) -> requests.Response:
    response = requests.post(webhook_url, json=payload, timeout=HTTP_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response


def run_digest(
    session: Session,
    hours: float = DEFAULT_HOURS,
    dry_run: bool = False,
    early_career_only: bool = False,
    max_jobs: int = DEFAULT_MAX_JOBS,
    webhook_url: Optional[str] = None,
    now: Optional[datetime] = None,
    base_url: Optional[str] = None,
) -> int:
    jobs = query_recent_jobs(
        session,
        hours=hours,
        early_career_only=early_career_only,
        now=now,
    )
    if not jobs:
        logger.info("No new audio jobs in the last %gh; skipping Discord digest.", hours)
        return 0

    category_names = load_category_names()
    payload = build_discord_payload(
        jobs,
        category_names=category_names,
        hours=hours,
        max_jobs=max_jobs,
        base_url=base_url,
    )

    if dry_run:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    resolved_webhook = (
        webhook_url if webhook_url is not None else os.environ.get("DISCORD_WEBHOOK_URL", "")
    ).strip()
    if not resolved_webhook:
        logger.info("DISCORD_WEBHOOK_URL is unset or empty; skipping Discord digest.")
        return 0

    post_webhook(resolved_webhook, payload)
    logger.info(
        "Posted Discord digest with %d embed(s) covering %d new audio job(s).",
        len(payload["embeds"]),
        len(jobs),
    )
    return 0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Post a digest of newly scraped audio jobs to a Discord webhook"
    )
    parser.add_argument(
        "--hours",
        type=float,
        default=DEFAULT_HOURS,
        help="Lookback window in hours (default: 24)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the Discord webhook JSON payload to stdout without sending HTTP",
    )
    parser.add_argument(
        "--early-career-only",
        action="store_true",
        help="Only include internships and entry-level roles",
    )
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=DEFAULT_MAX_JOBS,
        help="Maximum number of jobs to include in the digest (default: 20)",
    )
    args = parser.parse_args(argv)
    if args.hours <= 0:
        parser.error("--hours must be greater than 0")
    if args.max_jobs < 1:
        parser.error("--max-jobs must be at least 1")
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args(argv)
    init_db()
    try:
        with session_scope() as session:
            return run_digest(
                session=session,
                hours=args.hours,
                dry_run=args.dry_run,
                early_career_only=args.early_career_only,
                max_jobs=args.max_jobs,
            )
    finally:
        dispose_engine()


if __name__ == "__main__":
    sys.exit(main())
