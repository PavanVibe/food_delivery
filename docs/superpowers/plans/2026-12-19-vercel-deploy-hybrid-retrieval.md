# Vercel Deploy + Hybrid Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deploy FoodHub (web, API, AI) on Vercel + Neon for free, with hybrid BM25+FAISS retrieval, measured sub-100 ms latency on 50K+ orders, and no unauthenticated access to data or paid quota.

**Architecture:** Three Vercel projects from one repo (`frontend/`, `backend/`, `ai-services/`). The frontend rewrites `/api/*` to the backend. The AI service swaps local embeddings for Gemini embeddings in production, keeps its FAISS index in `/tmp`, and fuses BM25 and dense rankings with RRF inside `MenuIndex`.

**Tech Stack:** React/Vite, Express 5 + pg, FastAPI + LangChain + FAISS + rank_bm25, Gemini (`gemini-embedding-2`, 768 dims), Neon Postgres, Vercel.

**Spec:** `docs/superpowers/specs/2026-12-19-vercel-deploy-hybrid-retrieval-design.md`

## Global Constraints

- Nothing is committed or pushed until the user says so. "Checkpoint" steps mean the task's tests pass; there are no commits.
- Local and Docker keep working with `EMBEDDING_PROVIDER=huggingface` (all-MiniLM-L6-v2) and no Gemini key.
- Deployed AI `requirements.txt` contains no torch, `sentence-transformers` or `langchain-huggingface`.
- RRF: `k_rrf = 60`, equal weights, both settings configurable.
- Staleness re-check at most every 60 s per instance (`INDEX_CHECK_SECONDS`, default 60).
- Every AI endpoint except `/health` requires `X-Internal-Key`, compared with `secrets.compare_digest`.
- Production (`NODE_ENV=production` / `APP_ENV=production`) refuses to start with default `JWT_SECRET` or `INTERNAL_API_KEY`.
- Latency target: hot DB queries p95 < 100 ms on Neon; warm API p95 < 100 ms (AI recommend reported separately).
- Minimal code comments (user preference): short one-line comments only where needed.

## Review Focus

1. A query with no keyword overlap (typo, synonym): BM25 gives every document a score of 0. Zero-score BM25 hits must be left out of fusion so they don't add arbitrary rank noise. (Task 2 test `test_zero_score_bm25_hits_are_ignored`.)
2. A query that tokenises to nothing (for example `"!!"`): retrieval must not crash, and falls back to dense-only. (Task 2 test `test_punctuation_only_query`.)
3. Filters that exclude everything (`veg_only` plus `max_price=50`): the existing "couldn't find anything" message, not an error. (Task 2 test `test_filters_excluding_everything`.)
4. A cold instance where the index build fails (Gemini or the DB is down): 503, and the next request retries the build instead of staying broken. (Task 3 test `test_failed_cold_build_retries_next_request`.)
5. A dish removed from the menu on another instance: dropped by the live re-read right away, and out of the index within `INDEX_CHECK_SECONDS`. (Task 3 test `test_stale_index_rebuilds_after_interval`.)

---

### Task 1: Gemini embedding provider and dependency split

**Files:**
- Modify: `ai-services/app/config.py`, `ai-services/app/rag/models.py`, `ai-services/app/rag/documents.py` (fingerprint), `ai-services/app/rag/recommender.py` (passes model id to fingerprint)
- Modify: `ai-services/requirements.txt`, `ai-services/requirements-dev.txt`, `ai-services/Dockerfile`
- Create: `ai-services/requirements-local.txt`, `ai-services/.python-version` (`3.12`)
- Test: `ai-services/tests/test_documents.py`, `ai-services/tests/test_models.py`

**Interfaces:**
- Produces: `Settings.embedding_provider: Literal["huggingface", "gemini", "fake"]`, `Settings.embedding_model` (default stays all-MiniLM), `Settings.embedding_dimensions: int = 768`, `Settings.app_env: Literal["development", "test", "production"] = "development"`, `Settings.embedding_id -> str` (`f"{provider}:{model}"`).
- Produces: `fingerprint(foods: list[dict], embedding_id: str = "") -> str`.

