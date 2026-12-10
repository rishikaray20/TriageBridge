import { defineConfig } from "@playwright/test";

// One smoke test against the built app served by `tb dashboard serve` over the committed
// results (demo data; no Ollama, OpenSearch or datasets). Locally it drives the installed
// Microsoft Edge, so no browser download is needed; CI uses Playwright's Chromium.
const PORT = 8765;

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    ...(process.env["CI"] ? {} : { channel: "msedge" }),
  },
  webServer: {
    command: `uv run python -m triagebench dashboard serve --results ../results --static dist --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
