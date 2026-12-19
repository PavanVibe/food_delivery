# Deploy FoodHub on Vercel, with hybrid AI retrieval

Date: 2026-12-19

## Intent

FoodHub is a portfolio project. The goal is a public link a recruiter can click once and see the whole product working: browse the menu, log in with a demo account, get AI recommendations, and open the owner dashboard with real analytics. The AI recommendations are the headline feature, so they must answer in seconds on the first click, and the whole thing must cost nothing to run.

While moving the AI service onto Vercel, its retrieval changes from pure semantic search to hybrid search (BM25 keyword ranking plus dense vector ranking, fused with Reciprocal Rank Fusion).

## Goals

- Frontend, Express API and FastAPI AI service all run on Vercel's free (Hobby) plan.
- PostgreSQL runs on Neon's free tier, seeded with the full dataset (menu plus 50K orders), so the analytics dashboard looks real.
- AI recommendations and "For You" use hybrid retrieval: BM25 and FAISS, fused with RRF.
- The existing RAG guarantees hold: hard filters (veg only, max price), re-reading live data from Postgres, the guard that drops invented dish ids, and the fallback when the LLM fails.
- Local development and Docker Compose keep working, including the no-API-key mode that uses local `all-MiniLM-L6-v2` embeddings.
- The README describes the deployment, the hybrid retrieval and the live demo link accurately.
- Sub-100 ms latency on 50K+ order records, measured, not assumed (see Latency).
- Secured APIs: no endpoint, including the AI service's public URL, exposes data or paid quota without the right credential (see Security).

## Non-goals

- Redis on the deployed site. Caching already turns itself off when `REDIS_URL` is unset. Upstash can be added later by setting one env var.
- Hybrid search for the search bar (`GET /foods/search`). It stays keyword plus trigram search, which suits typed dish names.
- Custom domain. The default `*.vercel.app` URLs are fine.
- Rate limits shared across serverless instances. The in-memory limiter applies per instance, which is acceptable for a portfolio demo.

## Anti-goals (failure even if it technically works)

- A recruiter's first AI request takes more than a few seconds, or shows an error or empty state because something was asleep or still warming up.
- Recommendations name dishes that aren't on the menu, or show stale prices.
- The README claims something the deployed site doesn't do (for example, still naming all-MiniLM as the production embedding model).
- Secrets end up in the repo or in client-side bundles.

## Constraints

- Vercel Python functions have a bundle size limit, so PyTorch and `sentence-transformers` can't be in the deployed AI service.
- Vercel's filesystem is read-only except `/tmp`, and `/tmp` lasts only as long as a warm instance does.
- Serverless instances don't share memory. A rebuild triggered on one instance doesn't reach the others.
- Code paths that fire and forget may be cut off once the response is sent (`aiService.requestReindex` in the backend works this way).
- Neon needs SSL and works best with its pooled connection string. Keep the Postgres pool small per instance.
- The Gemini API key is already in use for the LLM, and the deployed embeddings will use the same key.

## Approaches considered

1. **Everything on Vercel, with Gemini embeddings (chosen).** All three services run as Vercel projects. The AI service switches to hosted embeddings and builds its index in `/tmp`. One platform, nothing sleeps for long, and the AI code change is small.
2. **Frontend and API on Vercel, AI service unchanged on Hugging Face Spaces.** No AI code changes, but the Space sleeps after 48 hours without visits, so a recruiter could hit a cold start of a minute or more. Two platforms to manage. Rejected because of the first-click requirement.
3. **Render or Railway for the AI service.** Render's free tier sleeps after 15 minutes and has too little RAM for PyTorch. Railway isn't free. Rejected.

For hybrid fusion, LangChain's `EnsembleRetriever` was considered. It doesn't accept filters per call and doesn't return scores, and both are needed (the veg and price filters, and the `relevance` field in the API). So fusion is hand-written RRF inside `MenuIndex`, and `BM25Retriever` (or `rank_bm25` directly) supplies the keyword ranking.

## Design

### Topology

Three Vercel projects from the same GitHub repo, each with its own Root Directory:

| Vercel project | Root dir | Serves |
|---|---|---|
| foodhub-web | `frontend/` | Vite static build. Rewrites `/api/*` to the backend project's URL, and everything else to `index.html` (SPA fallback for React Router). |
| foodhub-api | `backend/` | Express app as a Vercel function. |
| foodhub-ai | `ai-services/` | FastAPI app as a Vercel Python function. |

The frontend keeps calling `/api` on its own origin, so the browser never makes cross-origin requests. `CORS_ORIGIN` on the backend is still set to the web URL.

