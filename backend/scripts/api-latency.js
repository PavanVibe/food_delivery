// Times real HTTP round trips against a running deployment. Usage: node scripts/api-latency.js <baseUrl> [--runs 30]
const args = process.argv.slice(2);
const base = (args.find((arg) => !arg.startsWith("--")) ?? "http://localhost:5173").replace(/\/$/, "");
const runsFlag = args.indexOf("--runs");
const RUNS = runsFlag >= 0 ? Number(args[runsFlag + 1]) : 30;
const AI_RUNS = Math.min(RUNS, 10); // stays under the 30/min AI rate limit
const WARMUP = 3;
const BUDGET_MS = 100;

async function call(method, path, { token, body } = {}) {
  const res = await fetch(`${base}${path}`, {
    method,
    headers: {
      ...(body && { "Content-Type": "application/json" }),
      ...(token && { Authorization: `Bearer ${token}` }),
    },
    body: body && JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${method} ${path} -> ${res.status}`);
  return res.json();
}

const login = async (email, password) => (await call("POST", "/api/auth/login", { body: { email, password } })).data.token;

const percentile = (sorted, p) => sorted[Math.min(sorted.length - 1, Math.ceil((p / 100) * sorted.length) - 1)];

async function time(fn, runs) {
  for (let i = 0; i < WARMUP; i++) await fn();
  const samples = [];
  for (let i = 0; i < runs; i++) {
    const started = performance.now();
    await fn();
    samples.push(performance.now() - started);
  }
  return samples.sort((a, b) => a - b);
}

const customer = await login("demo@foodhub.dev", "Demo@123");
const owner = await login("owner@foodhub.dev", "Owner@123");

// [name, request, runs, counts toward the latency budget]
const cases = [
  ["GET /api/foods", () => call("GET", "/api/foods?limit=24"), RUNS, true],
  ["GET /api/foods/search (fuzzy)", () => call("GET", "/api/foods/search?q=panner"), RUNS, true],
  ["GET /api/orders (customer)", () => call("GET", "/api/orders", { token: customer }), RUNS, true],
  ["GET /api/analytics/summary (owner)", () => call("GET", "/api/analytics/summary", { token: owner }), RUNS, true],
  ["POST /api/ai/recommend", () => call("POST", "/api/ai/recommend", { body: { query: "spicy paneer" } }), AI_RUNS, false],
];

const rows = [];
let failed = false;
for (const [name, fn, runs, budgeted] of cases) {
  const samples = await time(fn, runs);
  const p95 = percentile(samples, 95);
  if (budgeted && p95 >= BUDGET_MS) failed = true;
  rows.push({
    endpoint: name,
    runs,
    "p50 ms": +percentile(samples, 50).toFixed(1),
    "p95 ms": +p95.toFixed(1),
    "max ms": +samples.at(-1).toFixed(1),
    budget: budgeted ? `< ${BUDGET_MS} ms` : "info",
  });
}

console.log(`Target: ${base} (after ${WARMUP} warm-up calls each)\n`);
console.table(rows);
if (failed) {
  console.error(`A budgeted endpoint has p95 >= ${BUDGET_MS} ms`);
  process.exit(1);
}
