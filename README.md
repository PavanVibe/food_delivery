# 🍔 FoodHub — AI-Powered Food Delivery & Analytics Platform

[![CI/CD](https://github.com/PavanVibe/food_delivery/actions/workflows/ci.yml/badge.svg)](https://github.com/PavanVibe/food_delivery/actions/workflows/ci.yml)

**Live demo:** LIVE_DEMO_URL · log in with `demo@foodhub.dev` / `Demo@123` (customer) or `owner@foodhub.dev` / `Owner@123` (restaurant dashboard)

A full-stack food ordering platform that serves **personalised meal recommendations** with a RAG pipeline and gives restaurants an **operations dashboard** — from menu discovery and checkout to a live kitchen queue and sales analytics.

**React · Node.js/Express · FastAPI · PostgreSQL · Redis · LangChain · FAISS · JWT · bcrypt · Zod · Docker · GitHub Actions**

---

## Highlights

- **Three independently deployable services** — React frontend, Express REST API, FastAPI AI microservice — deployed on **Vercel** with **Neon** PostgreSQL, and orchestrated locally with Docker Compose alongside PostgreSQL and Redis.
- **Hybrid RAG recommendation engine** — every query is ranked two ways, **BM25** keyword scoring and **FAISS** dense-vector search, and the rankings are merged with **Reciprocal Rank Fusion**, so exact dish names ("arrabbiata") and intent ("something light and healthy") both land. The top matches are re-read from PostgreSQL (live price/availability) and passed to Gemini as the only allowed context; any dish id the LLM returns that wasn't retrieved is dropped, so answers stay grounded in the real menu.
- **Personalisation** — the customer's order history shapes the prompt, and a "For You" feed recommends untried dishes similar to their favourites (vegetarians stay vegetarian).
- **Express backend in MVC + Repository layers** — 30 REST endpoints, JWT (HS256-pinned) auth with role-based access (customer / restaurant owner / admin), bcrypt hashing, Zod validation on every input, rate limiting, Helmet.
- **Secured service-to-service calls** — the AI service rejects every request without a shared internal key (constant-time compared), hides its API docs in production, and refuses to boot with default secrets; the web app ships a strict Content-Security-Policy.
- **Sub-100 ms on 50K+ orders** — hot queries run at p95 ≤ 5 ms on the seeded 50,033-order / 100,141-item dataset, and warm API round trips stay well under 100 ms (see [Performance](#performance)).
- **Redis read-through caching** for menus, restaurants, analytics and AI answers, with prefix invalidation on menu writes and graceful fallback when Redis is down.
- **PostgreSQL schema in 3NF** with targeted B-tree, partial, covering and trigram (GIN) indexes; seeded with **50,000+ orders / 100,000+ order items** for realistic analytics.
- **Restaurant dashboard** — revenue trend, peak hours, top dishes, status breakdown, and a live order queue with an enforced status state machine.
- **CI/CD** — GitHub Actions runs lint + unit tests for all three services, integration tests against real PostgreSQL + Redis, a query-latency report, Docker builds, and publishes images to GHCR on `master`.

## Architecture

```mermaid
flowchart LR
    U[Browser] --> F["Frontend<br/>React + Vite<br/>(nginx)"]
    F -- "/api" --> B["Backend<br/>Express REST API"]
    B --> P[(PostgreSQL)]
    B --> R[(Redis cache)]
    B -- "/recommend<br/>(internal key)" --> A["AI service<br/>FastAPI + LangChain"]
    A --> X[("BM25 + FAISS<br/>hybrid index")]
    A --> P
    A --> G[Gemini LLM]
```

### Recommendation flow (RAG)

1. **Index** — each dish becomes a LangChain `Document` (name, description, cuisine, diet, spice, nutrition, plain-language traits such as "high protein" or "budget friendly"). The same documents feed a FAISS inner-product index (unit vectors, so scores are cosine similarity) and an in-memory BM25 index. The index is persisted with a fingerprint of the menu *and* the embedding model, and each instance re-checks that fingerprint at most once a minute, so menu edits propagate across serverless instances.
2. **Retrieve (hybrid)** — BM25 and FAISS each rank the menu with hard filters (veg-only, max price) applied on both sides, and Reciprocal Rank Fusion (k = 60) merges the two rankings. If the embedding API is unavailable, retrieval degrades to BM25-only instead of failing.
3. **Ground** — retrieved ids are re-read from PostgreSQL so sold-out items or changed prices never reach the user.
4. **Generate** — a LangChain prompt → Gemini → `PydanticOutputParser` chain picks dishes and writes short reasons, using the customer's order history as context.
5. **Guard** — picks outside the retrieved set are discarded; if the LLM fails, times out, or no key is configured, the service falls back to retrieval-only ranking.

**Embeddings:** production uses Gemini `gemini-embedding-2` (768 dims) so the serverless bundle stays small; local and Docker runs use on-device `all-MiniLM-L6-v2` and need no API key.

## Quick start (Docker)

```bash
git clone https://github.com/PavanVibe/food_delivery.git
cd food_delivery
cp .env.example .env        # optional: add GEMINI_API_KEY for LLM re-ranking
docker compose up --build
```

| Service | URL |
|---|---|
| Web app | http://localhost:8080 |
| REST API | http://localhost:5000/api/health |
| AI service docs | http://localhost:8000/docs |
| PostgreSQL | localhost:5433 (`foodhub` / `foodhub`) |

The database is created and seeded on first start (menu + 50K orders). Without a Gemini key the AI service still works in retrieval-only mode.

## Deployment (Vercel + Neon)

The live demo runs as three Vercel projects built from this repo, with PostgreSQL on Neon:

| Vercel project | Root directory | What it serves |
|---|---|---|
| `foodhub-web` | `frontend/` | Static Vite build; `vercel.json` rewrites `/api/*` to the API project and sets security headers |
| `foodhub-api` | `backend/` | Express app (`src/app.js`) as a Vercel Function |
| `foodhub-ai` | `ai-services/` | FastAPI app (`app/main.py`) as a Vercel Python Function; the index lives in `/tmp` |

1. Create a Neon project and seed it: `DATABASE_URL=<neon pooled url> npm run db:setup` (in `backend/`).
2. Import the repo into Vercel three times, once per root directory above.
3. Set the environment variables:
   - **foodhub-ai:** `DATABASE_URL`, `GEMINI_API_KEY`, `EMBEDDING_PROVIDER=gemini`, `EMBEDDING_MODEL=gemini-embedding-2`, `INDEX_DIR=/tmp/indexes/menu`, `INTERNAL_API_KEY`, `APP_ENV=production`
   - **foodhub-api:** `NODE_ENV=production`, `DATABASE_URL`, `DB_POOL_MAX=3`, `JWT_SECRET`, `INTERNAL_API_KEY` (same value), `AI_SERVICE_URL` (the foodhub-ai URL), `CORS_ORIGIN` (the foodhub-web URL)
4. Point the `/api` rewrite in `frontend/vercel.json` at the foodhub-api URL.

Redis is optional: without `REDIS_URL` caching switches off and everything still works.

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Customer (has order history) | `demo@foodhub.dev` | `Demo@123` |
| Restaurant owner | `owner@foodhub.dev` | `Owner@123` |
| Admin | `admin@foodhub.dev` | `Admin@123` |

## Local development

Prerequisites: Node 20+, Python 3.11+, PostgreSQL 14+, Redis (optional).

```bash
# 1. Database: creates the DB, schema, indexes and seed data
cd backend
cp .env.example .env          # set DB_* credentials
npm install
npm run db:setup              # add --skip-orders for a menu-only seed

# 2. Backend (http://localhost:5000)
npm run dev

# 3. AI service (http://localhost:8000)
cd ../ai-services
python -m venv .venv && .venv\Scripts\activate      # source .venv/bin/activate on macOS/Linux
pip install -r requirements-local.txt   # requirements.txt is the slim serverless set
cp .env.example .env          # same DB_* values, plus GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000

# 4. Frontend (http://localhost:5173, proxies /api to the backend)
cd ../frontend
npm install
npm run dev
```

## API

All routes are prefixed with `/api`. Responses use `{ data, meta? }`; errors use `{ error: { code, message, details? } }`.

| Area | Method & path | Access |
|---|---|---|
| Health | `GET /health` | public |
| Auth | `POST /auth/register` · `POST /auth/login` · `GET /auth/me` | public / user |
| Menu | `GET /foods` (filters, sort, pagination) · `GET /foods/search` (fuzzy) · `GET /foods/:id` · `GET /categories` | public |
| Menu admin | `POST /foods` · `PATCH /foods/:id` · `DELETE /foods/:id` | owner of restaurant / admin |
| Restaurants | `GET /restaurants` · `GET /restaurants/:id` (with menu) · `GET /restaurants/mine` | public / staff |
| Cart | `GET /cart` · `POST /cart/items` · `PATCH /cart/items/:foodId` · `DELETE /cart/items/:foodId` · `DELETE /cart` | customer |
| Orders | `POST /orders` (checkout) · `GET /orders` · `GET /orders/:id` · `PATCH /orders/:id/cancel` | customer |
| Kitchen | `GET /orders/manage` · `PATCH /orders/:id/status` | owner / admin |
| AI | `POST /ai/recommend` · `GET /ai/for-you` | public / customer |
| Analytics | `GET /analytics/summary` · `/sales` · `/top-foods` · `/peak-hours` | owner (own restaurants) / admin |

Checkout locks the cart rows (`SELECT … FOR UPDATE`), re-prices every item from the database, splits the cart into one order per restaurant and writes everything in a single transaction. Order status follows `pending → confirmed → preparing → out_for_delivery → delivered` (or `cancelled`), enforced server-side with compare-and-set updates.

## Database design

```
users ─┬─< restaurants ─< foods >─ categories
       ├─< cart_items >──────┘
       └─< orders ─< order_items >─ foods
```

- Prices are snapshotted on `order_items.unit_price`, so history never changes when a menu price does.
- Key indexes: `orders(user_id, created_at DESC)` for order history, `orders(restaurant_id, created_at DESC)` for dashboards, a covering `orders(created_at) INCLUDE (…)` for analytics, a partial index on live orders for the kitchen queue, and a `pg_trgm` GIN index for typo-tolerant search ("panner" finds "Paneer").
- `npm run benchmark` (in `backend/`) times the hot queries against the seeded 50K-order dataset; CI prints this report on every run.

## Performance

Measured on the seeded dataset (50,033 orders, 100,141 order items):

| Layer | What | p95 |
|---|---|---|
| Database (`npm run benchmark`) | order history, owner queue, admin list, analytics summary / sales / top foods / peak hours, menu list, fuzzy search | ≤ 5 ms each |
| HTTP (`npm run latency <url>`) | `GET /api/foods`, `/api/foods/search`, `/api/orders`, `/api/analytics/summary`, warm | 5–15 ms locally |
| HTTP | `POST /api/ai/recommend` (embedding + LLM call) | ~1–1.7 s, reported separately |

The deployed demo is measured the same way with `npm run latency https://<web-url>`. Neon's free tier suspends idle compute, so the first request after a quiet spell pays a cold start of a few hundred ms; the figures above are warm.

## Security

- JWT auth (HS256 pinned) with role-based access; bcrypt password hashing; Zod validation on every input; Helmet; rate limits on auth and AI routes.
- The AI service is reachable on its own public URL, so every endpoint except `/health` requires the shared `X-Internal-Key`; API docs are disabled in production, and both services refuse to start with default secrets.
- The FAISS index is stored as raw vectors + JSON, with no pickle deserialisation.
- The web app sends a strict CSP (`script-src 'self'`, `frame-ancestors 'none'`), `nosniff`, HSTS and a restrictive Permissions-Policy.
- Known limits of the free serverless setup: rate limits are per instance, and the session token lives in `localStorage` (mitigated by the CSP).

## Testing

| Service | Command | What it covers |
|---|---|---|
| Backend | `npm test` | 56 unit tests: auth, JWT algorithm pinning, validation, RBAC, cart pricing, checkout, state machine, analytics scoping, AI proxy + internal key, production secret guards |
| Backend | `npm run test:integration` | full customer → kitchen flow against real PostgreSQL |
| AI service | `pytest` | 45 tests: hybrid BM25 + FAISS fusion, BM25-only fallback, filters on both rankings, hallucination guard, LLM fallback, personalisation, cross-instance staleness, cold-start retry, internal-key auth, API |
| Frontend | `npm test` | protected routes, login flow, add-to-cart, formatting |

## Project structure

```
food_delivery/
├── backend/            Express API — src/{routes,controllers,services,repositories,validators,middleware}
├── ai-services/        FastAPI + LangChain — app/{main,menu,schemas}, app/rag/{documents,hybrid,vector_store,chain,recommender}
├── frontend/           React + Vite — src/{pages,components,context,api}
├── database/init/      schema, indexes, seed menu, 50K-order generator
├── docker-compose.yml
└── .github/workflows/  CI/CD pipeline
```

## License

MIT
