# 🍔 FoodHub: AI-Powered Food Delivery & Restaurant Analytics

[![CI/CD](https://github.com/PavanVibe/food_delivery/actions/workflows/ci.yml/badge.svg)](https://github.com/PavanVibe/food_delivery/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-foodhub--web--seven.vercel.app-000?logo=vercel)](https://foodhub-web-seven.vercel.app)

### 👉 Live demo: **[foodhub-web-seven.vercel.app](https://foodhub-web-seven.vercel.app)**

FoodHub is a full-stack food ordering platform with two sides. Customers get **AI meal recommendations** from a hybrid retrieval (RAG) pipeline. Restaurant owners get an **operations dashboard** with sales analytics and a live kitchen queue. It runs as three independently deployed services (React, Express, FastAPI) on a PostgreSQL database seeded with **50,000+ orders**.

**React · Node.js/Express · Python/FastAPI · PostgreSQL · LangChain · FAISS · BM25 · Gemini · JWT · Zod · Docker · GitHub Actions · Vercel · Neon**

---

## Try it in 2 minutes

| Role | Email | Password | What to look at |
|---|---|---|---|
| Customer | `demo@foodhub.dev` | `Demo@123` | AI Search, personalised "Picked for you" recommendations, cart and checkout, order history |
| Restaurant owner | `owner@foodhub.dev` | `Owner@123` | Restaurant dashboard: revenue, peak hours, top dishes, live order queue |
| Admin | `admin@foodhub.dev` | `Admin@123` | Platform-wide analytics across every restaurant |

1. Open the **[live demo](https://foodhub-web-seven.vercel.app)** and sign in as the **customer**.
2. Go to **AI Search** and try `arrabbiata` (an exact dish name), then `something light and healthy` (a description of intent). Both find the right dishes because search combines keyword and semantic matching.
3. Back on the home page, **Picked for you** recommends dishes the customer hasn't tried yet, based on their order history.
4. Add a dish from **Spice Route**, **Biryani Bros** or **Green Bowl** to the cart and check out. Then sign in as the **owner** (who runs those restaurants) and move the new order through the live queue on the **Dashboard**.

---

## Highlights

- **Hybrid RAG recommendations.** Every query is ranked two ways, with **BM25** keyword scoring and **FAISS** vector similarity, and the two rankings are merged with **Reciprocal Rank Fusion**. The top dishes are re-checked against the live database, then **Gemini** picks the final suggestions and writes the reasons. Any dish the model names that wasn't retrieved is discarded, so it can't recommend something that isn't on the menu.
- **Personalisation.** A customer's order history shapes the prompt. The "Picked for you" feed suggests untried dishes similar to their favourites, and vegetarian customers only get vegetarian dishes.
- **Microservice architecture.** A React frontend, an Express REST API (30+ endpoints, MVC + repository layers) and a FastAPI AI service, each deployed independently on Vercel, with PostgreSQL on Neon.
- **Restaurant analytics at scale.** Revenue trends, peak ordering hours, top dishes and an order-status breakdown, computed over 50K+ orders and 100K+ order items. A schema in third normal form uses targeted B-tree, partial, covering and trigram indexes.
- **Correct ordering logic.** Checkout locks the cart rows, re-prices every item from the database, splits the cart into one order per restaurant and commits in a single transaction. The server enforces the order status state machine.
- **Security.** JWT auth with role-based access (customer / owner / admin), bcrypt, Zod validation on every input, and rate limiting. Service-to-service calls are authenticated with a shared key, and the frontend sets a strict Content-Security-Policy.
- **Resilient by design.** If the LLM fails, recommendations fall back to retrieval ranking. If the embedding API fails, they fall back to keyword search. If Redis is down, caching switches off and the app keeps working.
- **Tested and automated.** 120+ automated tests across the three services. GitHub Actions runs lint, unit and integration tests and Docker builds on every push, and publishes images to GHCR.

---

## Architecture

```mermaid
flowchart LR
    U([Browser]) --> W["<b>Web</b><br/>React + Vite<br/><i>Vercel</i>"]
    W -- "/api/*" --> B["<b>API</b><br/>Node.js + Express<br/><i>Vercel Function</i>"]
    B -- "SQL" --> P[("<b>PostgreSQL</b><br/>50K+ orders<br/><i>Neon</i>")]
    B -- "internal key" --> A["<b>AI service</b><br/>FastAPI + LangChain<br/><i>Vercel Function</i>"]
    A --> X[("Hybrid index<br/>BM25 + FAISS")]
    A -- "live prices,<br/>order history" --> P
    A -- "embeddings +<br/>generation" --> G["Gemini"]
```

| Service | Stack | Responsibility |
|---|---|---|
| **Web** (`frontend/`) | React 19, Vite, React Router | Customer storefront, AI search, cart and checkout, restaurant dashboard |
| **API** (`backend/`) | Node.js, Express 5, `pg`, Zod, JWT | Auth and roles, menu, cart, orders, kitchen workflow, analytics, AI proxy |
| **AI service** (`ai-services/`) | Python, FastAPI, LangChain, FAISS, rank-bm25, Gemini | Hybrid retrieval, grounding, LLM recommendations, personalisation |
| **Database** (`database/init/`) | PostgreSQL | Normalised schema, indexes, seed menu, generator for 50K realistic orders |

The browser only talks to the web domain. Vercel forwards `/api/*` to the API service, so there are no cross-origin calls. The AI service has its own URL but rejects every request that lacks the API's shared key.

### How the AI recommendations work

1. **Index.** Each dish becomes a document: name, description, cuisine, diet, spice level, nutrition, and plain-language traits such as "high protein" or "budget friendly". The same documents feed a FAISS vector index and a BM25 keyword index.
2. **Retrieve (hybrid).** BM25 catches exact names and rare words. FAISS catches meaning and intent. Reciprocal Rank Fusion merges the two rankings, and the veg-only and max-price filters apply to both.
3. **Ground.** Retrieved dishes are re-read from PostgreSQL, so sold-out items and changed prices never reach the user.
4. **Generate.** A LangChain prompt, Gemini and a structured output parser pick the dishes and write short reasons, using the customer's order history as context.
5. **Guard.** Picks outside the retrieved set are dropped. If any step fails, the service falls back gracefully instead of returning an error.

Production uses Gemini embeddings so the serverless function stays small. Local and Docker runs use the on-device `all-MiniLM-L6-v2` model and need no API key.

---

## Security

- **Authentication:** JWT (HS256 pinned), bcrypt password hashing, role-based access control enforced on every protected route.
- **Input handling:** Zod schemas validate every request body, query and path parameter. Errors return a consistent shape and never leak internals.
- **Service-to-service:** every AI endpoint except `/health` requires a shared internal key, compared in constant time. API docs are disabled in production, and both services refuse to start with default secrets.
- **Web:** strict Content-Security-Policy, HSTS, `nosniff`, a referrer policy and a permissions policy. Helmet on the API.
- **Abuse protection:** rate limits on login and AI endpoints.
- **Safe persistence:** the vector index is stored as raw vectors plus JSON, never deserialised with pickle.

---

## Testing & CI/CD

| Suite | Command | Coverage |
|---|---|---|
| API unit tests (56) | `npm test` in `backend/` | Auth, JWT pinning, validation, role-based access, cart pricing, checkout, order state machine, analytics scoping, AI proxy, production secret guards |
| API integration tests (10) | `npm run test:integration` | The full customer → kitchen flow against a real PostgreSQL database |
| AI service tests (46) | `pytest` in `ai-services/` | Hybrid fusion, keyword fallback, filters, hallucination guard, LLM fallback, personalisation, index freshness, cold-start retry, internal-key auth |
| Frontend tests (14) | `npm test` in `frontend/` | Protected routes, login flow, add to cart, formatting |

**Pipeline ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):** lint and unit tests for all three services → integration tests against PostgreSQL + Redis with the 50K-order seed → Docker image builds → publish to GitHub Container Registry on `master`. Vercel redeploys all three services on every push to `master`.

---

## Database design

```
users ─┬─< restaurants ─< foods >─ categories
       ├─< cart_items >──────┘
       └─< orders ─< order_items >─ foods
```

- Prices are snapshotted on `order_items.unit_price`, so order history never changes when a menu price does.
- **Indexes:**
  - `orders(user_id, created_at DESC)` for a customer's order history
  - `orders(restaurant_id, created_at DESC)` for dashboards
  - a covering `orders(created_at) INCLUDE (…)` index for analytics
  - a partial index on active orders for the kitchen queue
  - a `pg_trgm` GIN index for typo-tolerant search ("panner" finds "Paneer")

<details>
<summary><b>API reference</b></summary>

All routes are prefixed with `/api`. Responses use `{ data, meta? }`; errors use `{ error: { code, message, details? } }`.

| Area | Method & path | Access |
|---|---|---|
| Health | `GET /health` | public |
| Auth | `POST /auth/register` · `POST /auth/login` · `GET /auth/me` | public / user |
| Menu | `GET /foods` (filters, sort, pagination) · `GET /foods/search` (fuzzy) · `GET /foods/:id` · `GET /categories` | public |
| Menu admin | `POST /foods` · `PATCH /foods/:id` · `DELETE /foods/:id` | restaurant owner / admin |
| Restaurants | `GET /restaurants` · `GET /restaurants/:id` (with menu) · `GET /restaurants/mine` | public / staff |
| Cart | `GET /cart` · `POST /cart/items` · `PATCH /cart/items/:foodId` · `DELETE /cart/items/:foodId` · `DELETE /cart` | customer |
| Orders | `POST /orders` (checkout) · `GET /orders` · `GET /orders/:id` · `PATCH /orders/:id/cancel` | customer |
| Kitchen | `GET /orders/manage` · `PATCH /orders/:id/status` | owner / admin |
| AI | `POST /ai/recommend` · `GET /ai/for-you` | public / customer |
| Analytics | `GET /analytics/summary` · `/sales` · `/top-foods` · `/peak-hours` | owner (own restaurants) / admin |

Order status flow: `pending → confirmed → preparing → out_for_delivery → delivered` (or `cancelled`).

</details>

---

## Run it locally

### With Docker (recommended)

```bash
git clone https://github.com/PavanVibe/food_delivery.git
cd food_delivery
cp .env.example .env        # optional: add GEMINI_API_KEY for LLM-written recommendations
docker compose up --build
```

Open **http://localhost:8080**. The database is created and seeded with the menu and 50K orders on first start. Without a Gemini key, the AI service still works using retrieval ranking only.

<details>
<summary><b>Without Docker</b></summary>

Prerequisites: Node 20+, Python 3.11+, PostgreSQL 14+ (Redis optional).

```bash
# 1. Database: schema, indexes and seed data
cd backend
cp .env.example .env          # set DB_* credentials
npm install
npm run db:setup

# 2. API on http://localhost:5000
npm run dev

# 3. AI service on http://localhost:8000
cd ../ai-services
python -m venv .venv && .venv\Scripts\activate      # source .venv/bin/activate on macOS/Linux
pip install -r requirements-local.txt
cp .env.example .env          # same DB_* values, plus GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000

# 4. Web on http://localhost:5173 (proxies /api to the API)
cd ../frontend
npm install
npm run dev
```

</details>

<details>
<summary><b>Deploying your own copy (Vercel + Neon)</b></summary>

| Vercel project | Root directory | Serves |
|---|---|---|
| web | `frontend/` | Static Vite build; `vercel.json` forwards `/api/*` to the API and sets security headers |
| api | `backend/` | Express app as a Vercel Function |
| ai | `ai-services/` | FastAPI app as a Vercel Python Function |

1. Create a Neon project and seed it: `DATABASE_URL=<neon url> npm run db:setup` (in `backend/`).
2. Import this repo into Vercel three times, once per root directory.
3. Environment variables:
   - **ai:** `APP_ENV=production`, `DATABASE_URL`, `GEMINI_API_KEY`, `EMBEDDING_PROVIDER=gemini`, `EMBEDDING_MODEL=gemini-embedding-2`, `INDEX_DIR=/tmp/indexes/menu`, `INTERNAL_API_KEY`
   - **api:** `NODE_ENV=production`, `DATABASE_URL`, `DB_POOL_MAX=3`, `JWT_SECRET`, `INTERNAL_API_KEY` (same value), `AI_SERVICE_URL`, `CORS_ORIGIN`
4. Point the `/api/*` rewrite in `frontend/vercel.json` at your API's URL.

</details>

---

## Project structure

```
food_delivery/
├── frontend/           React + Vite: pages, components, context, API client
├── backend/            Express API: routes → controllers → services → repositories, validators, middleware
├── ai-services/        FastAPI + LangChain: hybrid index (BM25 + FAISS), RAG chain, recommender
├── database/init/      Schema, indexes, seed menu, 50K-order generator
├── docker-compose.yml  Local stack: web, API, AI service, PostgreSQL, Redis
└── .github/workflows/  CI/CD pipeline
```

## Author

Built by **[PavanVibe](https://github.com/PavanVibe)**. Feedback and questions are welcome via [GitHub issues](https://github.com/PavanVibe/food_delivery/issues).

## License

MIT
