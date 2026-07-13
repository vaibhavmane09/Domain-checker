"""
main.py — FastAPI app.

Flow per request:
  1. Build a scored candidate pool from the user's root keywords (engine.py).
  2. Pull candidates in score order, check .com AND .in (RDAP, real check).
  3. Any candidate where either TLD is taken is DISCARDED and the next
     candidate is pulled — i.e. it "regenerates" until it has `top_n`
     candidates with both domains available (or hits a safety cap).
  4. For the surviving candidates, check GitHub / LinkedIn / X.
  5. Return the scored, checked shortlist.

Run:
    cd backend
    pip install -r requirements.txt
    uvicorn main:app --reload
    # open http://127.0.0.1:8000

Test without hitting the internet at all:
    MOCK_MODE=1 uvicorn main:app --reload
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from engine import CandidatePool, Candidate
import checkers

app = FastAPI(title="NameForge API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "20"))
MAX_CHECKED = int(os.environ.get("MAX_CHECKED", "400"))  # safety cap on domain lookups/request


class GenerateRequest(BaseModel):
    keywords: list[str] = Field(..., min_length=1, description="Root words / keywords")
    top_n: int = Field(20, ge=1, le=100)
    tlds: list[str] = Field(default=["com", "in"])
    check_socials: bool = True
    seed: int | None = None
    max_checked: int | None = Field(None, description="Override safety cap on domain checks")


class ResultItem(BaseModel):
    name: str
    rule: str
    pronounce_score: float
    brand_score: float
    stars: str
    domain_com: str | None = None
    domain_in: str | None = None
    github: str | None = None
    linkedin: str | None = None
    x_handle: str | None = None


class GenerateResponse(BaseModel):
    results: list[ResultItem]
    checked_count: int
    pool_exhausted: bool
    mock_mode: bool


@app.get("/api/health")
def health():
    return {"status": "ok", "mock_mode": checkers.MOCK_MODE}


@app.post("/api/generate", response_model=GenerateResponse)
async def generate(req: GenerateRequest):
    pool = CandidatePool(req.keywords, seed=req.seed)
    tlds = req.tlds or ["com", "in"]
    max_checked = req.max_checked or MAX_CHECKED

    accepted: list[Candidate] = []
    checked_count = 0

    async with httpx.AsyncClient(headers={"User-Agent": "NameForge/1.0"}) as client:
        while len(accepted) < req.top_n and checked_count < max_checked:
            batch = pool.next_batch(BATCH_SIZE)
            if not batch:
                break

            domain_results = await asyncio.gather(
                *[checkers.check_domains_for_candidate(client, c.name, tlds) for c in batch]
            )

            for cand, dres in zip(batch, domain_results):
                checked_count += 1
                cand.domain_com = dres.get("com")
                cand.domain_in = dres.get("in")

                all_available = all(
                    dres.get(tld) == "available" for tld in tlds
                )
                if all_available:
                    accepted.append(cand)
                # else: discarded — the loop naturally pulls the next
                # candidate from the pool on its next iteration, which is
                # the "regenerate if domain isn't available" behavior.

                if len(accepted) >= req.top_n or checked_count >= max_checked:
                    break

        if req.check_socials and accepted:
            social_results = await asyncio.gather(
                *[checkers.check_socials_for_candidate(client, c.name) for c in accepted]
            )
            for cand, sres in zip(accepted, social_results):
                cand.github = sres["github"]
                cand.linkedin = sres["linkedin"]
                cand.x_handle = sres["x_handle"]

    accepted.sort(key=lambda c: c.brand_score, reverse=True)

    return GenerateResponse(
        results=[ResultItem(**c.to_dict()) for c in accepted],
        checked_count=checked_count,
        pool_exhausted=pool.exhausted(),
        mock_mode=checkers.MOCK_MODE,
    )


# --- serve the frontend (plain HTML/JS, no build step needed) -------------

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