- [ ] **Step 1: Write failing tests.** `test_fingerprint_changes_with_embedding_id`: same foods, `"gemini:gemini-embedding-2"` versus `"huggingface:all-MiniLM"` give different hashes. `test_gemini_provider_builds_normalised_embeddings`: with `embedding_provider="gemini"`, a fake key and `GoogleGenerativeAIEmbeddings` monkeypatched to return `[[3.0, 4.0]]`, `build_embeddings(settings).embed_documents(["x"]) == [[0.6, 0.8]]`.
- [ ] **Step 2: Run** `cd ai-services && pytest tests/test_documents.py tests/test_models.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** In `models.py`, the `gemini` branch wraps `GoogleGenerativeAIEmbeddings(model=settings.embedding_model, google_api_key=..., output_dimensionality=settings.embedding_dimensions)` in a small `NormalisedEmbeddings(Embeddings)` that L2-normalises outputs. Raise `ValueError` if no key. Add `embedding_id` to the fingerprint payload, and have `Recommender` pass it.
- [ ] **Step 4: Split requirements.** `requirements.txt`: fastapi, uvicorn[standard], pydantic, pydantic-settings, psycopg[binary,pool], numpy, faiss-cpu, langchain-core, langchain-community, langchain-google-genai, `rank_bm25==0.2.2`. `requirements-local.txt`: `-r requirements.txt` plus sentence-transformers and langchain-huggingface. The Dockerfile installs `requirements-local.txt`. Add `rank_bm25==0.2.2` to `requirements-dev.txt`.
- [ ] **Step 5: Run** `pytest` (whole suite). Expected: all pass.
- [ ] **Step 6: Checkpoint.**

### Task 2: Hybrid retrieval (BM25 + FAISS + RRF)

**Files:**
- Modify: `ai-services/app/rag/vector_store.py`, `ai-services/app/rag/recommender.py`, `ai-services/app/schemas.py`, `ai-services/app/main.py` (health), `ai-services/app/config.py`
- Create: `ai-services/app/rag/hybrid.py`
- Test: `ai-services/tests/test_hybrid.py`, update `ai-services/tests/test_api.py` (health body)

**Interfaces:**
- Consumes: `to_document`.
- Produces: `hybrid.tokenize(text: str) -> list[str]`, `hybrid.rrf(rankings: list[list[int]], k_rrf: int = 60, weights: list[float] | None = None) -> list[tuple[int, float]]` (ids sorted by fused score, scores normalised to 0..1 by `sum(weights) / (k_rrf + 1)`).
- Produces: `MenuIndex(embeddings, index_dir, k_rrf=60, weights=(1.0, 1.0))`. `MenuIndex.search(query, k, allowed) -> SearchResult`, where `SearchResult = NamedTuple(hits: list[tuple[int, float]], mode: Literal["hybrid", "bm25-only", "dense-only"])`.
- Produces: the response `engine` is unchanged (`rag-llm` / `retrieval-only` / `popular`), plus a new response field `retrieval: str` (the mode). `/health` gains `"retrieval": "hybrid"`.

- [ ] **Step 1: Write failing tests** in `test_hybrid.py`, using `KeywordEmbeddings` and `MENU` from conftest:
  - `test_rrf_fuses_and_normalises`: `rrf([[1, 2, 3], [3, 1]])` gives ids in order `[1, 3, 2]`, and id 1 scores between 0 and 1 with `max == 1.0` only when it is first in both lists.
  - `test_keyword_only_dish_is_retrieved`: add `food(8, "Penne Arrabbiata", veg=True, spice=2, price=259, description="Tomato chilli pasta")` (no VOCAB terms). `recommend("arrabbiata")` includes id 8.
  - `test_filters_apply_to_bm25_side`: `retrieve("chicken", veg_only=True)` has no non-veg ids, even though BM25 ranks chicken dishes highest.
  - `test_embedding_failure_falls_back_to_bm25`: `embed_query` monkeypatched to raise an error. `recommend("biryani")` returns id 3, with `retrieval == "bm25-only"`.
  - `test_zero_score_bm25_hits_are_ignored`, `test_punctuation_only_query` (`retrieval == "dense-only"`, no exception), `test_filters_excluding_everything` (`matched_foods == []`, message contains "couldn't find").
- [ ] **Step 2: Run** `pytest tests/test_hybrid.py -v`. Expected: FAIL (no module `app.rag.hybrid`).
- [ ] **Step 3: Implement `hybrid.py`.** `tokenize`: lowercase, `re.findall(r"[a-z0-9]+")`. `rrf`: `score[id] += w / (k_rrf + rank)`, 1-based rank.
- [ ] **Step 4: Implement in `MenuIndex`.** Keep `self._docs` and `self._bm25 = BM25Okapi([tokenize(d.page_content) ...])`, rebuilt in both `build()` and `load()` (on load, take the docs from `store.docstore`). `search`:
  - BM25: score all docs, keep those with score > 0 that pass `allowed(meta)`, and take the top `fetch_k`.
  - Dense: the existing call inside `try`. On an exception, log and use mode `bm25-only`.
  - Empty tokens give mode `dense-only`.
  - Fuse with `rrf` and return the top `k`.
- [ ] **Step 5: Update `Recommender`** to read `SearchResult` and add `retrieval` to every response dict. Add `retrieval: str = "hybrid"` to the response schema and to the `/health` model.
- [ ] **Step 6: Run** `pytest`. Expected: all pass, including the updated health assertion `{..., "retrieval": "hybrid"}`.
- [ ] **Step 7: Checkpoint.**

### Task 3: Serverless index lifecycle

**Files:**
- Modify: `ai-services/app/rag/recommender.py`, `ai-services/app/main.py`, `ai-services/app/config.py`
- Test: `ai-services/tests/test_lifecycle.py`

**Interfaces:**
- Produces: `Recommender(..., check_seconds: float = 60, clock: Callable[[], float] = time.monotonic)`. `Recommender.ensure_fresh() -> None`: builds if not ready; otherwise, if `check_seconds` have passed since the last check, recomputes the fingerprint and rebuilds when it changed. It raises `IndexNotReady` if the build fails. Thread-safe with a lock.
- Settings: `index_check_seconds: float = 60`.

- [ ] **Step 1: Write failing tests:**
  - `test_failed_cold_build_retries_next_request`: the menu's `all_foods` raises an error on the first call and works on the second. The first `/recommend` returns 503 and the second returns 200.
  - `test_stale_index_rebuilds_after_interval`: with a fake clock, remove dish 3 from `FakeMenu`. Before 60 s the index still has 7 documents; after advancing the clock by 61 s and calling `ensure_fresh()`, it has 6.
  - `test_no_db_query_within_interval`: `all_foods` is called once over 5 requests within 60 s.
- [ ] **Step 2: Run** `pytest tests/test_lifecycle.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** `recommend`, `for_you` and `/health` call `ensure_fresh()` first. The lifespan's startup build stays best-effort, as it is today.
- [ ] **Step 4: Run** `pytest`. Expected: all pass.
- [ ] **Step 5: Checkpoint.**

