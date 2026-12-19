import { afterEach, describe, expect, it, vi } from "vitest";

const STRONG_SECRET = "a-strong-production-secret-value";

async function loadEnvWith(vars) {
  vi.resetModules();
  for (const [key, value] of Object.entries(vars)) vi.stubEnv(key, value);
  const exit = vi.spyOn(process, "exit").mockImplementation(() => {
    throw new Error("process.exit");
  });
  const error = vi.spyOn(console, "error").mockImplementation(() => {});
  try {
    await import("../../src/config/env.js");
  } catch {
    // exit was called
  }
  return { exit, error };
}

describe("production environment guard", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("refuses the default internal API key in production", async () => {
    const { exit } = await loadEnvWith({ NODE_ENV: "production", JWT_SECRET: STRONG_SECRET, INTERNAL_API_KEY: "dev-internal-key" });
    expect(exit).toHaveBeenCalledWith(1);
  });

  it("starts with strong secrets in production", async () => {
    const { exit } = await loadEnvWith({ NODE_ENV: "production", JWT_SECRET: STRONG_SECRET, INTERNAL_API_KEY: "a-random-internal-key" });
    expect(exit).not.toHaveBeenCalled();
  });
});
