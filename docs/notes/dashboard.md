# Dashboard: verified versions and facts (2026-12-10)

## Python

- fastapi 0.166.0, starlette 1.10.0, uvicorn 0.56.0 (`uv add`, versions from `uv.lock`).
  Plain `uvicorn`, not `uvicorn[standard]`, which adds native httptools/uvloop/watchfiles.
- Starlette 1.10's `TestClient` raised `StarletteDeprecationWarning: Using httpx with
  starlette.testclient is deprecated; install httpx2 instead` (an error under our pytest
  settings). `httpx2` 2.18.1 is on PyPI from github.com/pydantic/httpx2 and is listed in
  starlette 1.10.0's own `full` extra (PyPI JSON `requires_dist`); added as a dev
  dependency.
- `uvicorn.run` accepts `server_header` (checked with `inspect.signature`); it is False so
  responses carry no `server` header (tested).

## npm packages (registry, `npm view <pkg> version` and `peerDependencies`)

| Package | Version | Note |
|---|---|---|
| vite | 8.4.2 | bundles with rolldown; `require('rolldown')` and `require('lightningcss')` load natively under Smart App Control |
| @vitejs/plugin-react | 6.3.1 | peer vite ^8 |
| react, react-dom | 19.3.1 | |
| @mui/material | 9.6.0 | peer react ^19; MUI 9 `Stack` no longer takes system props such as `alignItems` (tsc error), so they go in `sx` |
| @emotion/react, @emotion/styled | 11.14.0, 11.14.1 | MUI peers |
| @tanstack/react-query | 5.108.7 | |
| react-router | 8.5.4 | |
| typescript | 5.9.3 | not 7.0.2: typescript-eslint 8.75 needs `>=4.8.4 <6.1.0`, openapi-typescript 7.13 needs `^5.x` |
| openapi-typescript | 7.13.0 | |
| eslint, @eslint/js | 10.16.0, 10.0.1 | eslint-plugin-react 7.37.5 supports only up to ESLint 9, so it is not used; the `dangerouslySetInnerHTML` ban is a core `no-restricted-syntax` rule (checked to fire) |
| typescript-eslint | 8.75.0 | peer eslint ^10 |
| eslint-plugin-react-hooks | 7.1.1 | peer eslint ^10 |
| vitest, @vitest/coverage-v8 | 5.1.2 | |
| jsdom | 29.1.1 | not 31.0.1 / 30.x: they need Node `^24.15.0`, this host has 24.11.0; 29.x needs `>=24.0.0` |
| @testing-library/react, jest-dom, user-event | 16.3.3, 8.0.0, 14.6.14 | |
| @playwright/test | 1.65.2 | locally `channel: "msedge"` drives the installed Edge (no browser download); CI installs Chromium |
| prettier | 3.10.2 | |

`npm install` and `npm audit`: 0 vulnerabilities (2026-12-10).

## Images and actions

- `node:24.11.0-trixie-slim@sha256:a7dc5312b263c86d88b02f0665f0f4516292e3490601d3def196f6d4b8aa3f06`:
  index digest from the Docker Hub registry API (HEAD
  `/v2/library/node/manifests/24.11.0-trixie-slim`, `Docker-Content-Digest`, media type OCI
  index), matching the Node version the tests ran on.
- `actions/setup-node@v7.2.0`: latest release (GitHub releases API, published
  2026-12-02); its `action.yml` runs on `node24` and has `node-version` and `cache`.

## Bundle

The production bundle is about 578 kB (179 kB gzipped), mostly MUI; the warning limit is
raised to 700 kB because the app is served from localhost only.
