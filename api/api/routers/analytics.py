from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.auth import require_admin
from api.config import SECRET_KEY
from api.database import get_db
from api.rate_limit import client_ip
from api.schemas import (
    DailyTrafficPoint,
    PageViewRequest,
    TrafficCountRow,
    TrafficStatsResponse,
)
from scraper.models import PageView

router = APIRouter(tags=["analytics"])

BOT_UA_RE = re.compile(
    r"\b(?:bot|crawl|crawler|spider|slurp|headless|lighthouse|pingdom|uptime|"
    r"monitor|curl|wget|python-requests|httpx|facebookexternalhit|twitterbot|"
    r"discordbot|linkedinbot|whatsapp|telegrambot|applebot|bingbot|googlebot|"
    r"yandex|semrush|ahrefs|mj12bot|dotbot|bytespider|gptbot|claudebot|"
    r"anthropic-ai|petalbot|duckduckbot|baiduspider|sogou|exabot|ia_archiver)\b",
    re.IGNORECASE,
)

SELF_HOSTS = frozenset({"asoundjob.com", "www.asoundjob.com", "localhost", "127.0.0.1"})
IGNORED_PREFIXES = ("/admin", "/api", "/_app")


def is_bot_user_agent(user_agent: str) -> bool:
    cleaned = user_agent.strip()
    if not cleaned:
        return True
    return BOT_UA_RE.search(cleaned) is not None


def normalize_path(raw: str) -> Optional[str]:
    path = raw.split("?", 1)[0].split("#", 1)[0].strip()
    if not path or not path.startswith("/"):
        return None
    if len(path) > 1:
        path = path.rstrip("/")
    for prefix in IGNORED_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return None
    return path[:200]


def extract_referrer_host(raw: Optional[str]) -> Optional[str]:
    if not raw or not raw.strip():
        return None
    try:
        parsed = urlparse(raw.strip())
    except ValueError:
        return None
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return None
    if host.startswith("www."):
        host = host[4:]
    if not host or host in SELF_HOSTS or host.endswith(".asoundjob.com"):
        return None
    return host[:200]


def make_visitor_hash(day: date, ip: str, user_agent: str) -> str:
    raw = f"{SECRET_KEY}:{day.isoformat()}:{ip}:{user_agent}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@router.post("/api/analytics/pageview", status_code=204)
def record_pageview(
    payload: PageViewRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    user_agent = request.headers.get("user-agent", "")
    if is_bot_user_agent(user_agent):
        return Response(status_code=204)
    path = normalize_path(payload.path)
    if path is None:
        return Response(status_code=204)

    today = datetime.now(timezone.utc).date()
    ip = client_ip(request)
    visitor_hash = make_visitor_hash(today, ip, user_agent)
    referrer_host = extract_referrer_host(payload.referrer)

    db.add(
        PageView(
            day=today,
            path=path,
            referrer_host=referrer_host,
            visitor_hash=visitor_hash,
        )
    )
    db.commit()
    return Response(status_code=204)


@router.get("/api/admin/traffic", response_model=TrafficStatsResponse)
def admin_traffic(
    days: int = Query(30, ge=1, le=90),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
) -> TrafficStatsResponse:
    today = datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)

    daily_rows = db.execute(
        select(
            PageView.day,
            func.count(PageView.id),
            func.count(func.distinct(PageView.visitor_hash)),
        )
        .where(PageView.day >= start_day, PageView.day <= today)
        .group_by(PageView.day)
    ).all()
    by_day = {row[0]: (int(row[1]), int(row[2])) for row in daily_rows}

    daily: list[DailyTrafficPoint] = []
    for offset in range(days):
        day = start_day + timedelta(days=offset)
        views, visitors = by_day.get(day, (0, 0))
        daily.append(DailyTrafficPoint(day=day.isoformat(), views=views, visitors=visitors))

    today_views, today_visitors = by_day.get(today, (0, 0))

    period_row = db.execute(
        select(
            func.count(PageView.id),
            func.count(func.distinct(PageView.visitor_hash)),
        ).where(PageView.day >= start_day, PageView.day <= today)
    ).one()
    period_views = int(period_row[0] or 0)
    period_visitors = int(period_row[1] or 0)

    page_rows = db.execute(
        select(
            PageView.path,
            func.count(PageView.id).label("views"),
            func.count(func.distinct(PageView.visitor_hash)).label("visitors"),
        )
        .where(PageView.day >= start_day, PageView.day <= today)
        .group_by(PageView.path)
        .order_by(func.count(PageView.id).desc(), PageView.path.asc())
        .limit(15)
    ).all()
    top_pages = [
        TrafficCountRow(label=str(row[0]), views=int(row[1]), visitors=int(row[2]))
        for row in page_rows
    ]

    ref_label = func.coalesce(PageView.referrer_host, "Direct")
    ref_rows = db.execute(
        select(
            ref_label.label("ref"),
            func.count(PageView.id).label("views"),
            func.count(func.distinct(PageView.visitor_hash)).label("visitors"),
        )
        .where(PageView.day >= start_day, PageView.day <= today)
        .group_by(ref_label)
        .order_by(func.count(PageView.id).desc(), ref_label.asc())
        .limit(10)
    ).all()
    top_referrers = [
        TrafficCountRow(label=str(row[0]), views=int(row[1]), visitors=int(row[2]))
        for row in ref_rows
    ]

    return TrafficStatsResponse(
        days=days,
        today_views=today_views,
        today_visitors=today_visitors,
        period_views=period_views,
        period_visitors=period_visitors,
        daily=daily,
        top_pages=top_pages,
        top_referrers=top_referrers,
    )