### Task 4: AI service security

**Files:**
- Modify: `ai-services/app/main.py`, `ai-services/app/config.py`
- Test: `ai-services/tests/test_security.py`, update `ai-services/tests/test_api.py` (its client sends the key)

**Interfaces:**
- Produces: the FastAPI dependency `require_internal_key(x_internal_key: str = Header(default=""))`, applied to `/recommend`, `/recommend/for-you/{user_id}` and `/index/rebuild`. Missing or wrong key gives 401 `{"detail": "Invalid internal key"}`.
- Produces: `create_app(build, settings: Settings | None = None)`. When `settings.app_env == "production"`: `docs_url=None, redoc_url=None, openapi_url=None`, and startup raises `RuntimeError` if `internal_api_key == "dev-internal-key"`.

- [ ] **Step 1: Write failing tests:** `test_recommend_requires_key` (no header gives 401; wrong key gives 401; right key gives 200), `test_for_you_requires_key`, `test_health_is_public`, `test_docs_disabled_in_production` (`/docs` and `/openapi.json` give 404), `test_production_refuses_default_key`.
- [ ] **Step 2: Run** `pytest tests/test_security.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**, then update the `client` fixture in `test_api.py` to send `X-Internal-Key: dev-internal-key`.
- [ ] **Step 4: Run** `pytest && ruff check .`. Expected: all pass, ruff clean.
- [ ] **Step 5: Checkpoint.**

### Task 5: Backend security and serverless fixes

**Files:**
- Modify: `backend/src/services/aiService.js`, `backend/src/services/foodService.js`, `backend/src/utils/jwt.js`, `backend/src/config/env.js`
- Test: `backend/tests/unit/ai.test.js`, `backend/tests/unit/auth.test.js`, `backend/tests/unit/env.test.js` (new)

**Interfaces:**
- Produces: the axios `client` sends `X-Internal-Key: env.INTERNAL_API_KEY` on every request (default header). `aiService.requestReindex(): Promise<void>` never rejects, gives up after 3000 ms, and is awaited by `foodService` writes.
- JWT: `sign` and `verify` with `algorithm(s): ["HS256"]`.
- Env: in production, exit if `INTERNAL_API_KEY === "dev-internal-key"` (same pattern as the JWT check).

- [ ] **Step 1: Write failing tests:**
  - `ai.test.js`: the outbound recommend and for-you requests carry the `x-internal-key` header (assert on the mocked axios or nock request headers, following the file's existing mocking style).
  - `auth.test.js`: `test rejects HS512-signed token` (a token signed with the same secret but `HS512` is rejected with 401 by `GET /auth/me`).
  - `env.test.js`: importing `env.js` with `NODE_ENV=production`, a valid JWT secret and the default `INTERNAL_API_KEY` calls `process.exit(1)` (spy on `process.exit`, reset modules between cases).
- [ ] **Step 2: Run** `cd backend && npx vitest run tests/unit`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test && npm run lint`. Expected: all pass.
- [ ] **Step 5: Checkpoint.**