Deploys use Vercel's GitHub integration on the `origin` repo (`PavanVibe/food_delivery`, the public one the README badge points to), so pushing to `master` there redeploys all three. The `private` remote (`food_delivery_dev`) is not connected to Vercel.

### Database

- A Neon project with a `foodhub` database, seeded from `database/init/*.sql`, including the 50K orders.
- `backend/scripts/db-setup.js` connects to a `postgres` admin database to create the target database, and Neon may not have one. The builder can either create `foodhub` in the Neon console and make the script skip creation when the target exists, or apply the SQL files directly with `psql`. `05_vacuum.sql` must still work, or be skipped on Neon.
- Both functions use Neon's pooled connection string (`DATABASE_URL`, `sslmode=require`). The backend sets `DB_POOL_MAX` to a small value (about 3).

### Backend on Vercel

- Export the Express `app` as the function entry. `server.js` (which calls `listen`, handles signals and connects to Redis) stays for local and Docker use. Follow whatever entry convention Vercel's current Express support expects, adding a thin entry file if needed.
- Env: `NODE_ENV=production`, `DATABASE_URL`, `DB_POOL_MAX`, `JWT_SECRET` (a new strong secret; production refuses the dev default), `CORS_ORIGIN`, `AI_SERVICE_URL` (the foodhub-ai URL), `INTERNAL_API_KEY` (a new random value shared with the AI service). Leave `REDIS_URL` unset.
- Redis connects lazily or is skipped when `REDIS_URL` is unset. Nothing should depend on `server.js` having run.
- `requestReindex` must not be lost after the response is sent: use Vercel's `waitUntil` or await it with a short timeout. The AI service's staleness check (below) is the safety net either way.

### AI service on Vercel

**Embeddings.** Add an `embedding_provider = "gemini"` option using `GoogleGenerativeAIEmbeddings` from `langchain-google-genai` (already a dependency), with the model configurable (`EMBEDDING_MODEL`; the builder checks the current recommended Gemini embedding model). Vectors are normalised so the existing cosine-from-L2 conversion stays correct. The `huggingface` and `fake` providers stay for local, Docker and CI use.

**Dependencies.** `requirements.txt` becomes the deployable set with no torch: fastapi, pydantic, pydantic-settings, psycopg, numpy, faiss-cpu, langchain-core, langchain-community, langchain-google-genai and `rank_bm25`. `sentence-transformers` and `langchain-huggingface` move to a separate `requirements-local.txt`, which the Dockerfile installs on top. Add `rank_bm25` to `requirements-dev.txt`.

