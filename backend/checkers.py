"""
checkers.py — availability checks for domains and social handles.

All checks are async (httpx.AsyncClient) so a batch of candidates can be
checked concurrently instead of one-by-one.

Reliability, honestly:
- .com / .in via RDAP: reliable, no API key needed, this is the correct way
  to check domain registration (not scraping a registrar's website).
- GitHub: reliable, uses the public GitHub REST API (unauthenticated rate
  limit is 60 req/hour per IP — pass a token via GITHUB_TOKEN env var to
  raise that to 5000/hour).
- LinkedIn / X (Twitter): there is no public "is this handle free" API for
  either platform. Both aggressively block unauthenticated scraping (login
  walls, JS challenges, rate limiting). The functions below make a
  best-effort HTTP check and will very often return "unknown" — that's
  expected, not a bug. Treat these two as directional hints, not ground
  truth; verify manually before you commit to a name.

Set MOCK_MODE=1 in the environment to skip all real network calls and get
deterministic pseudo-random results instead — useful for testing the rest
of the app (UI, regeneration loop, etc.) without hitting rate limits or
requiring internet at all.
"""

from __future__ import annotations

import asyncio
import hashlib
import os

import httpx

MOCK_MODE = os.environ.get("MOCK_MODE", "0") == "1"
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")

RDAP_BASE = "https://rdap.org/domain/"


def _mock_status(seed_str: str, available_ratio: float = 0.5) -> str:
    """Deterministic pseudo-random status for a given string, for MOCK_MODE."""
    h = int(hashlib.sha256(seed_str.encode()).hexdigest(), 16)
    return "available" if (h % 100) / 100 < available_ratio else "taken"


async def check_domain(client: httpx.AsyncClient, name: str, tld: str) -> str:
    domain = f"{name}.{tld}"
    if MOCK_MODE:
        return _mock_status(f"domain:{domain}", available_ratio=0.35)
    try:
        r = await client.get(RDAP_BASE + domain, timeout=6.0, follow_redirects=True)
        if r.status_code == 404:
            return "available"
        if r.status_code == 200:
            return "taken"
        return "unknown"
    except Exception:
        return "unknown"


async def check_github(client: httpx.AsyncClient, username: str) -> str:
    if MOCK_MODE:
        return _mock_status(f"github:{username}", available_ratio=0.6)
    headers = {"Authorization": f"token {GITHUB_TOKEN}"} if GITHUB_TOKEN else {}
    try:
        r = await client.get(
            f"https://api.github.com/users/{username}", headers=headers, timeout=6.0
        )
        if r.status_code == 404:
            return "available"
        if r.status_code == 200:
            return "taken"
        if r.status_code == 403:
            return "rate_limited"
        return "unknown"
    except Exception:
        return "unknown"


async def _best_effort_profile_check(
    client: httpx.AsyncClient, url: str, not_found_markers: list[str]
) -> str:
    try:
        r = await client.get(url, timeout=6.0, follow_redirects=True)
        if r.status_code == 404:
            return "available"
        if r.status_code == 200:
            text = r.text.lower()
            if any(m in text for m in not_found_markers):
                return "available"
            return "taken"
        return "unknown"
    except Exception:
        return "unknown"


async def check_linkedin(client: httpx.AsyncClient, username: str) -> str:
    if MOCK_MODE:
        return _mock_status(f"linkedin:{username}", available_ratio=0.5)
    return await _best_effort_profile_check(
        client,
        f"https://www.linkedin.com/in/{username}",
        ["page not found", "this page doesn't exist", "profile not found"],
    )


async def check_x(client: httpx.AsyncClient, username: str) -> str:
    if MOCK_MODE:
        return _mock_status(f"x:{username}", available_ratio=0.5)
    return await _best_effort_profile_check(
        client,
        f"https://x.com/{username}",
        ["this account doesn\u2019t exist", "page doesn't exist", "account suspended"],
    )


async def check_domains_for_candidate(
    client: httpx.AsyncClient, name: str, tlds: list[str]
) -> dict[str, str]:
    results = await asyncio.gather(*[check_domain(client, name, tld) for tld in tlds])
    return dict(zip(tlds, results))


async def check_socials_for_candidate(client: httpx.AsyncClient, name: str) -> dict[str, str]:
    github, linkedin, x = await asyncio.gather(
        check_github(client, name),
        check_linkedin(client, name),
        check_x(client, name),
    )
    return {"github": github, "linkedin": linkedin, "x_handle": x}