### Task 6: Backend on Vercel, Neon seeding and the latency script

**Files:**
- Create: `backend/vercel.json` (`{"regions": [<region>]}`, filled in during Task 9), `backend/scripts/api-latency.js`
- Modify: `backend/scripts/db-setup.js` (admin database fallback), `backend/package.json` (`"latency": "node scripts/api-latency.js"`)

**Interfaces:**
- `api-latency.js`: `node scripts/api-latency.js <baseUrl> [--runs 30]`. It logs in as `demo@foodhub.dev` / `Demo@123` and `owner@foodhub.dev` / `Owner@123`. It runs 3 warm-up calls, then N timed calls for each of: `GET /api/foods`, `GET /api/foods/search?q=panner`, `GET /api/orders` (customer), `GET /api/analytics/summary` (owner), `POST /api/ai/recommend`. It prints a table of p50, p95 and max with a `< 100 ms` budget column (`info` for AI) and exits with code 1 if any budgeted p95 is ≥ 100 ms.
- `db-setup.js`: if connecting to the `postgres` admin database fails, skip the create step and connect straight to the target. On a non-superuser role (Neon), `05_vacuum.sql` failures are logged, not fatal.

- [ ] **Step 1: Confirm that `src/app.js` is the Vercel entry.** Vercel's detection order lists `app` before `server`. `server.js` stays for local use. Confirm `config/redis.js` creates no client when `REDIS_URL` is unset (no change needed if so).
- [ ] **Step 2: Implement `db-setup.js` changes.** Verify with `npm run db:setup` against local Postgres: "already initialised", exit 0.
- [ ] **Step 3: Implement `api-latency.js`.** Run it against the local stack (`node scripts/api-latency.js http://localhost:5173`). Expected: a table printed, exit 0.
- [ ] **Step 4: Checkpoint.**

### Task 7: Frontend Vercel config and security headers

**Files:**
- Create: `frontend/vercel.json`