**Index location and lifecycle.**
- On Vercel, `INDEX_DIR=/tmp/indexes/menu`.
- On the first request to a cold instance (or at startup, whichever Vercel's ASGI runtime runs reliably), load the index from `/tmp` if its fingerprint matches. Otherwise build it: one batched embedding call for all dishes.
- The fingerprint includes the embedding provider and model as well as the menu text, so switching models never loads a mismatched index.
- **Staleness across instances:** each instance re-checks the menu fingerprint at most once every 60 seconds (configurable) and rebuilds if it changed. `/index/rebuild` still forces a rebuild on the instance that receives it.
- If the index can't be built on a cold start (Gemini or the DB is down), the endpoints return the existing 503 "index not ready" error, and the next request tries again.

### Hybrid retrieval

Inside `MenuIndex`:

- **BM25 side:** built from the same `Document`s FAISS indexes (`describe(food)` text plus metadata), in memory, rebuilt whenever FAISS is built or loaded. It isn't persisted, since rebuilding takes milliseconds. Tokens are lower-cased with punctuation stripped. The `allowed(meta)` filter applies to BM25 results, scoring all documents and then filtering, which is fine at this menu size.
- **Dense side:** unchanged, `similarity_search_with_score` with the filter and `fetch_k`.
- **Fusion:** Reciprocal Rank Fusion, `score = Σ 1 / (k_rrf + rank)` over both lists, `k_rrf = 60`, equal weights. Weights and `k_rrf` are settings. Return the top `k` food ids.
- **`relevance` in the API:** the RRF score divided by the highest score possible (rank 1 in both lists), so it stays in 0 to 1. The frontend doesn't display it.
- **If the query embedding fails:** fall back to BM25-only ranking for that request instead of failing. Log it, and report it in the response's `engine` field (for example `hybrid-bm25-only`) so it can be seen.
- `engine` values: `rag-llm` and `retrieval-only` keep their meaning. Retrieval itself is now hybrid, and `/health` reports `retrieval: "hybrid"`.

Everything downstream of `search()` is unchanged: re-reading live data, the LLM chain, the hallucination guard and the fallback.

### AI service env on Vercel

`DATABASE_URL`, `GEMINI_API_KEY`, `EMBEDDING_PROVIDER=gemini`, `EMBEDDING_MODEL`, `LLM_MODEL`, `INDEX_DIR=/tmp/indexes/menu`, `INTERNAL_API_KEY`.

### Latency: sub-100 ms on 50K+ orders

Baseline (local Postgres 18, 50,033 orders and 100,141 order items, `npm run benchmark`): every hot query (order history, owner queue, admin list, analytics summary, sales, top foods, peak hours, menu list, fuzzy search) has p95 at or under 5 ms. The 180-day full-scan query is about 67 ms. The indexes already meet the target, so no query work is planned unless Neon shows otherwise.

To keep the claim true when deployed:
- Put the Vercel functions (`regions` in each project's `vercel.json`) in the same cloud region as the Neon database.
- Run `npm run benchmark` against Neon after seeding. Every hot query must keep p95 under 100 ms.
- Add `backend/scripts/api-latency.js`: it hits the key public and authenticated endpoints on a base URL (menu list, search, order history, analytics summary, AI recommend) N times after warm-up and prints p50 and p95. Warm API p95 under 100 ms is the target for every endpoint except AI recommend, which waits on the embedding and LLM calls and is reported separately.
- Caveat to state honestly: Neon's free tier suspends compute after about 5 minutes idle, so the first request after a quiet period pays a cold start of a few hundred ms. The README states the claim as "p95 < 100 ms on 50K+ orders (warm)".

### Security: secured APIs

The backend already has JWT auth with role-based access, bcrypt, Zod on every input, Helmet, rate limits, and errors that don't leak internals. Going public opens these gaps, and this work closes them:

1. **Open AI service endpoints (critical).** `/recommend` and `/recommend/for-you/{user_id}` take no key, so on a public URL anyone could read recommendations built from any user's order history or use up the Gemini quota. Every AI endpoint except `/health` requires `X-Internal-Key` (compared in constant time), and the backend sends it on every call. In production, `/docs`, `/redoc` and `/openapi.json` are switched off.
2. **Default secrets in production.** The backend already refuses the dev `JWT_SECRET` in production. Extend that check to `INTERNAL_API_KEY` in both the backend and the AI service.
3. **JWT algorithm pinning.** `jwt.verify` and `jwt.sign` explicitly use `HS256`.
4. **Frontend security headers** via `frontend/vercel.json`: a Content-Security-Policy that allows only same-origin scripts and API, plus the image hosts the menu uses; `X-Content-Type-Options: nosniff`; `Referrer-Policy`; `frame-ancestors 'none'`. This matters because the JWT is stored in `localStorage`.
5. **Tests** for each item: the AI service rejects missing or wrong keys, docs are off in production, startup fails with default secrets in production, and tokens signed with another algorithm are rejected.

Still out of scope, and stated in the README rather than claimed: shared rate limits across instances (per instance only) and moving the JWT to an httpOnly cookie.

### Tests

- AI unit tests (fake embeddings, no network):
  - RRF fusion order and normalisation
  - a dish found only by BM25 (an exact rare word) appears in results
  - filters apply on both sides
  - BM25-only fallback when embedding raises an error
  - the fingerprint changes when the provider or model changes
  - the staleness re-check triggers a rebuild
- Existing backend, frontend and AI suites still pass. CI installs `rank_bm25`.

### Verification after deploying

- `/api/health` on the web URL shows the database up.
- Log in as the demo customer, owner and admin.
- A query that depends on a keyword (for example "arrabbiata") and one that depends on meaning (for example "something light and healthy") both return sensible dishes.
- "For You" works for the demo customer.
- The owner dashboard's charts show the seeded data.
- The first AI request on a cold instance returns within a few seconds.

### README

- Add a "Live demo" link and a "Deployment (Vercel + Neon)" section.
- Update the RAG section: hybrid BM25 + FAISS with RRF; Gemini embeddings in production and all-MiniLM locally or in Docker; the BM25-only fallback.

## Left to the builder

- The exact Vercel entry conventions for Express and FastAPI, and whether per-project `vercel.json` files are needed.
- Neon seeding mechanics (script changes or `psql`).
- BM25 tokenisation details, and the RRF settings within the design above.
- How the backend's reindex call survives serverless (`waitUntil` or a short await).
- The current Gemini embedding model name and its output dimension.

## Done by the user (accounts and dashboards)

Claude can't sign in to Vercel or Neon. The user creates the accounts, connects the GitHub repo, creates the three Vercel projects with their root directories, and pastes env vars. Claude prepares all code and config and gives step-by-step instructions with the exact values.

## Separate from this work

The local `origin` remote URL has a GitHub personal access token embedded in it. Revoke that token and reset the remote to a plain HTTPS URL before connecting the repo to Vercel.
