# False dismissals: e0b_dev_gate_pilot (da657d640d8cdcd9)

2 attack alert(s) dismissed. The misread tool result is the first cited step that is not evidence, else the first benign-evidence step, else the first tool step (docs/metrics.md, error analysis).

## 1. `1685988653.6730256` (russellmitchell)

- configuration: react (`240024cdac05f72f`), model llama3.2:3b, attempt 1
- attack step (label): service\_scan
- ledger: `data\runs\20261206T074735Z-ad90680a-240024cdac05f72f.jsonl`, run `20261206T074735Z-ad90680a-240024cdac05f72f`
- gate: no gate evaluated (record gate\_triggered=False)
- misread tool result (cited step that is not evidence (empty without coverage, error, unsupported)): step 2 `enrich_entity` status `empty_no_coverage`
  - arguments: `{"entity": "192.168.230.122"}`
  - result: enrich\_entity: empty\_no\_coverage rows=0
- rationale: Benign explanation: 192.168.230.122 and 192.168.230.4 are private IP addresses of the same host, likely a test or development environment.

| step | kind | tool | status | decision | summary |
|---|---|---|---|---|---|
| 0 | model_turn |  | `ok` |  |  |
| 1 | tool_call | `check_coverage` | `hit` |  | check\_coverage: hit rows=55 |
| 1 | model_turn |  | `ok` |  |  |
| 2 | tool_call | `enrich_entity` | `empty_no_coverage` |  | enrich\_entity: empty\_no\_coverage rows=0 |
| 2 | model_turn |  | `ok` |  |  |
| 3 | tool_call | `enrich_entity` | `empty_no_coverage` |  | enrich\_entity: empty\_no\_coverage rows=0 |
| 3 | model_turn |  | `ok` |  |  |
| 4 | tool_call | `enrich_entity` | `hit` |  | enrich\_entity: hit rows=1 |
| 4 | model_turn |  | `ok` |  |  |
| 4 | model_turn |  | `ok` |  |  |
| 4 | decision |  |  | dismiss | Benign explanation: 192.168.230.122 and 192.168.230.4 are private IP addresses of the same host, likely a test or development environment. |

## 2. `1685988725.12088683` (russellmitchell)

- configuration: react (`240024cdac05f72f`), model llama3.2:3b, attempt 1
- attack step (label): wpscan
- ledger: `data\runs\20261206T074735Z-ad90680a-240024cdac05f72f.jsonl`, run `20261206T074735Z-ad90680a-240024cdac05f72f`
- gate: no gate evaluated (record gate\_triggered=False)
- misread tool result (first tool step (nothing usable was cited)): step 1 `check_coverage` status `hit`
  - arguments: `{"end": "2022-01-24T03:58:09+00:00", "host": "intranet_server", "sources": "[\"system.auth\"]"}`
  - result: check\_coverage: hit rows=157
- rationale: Benign explanation: expected user (WPScan v3.8.20) and known service (Apache HTTP/1.1)

| step | kind | tool | status | decision | summary |
|---|---|---|---|---|---|
| 0 | model_turn |  | `ok` |  |  |
| 1 | tool_call | `check_coverage` | `hit` |  | check\_coverage: hit rows=157 |
| 1 | model_turn |  | `ok` |  |  |
| 2 | tool_call | `enrich_entity` | `hit` |  | enrich\_entity: hit rows=1 |
| 2 | model_turn |  | `ok` |  |  |
| 3 | tool_call | `check_coverage` | `hit` |  | check\_coverage: hit rows=157 |
| 3 | model_turn |  | `ok` |  |  |
| 3 | model_turn |  | `ok` |  |  |
| 3 | decision |  |  | dismiss | Benign explanation: expected user (WPScan v3.8.20) and known service (Apache HTTP/1.1) |