**Interfaces:**
- `rewrites`: `{"source": "/api/:path*", "destination": "https://<foodhub-api>.vercel.app/api/:path*"}` (the placeholder is filled in during Task 9), then `{"source": "/(.*)", "destination": "/index.html"}`.
- `headers` for `/(.*)`:
  - `Content-Security-Policy`: `default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'`
  - `X-Content-Type-Options: nosniff`
  - `Referrer-Policy: strict-origin-when-cross-origin`
  - `Permissions-Policy: camera=(), microphone=(), geolocation=()`

- [ ] **Step 1: Check the CSP against the built app.** Run `npm run build && npx vite preview`, then open it with the CSP as a meta tag (temporary) or check that `dist/index.html` has no inline scripts and the images load. Expected: no CSP violations. Adjust `img-src` or `style-src` only if a violation appears.
- [ ] **Step 2: Run** `npm test && npm run lint`. Expected: pass.
- [ ] **Step 3: Checkpoint.**

### Task 8: Local end-to-end verification

- [ ] **Step 1:** Restart the AI service locally with `EMBEDDING_PROVIDER=gemini EMBEDDING_MODEL=gemini-embedding-2 INDEX_DIR=<scratchpad>/index`. `curl` `/health` shows `index_ready: true, retrieval: "hybrid"`. A `/recommend` without a key returns 401.
- [ ] **Step 2:** Through the frontend (`:5173`), "arrabbiata" returns Penne Arrabbiata first, "something light and healthy" returns light dishes, and "For You" works for the demo customer.
- [ ] **Step 3:** Run the full suites: `backend npm test`, `frontend npm test`, `ai-services pytest`. All pass.
- [ ] **Step 4:** `npx vercel build` in each project directory, using a hand-written `.vercel/project.json` (git-ignored) with no login. Expected: each build succeeds, and the AI function bundle contains no torch.
- [ ] **Step 5:** Run `npm run benchmark` and `npm run latency http://localhost:5173`. All budgets pass.

### Task 9: Deploy (user does the account steps, Claude gives exact values)

- [ ] **Step 1 (user):** Revoke the leaked GitHub token. Claude resets `origin` to `https://github.com/PavanVibe/food_delivery.git`.
- [ ] **Step 2 (user):** Create a Neon project in the region closest to the user. Copy the pooled connection string.
- [ ] **Step 3 (Claude):** Seed Neon: `DATABASE_URL=<neon> npm run db:setup`, then `npm run benchmark` against Neon. All hot queries p95 < 100 ms.
- [ ] **Step 4 (Claude):** Fill in the `regions` matching Neon in `backend/vercel.json` and `ai-services/vercel.json`. Generate fresh `JWT_SECRET` and `INTERNAL_API_KEY` values and give them to the user privately (never written to the repo).
- [ ] **Step 5 (user, after approving a commit and push):** Create the Vercel projects foodhub-ai, then foodhub-api, then foodhub-web from `PavanVibe/food_delivery`, with root dirs `ai-services`, `backend`, `frontend`, and paste the env vars Claude lists for each. Claude puts the foodhub-api URL into `frontend/vercel.json` (one more push).
- [ ] **Step 6 (Claude):** Post-deploy checks: health, three demo logins, both search styles, For You, dashboard charts, AI endpoint returns 401 without a key, `/docs` 404, security headers present (`curl -I`), and `npm run latency https://<foodhub-web>.vercel.app` passes.

### Task 10: README

**Files:** Modify `README.md`.

- [ ] **Step 1:** Add the live demo link, a "Deployment (Vercel + Neon)" section, the hybrid retrieval explanation (BM25 + FAISS, RRF, BM25-only fallback), the embeddings line (Gemini `gemini-embedding-2` in production, all-MiniLM locally), the latency claim as "p95 < 100 ms on 50K+ orders (warm)" with the measured numbers, and a security section listing what is enforced and what isn't (per-instance rate limits, token in localStorage).
- [ ] **Step 2:** Every claim in the README matches a verified result from Task 8 or Task 9.
