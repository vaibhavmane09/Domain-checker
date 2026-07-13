# NameForge — local web app

A working local web app: enter root words in the browser, the backend generates
candidate names, checks **`.com` and `.in` availability**, discards and
generates the next candidate if either is taken, and — for the ones that
survive — checks **GitHub**, **LinkedIn**, and **X** handle availability.

```
Frontend (static HTML + Tailwind, no build step)
        │  fetch POST /api/generate
        ▼
FastAPI backend (Python)
        │
        ├─ engine.py    → generates & scores candidate names (offline, instant)
        └─ checkers.py  → checks .com/.in (RDAP), GitHub, LinkedIn, X (network)
```

I used a plain static HTML/JS frontend instead of scaffolding full
Next.js + shadcn, so you can run the whole thing with one command and no
`npm install`. It's a drop-in placeholder — swap it for the Next.js frontend
later and it'll call the exact same `/api/generate` endpoint; nothing on the
backend needs to change.

## Run it

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload
```

Open **http://127.0.0.1:8000** — enter keywords, click Generate.

### Try it with no internet at all first

```bash
MOCK_MODE=1 uvicorn main:app --reload
```

This skips all real network calls and returns deterministic fake
available/taken statuses, so you can confirm the UI and the
generate → check → regenerate loop work before pointing it at the real
internet. I verified this exact flow offline while building it: 80
candidates checked to find 10 with both `.com` and `.in` free.

## How the "regenerate if taken" loop works

`main.py`'s `/api/generate` endpoint:

1. Pulls a batch of the highest-scoring candidates from `CandidatePool`
   (`engine.py`).
2. Checks `.com` and `.in` for the whole batch **concurrently** via RDAP
   (`checkers.py`) — RDAP is the correct, key-free way to check domain
   registration (not scraping a registrar's site).
3. Any candidate where either TLD is taken is simply **not added** to the
   accepted list — the `while` loop then pulls the next batch from the pool,
   which is what "regenerate on rejection" means here in practice (it's not
   generating one at a time; it generates ahead and streams through the
   scored pool). If the pool runs low, `CandidatePool` transparently
   generates more candidates.
4. Once `top_n` candidates have both domains available (or a safety cap
   `MAX_CHECKED`, default 400 lookups, is hit), it checks GitHub / LinkedIn
   / X for just that shortlist.
5. Returns everything to the frontend, which renders a table with
   green/red/gray status badges and CSV/JSON export buttons.

## Honesty about the social checks

- **`.com` / `.in`**: real, reliable — RDAP lookups, no API key required.
- **GitHub**: real, reliable — public REST API. Unauthenticated limit is
  60 requests/hour per IP; set `GITHUB_TOKEN` in your environment to raise
  that to 5000/hour.
- **LinkedIn / X**: there is **no public "is this handle free" API** for
  either platform. Both block unauthenticated scraping hard (login walls,
  JS challenges). The checkers make a best-effort HTTP request and will
  often legitimately return `"unknown"` — that's the honest answer, not a
  bug. Treat these two as a hint, verify manually before you commit to a
  name. If you have paid access to a service that does this properly
  (e.g. an official partner API), swap the implementation in
  `checkers.py` — the interface (`check_linkedin`, `check_x`) stays the same.

## Tuning

- `engine.py` — `BASE_ROOTS`, `COMMON_DICT_WORDS`, `BIG_BRANDS`, the scoring
  weights in `brand_score()`.
- `main.py` — `BATCH_SIZE` (how many domains to check concurrently per
  round) and `MAX_CHECKED` (safety cap on total lookups per request) are
  env-configurable.
- `checkers.py` — swap in real registrar/social APIs as you get access to
  them; every function has the same `(client, name) -> status string`
  shape so nothing else needs to change.

## Deploying it

**Netlify alone can't run this** — it hosts static sites and short-lived
serverless functions, but this app needs a persistent Python process that
makes several sequential network calls (domain/GitHub/LinkedIn/X checks) per
request. FastAPI already serves the frontend itself, so the simplest deploy
is: **one backend host, no Netlify needed.**

### Option A — Render (recommended, easiest)

1. Push this whole `nameforge-webapp/` folder to a GitHub repo.
2. On [render.com](https://render.com): New → Web Service → connect the repo.
3. Set **Root Directory** to `backend`.
4. Build command: `pip install -r requirements.txt`
5. Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
6. Deploy. Render gives you a URL like `https://nameforge-backend.onrender.com`
   — open it directly, the frontend is served from `/`.

A `render.yaml` is included in the repo root if you want Render to pick up
this config automatically ("Blueprint" deploy) instead of setting it by hand.

Free tier note: the service spins down after inactivity and takes ~30s to
wake back up on the next request — fine for testing, upgrade to a paid
instance if you want it always warm.

### Option B — Railway

1. Push to GitHub, then on [railway.app](https://railway.app): New Project →
   Deploy from GitHub repo.
2. Set the service's root/working directory to `backend`.
3. Railway auto-detects the `Procfile` (`web: uvicorn main:app --host 0.0.0.0
   --port $PORT`) — no extra config needed.
4. Deploy, open the generated URL.

### Option C — Fly.io

Fly needs a `Dockerfile` rather than a Procfile. From `backend/`:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY ../frontend /app/../frontend
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
```

Then `fly launch` from the `nameforge-webapp/` root and follow the prompts.

### If you *do* want Netlify (frontend on a CDN, backend elsewhere)

1. Deploy the backend on Render/Railway/Fly as above — copy its URL.
2. In `frontend/index.html`, set `const API_BASE = "https://your-backend-url";`
3. On Netlify: New site → deploy manually or from Git, set **Publish
   directory** to `frontend`.
4. CORS is already wide open (`allow_origins=["*"]`) in `main.py`, so this
   works without extra backend changes. Tighten that to your actual Netlify
   domain once it's live, for safety.

### Environment variables (any host)

| Variable | Purpose | Default |
|---|---|---|
| `MOCK_MODE` | `1` = skip real network calls, return fake statuses | `0` |
| `GITHUB_TOKEN` | raises GitHub API rate limit from 60/hr to 5000/hr | unset |
| `MAX_CHECKED` | safety cap on domain lookups per request | `400` |
| `BATCH_SIZE` | how many candidates to check concurrently per round | `20` |

## Known limits to plan around

- No database yet — results aren't persisted between requests. Add
  Postgres + a `POST /api/save` once you're happy with the shape of things;
  I kept the response schema (`ResultItem` in `main.py`) stable on purpose
  so that's a small addition.
- No Celery/Redis yet — for `top_n` around 20–30 this endpoint finishes in a
  few seconds to ~a minute depending on how many candidates get rejected and
  network latency. If you push `top_n` much higher or add more TLDs, move
  the checking loop into a background task (Celery/Dramatiq) and poll for
  results instead of blocking the HTTP request — the loop logic in
  `main.py` moves over almost unchanged.
- Domain check is availability-only (RDAP), not a purchase/registration
  flow — hook up a registrar API (e.g. Namecheap, GoDaddy, Cloudflare) if
  you want one-click registration later.
