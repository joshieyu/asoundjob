from __future__ import annotations

import re
from typing import Awaitable, Callable, List, Optional, Set, Tuple, Union
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

from scraper.scrapers.base import RawJob, listing, mark_partial
from scraper.scrapers.link_extraction import (
    extract_accordion_jobs,
    extract_jobs,
    resolve_document_base,
)

MAX_PAGES = 10

PAGE_PARAM_HOSTS = frozenset({"metacareers.com"})
PAGE_PARAM = "page"

ARIA_NEXT_RE = re.compile(
    r"\bnext\s+page\b|\bgo\s+to\s+next\b|^next$",
    re.IGNORECASE,
)

CHEVRON_RE = r"(?:«|‹|»|›|<<|>>|<|>)"

TEXT_NEXT_RE = re.compile(
    rf"^(?:{CHEVRON_RE}\s+)?next(?:\s+(?:results\s+)?page)?(?:\s+{CHEVRON_RE})?$"
    rf"|^{CHEVRON_RE}$",
    re.IGNORECASE,
)

CLASS_NEXT_RE = re.compile(
    r"pagination[\w-]{0,20}next|next[\w-]{0,10}(?:page|link)",
    re.IGNORECASE,
)

PATH_PAGE_RE = re.compile(r"/(?:page/)?\d{1,4}/?$", re.IGNORECASE)

SHOW_MORE_RE = re.compile(
    r"^(?:(?:show|load|see|view)\s{1,3}(?:\d{1,4}\s{1,3})?|\d{1,4}\s{1,3})more"
    r"(?:\s{1,3}(?:jobs|results|positions|vacancies|openings|roles))?$",
    re.IGNORECASE,
)

CURREN_ENTITY_RE = re.compile(r"\u00a4([A-Za-z])")


def _rel_has_next(anchor: Tag) -> bool:
    rel = anchor.get("rel")
    if rel is None:
        return False
    if isinstance(rel, str):
        values = rel.split()
    else:
        values = list(rel)
    return any(value.lower() == "next" for value in values)


def _aria_label_matches(anchor: Tag) -> bool:
    label = anchor.get("aria-label")
    if not label:
        return False
    return bool(ARIA_NEXT_RE.search(str(label)))


def _text_matches(anchor: Tag) -> bool:
    text = anchor.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return False
    return bool(TEXT_NEXT_RE.match(text))


def _show_more_matches(anchor: Tag) -> bool:
    text = anchor.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return False
    return bool(SHOW_MORE_RE.match(text))


def _class_matches(anchor: Tag) -> bool:
    classes = anchor.get("class")
    if not classes:
        return False
    if isinstance(classes, str):
        class_str = classes
    else:
        class_str = " ".join(classes)
    return bool(CLASS_NEXT_RE.search(class_str))


def _is_candidate(anchor: Tag) -> bool:
    return (
        _rel_has_next(anchor)
        or _aria_label_matches(anchor)
        or _text_matches(anchor)
        or _class_matches(anchor)
        or _show_more_matches(anchor)
    )


def _page_key(url: str) -> Tuple[str, str, str]:
    parsed = urlparse(url)
    return (parsed.netloc.lower(), parsed.path.rstrip("/").lower(), parsed.query)


def _same_or_descendant_path(path: str, base_path: str) -> bool:
    candidate = path.rstrip("/").lower()
    if candidate == base_path:
        return True
    if not base_path:
        return False
    return candidate.startswith(base_path + "/")


def _sibling_page_path(path: str, base_path: str) -> bool:
    if not PATH_PAGE_RE.search(path) or not PATH_PAGE_RE.search(base_path):
        return False
    parent = PATH_PAGE_RE.sub("", path.rstrip("/").lower())
    return bool(parent) and parent == PATH_PAGE_RE.sub("", base_path)


def find_next_page(html: str, base_url: str) -> Optional[str]:
    soup = BeautifulSoup(html, "html.parser")
    link_base = resolve_document_base(soup, base_url)
    base_key = _page_key(base_url)

    for anchor in soup.find_all("a", href=True):
        if not _is_candidate(anchor):
            continue
        href = anchor.get("href")
        if not href or not isinstance(href, str):
            continue
        if "\u00a4" in href:
            href = CURREN_ENTITY_RE.sub(r"&curren\1", href)
        resolved = urljoin(link_base, href)
        parsed = urlparse(resolved)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.netloc.lower() != base_key[0]:
            continue
        if not _same_or_descendant_path(
            parsed.path, base_key[1]
        ) and not _sibling_page_path(parsed.path, base_key[1]):
            continue
        if not parsed.query and not PATH_PAGE_RE.search(parsed.path):
            continue
        candidate_key = _page_key(resolved)
        if candidate_key == base_key:
            continue
        return resolved
    return None


def page_param_next(url: str) -> Optional[str]:
    parsed = urlparse(url)
    host = parsed.netloc.strip().lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in PAGE_PARAM_HOSTS:
        return None
    params = parse_qsl(parsed.query, keep_blank_values=True)
    current = 1
    for key, value in params:
        if key == PAGE_PARAM:
            if not value.isdigit():
                return None
            current = int(value)
    kept = [(key, value) for key, value in params if key != PAGE_PARAM]
    kept.append((PAGE_PARAM, str(current + 1)))
    return urlunparse(parsed._replace(query=urlencode(kept)))


FetchFn = Callable[[str], Awaitable[Union[str, Tuple[str, str]]]]


async def collect_paginated(
    fetch: FetchFn,
    start_url: str,
    max_pages: Optional[int] = None,
) -> Tuple[List[RawJob], Optional[str]]:
    limit = MAX_PAGES if max_pages is None else max_pages
    jobs: List[RawJob] = listing()
    seen_job_urls: Set[str] = set()
    visited_pages: Set[Tuple[str, str, str]] = {_page_key(start_url)}
    first_page_html: Optional[str] = None
    first_page_url = start_url

    url = start_url
    for _ in range(limit):
        fetched = await fetch(url)
        html, page_url = fetched if isinstance(fetched, tuple) else (fetched, url)
        if first_page_html is None:
            first_page_html = html
            first_page_url = page_url
        page_jobs = extract_jobs(html, page_url)
        new_jobs = [job for job in page_jobs if job.url not in seen_job_urls]
        if not new_jobs:
            break
        for job in new_jobs:
            seen_job_urls.add(job.url)
            jobs.append(job)

        next_url = find_next_page(html, page_url) or page_param_next(page_url)
        if not next_url:
            break
        next_key = _page_key(next_url)
        if next_key in visited_pages:
            break
        visited_pages.add(next_key)
        url = next_url
    else:
        mark_partial(f"hit max_pages={limit} cap")

    if not jobs and first_page_html is not None:
        jobs.extend(extract_accordion_jobs(first_page_html, first_page_url))

    return jobs, first_page_html
