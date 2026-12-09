# Environment doctor: verified facts (2026-12-09)

| Fact | Source | Checked |
|---|---|---|
| `.wslconfig` `[wsl2]` keys `memory` (size, default 50 % of RAM), `swap` (size, default 25 % of RAM), `processors`; sizes in bytes unless a unit such as `3GB` or `512MB` is appended; `wsl --shutdown` may be needed to apply | https://learn.microsoft.com/en-us/windows/wsl/wsl-config | read 2026-12-09 |
| `autoMemoryReclaim` exists only under `[experimental]` (values `disabled`, `gradual`, `dropCache`); not used here | same page | read 2026-12-09 |
| `OLLAMA_MAX_LOADED_MODELS` default 3 on CPU; `OLLAMA_NUM_PARALLEL` default 1 (non-Metal); `OLLAMA_KEEP_ALIVE` default 5 m, overridden by the request `keep_alive` | https://docs.ollama.com/faq | read 2026-12-09 (the GitHub `docs/faq.md` URL returned 404) |
| Ollama on Windows inherits user environment variables; quit and restart the app to apply | https://docs.ollama.com/faq | read 2026-12-09 |
| Applied values visible in Ollama's startup line in `%LOCALAPPDATA%\Ollama\server.log`: `OLLAMA_KEEP_ALIVE:30m0s OLLAMA_MAX_LOADED_MODELS:1 OLLAMA_NUM_PARALLEL:1` | local log | 2026-12-09 |
| Docker VM memory after the cap: `docker info` MemTotal 3,051,470,848 bytes | local | 2026-12-09 |
| `GlobalMemoryStatusEx` fills `MEMORYSTATUSEX.ullAvailPhys` (available physical memory) | https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/ns-sysinfoapi-memorystatusex (structure layout used in `adapters/system/doctor.py`) | layout matches the documented field order |
| Linux `MemAvailable` in `/proc/meminfo` (kB) | proc(5) | standard |
| Ollama `GET /api/version`, `GET /api/ps` (`models[].name`, `models[].size`) | `docs/notes/ollama_api.md`; live responses 2026-12-09 | yes |
