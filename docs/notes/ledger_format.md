# Investigation ledger: JSONL format and hash chain

Verified 2026-12-03 for Phase 2 (work package C). Code: `src/triagebench/domain/ledger.py`
(entry, hash), `src/triagebench/adapters/ledger/` (JSONL codec, writer, reader, factory),
`src/triagebench/application/runs.py` (run service).

## Files

- One append-only file per run: `<paths.runs_dir>/<run_id>.jsonl` (default `data/runs/`).
- Run ids must be safe file names on every platform (`validate_run_id`): 1 to 128 characters
  from `A-Z a-z 0-9 _ . -`, starting with a letter or digit, no `..`, not ending in `.`, and
  not a Windows device name (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`, also
  with an extension such as `nul.txt`). Anything else raises `ConfigurationError`. Model
  names such as `qwen3:4b` are therefore not valid run ids (`:` is illegal on Windows).
- UTF-8, one JSON object per line, every line ends in `\n` (written in binary mode, so no
  `\r\n` on Windows). Lines are written with
  `json.dumps(entry.to_dict(), ensure_ascii=False, separators=(",", ":"))`, so non-ASCII
  text stays readable. Field order in the file follows `LedgerEntry.to_dict()` and does not
  matter for the hash.

## Schema (every field is always present; unknown fields are rejected)

| Field | JSON type | Meaning |
|---|---|---|
| `run_id` | string | Run id (equals the file name stem) |
| `alert_id` | string | Alert under investigation; `""` for `run_start` |
| `strategy`, `model` | string | Strategy name and model id (or classifier hash) |
| `prompt_template_version` | string | `name@version` of the prompt template, `""` if none |
| `step` | integer >= 0 | Step index within the alert's investigation (`0` for `run_start` and for a decision forced by the run service) |
| `kind` | string | `run_start`, `model_turn`, `tool_call`, `parse_failure`, `gate`, `challenge`, `decision` |
| `timestamp` | string | ISO 8601 in UTC, `datetime.isoformat()` (for example `2030-03-01T01:00:00+00:00`) |
| `tool`, `arguments` | string, object | Tool name and its JSON arguments (tool calls) |
| `status`, `summary` | string | Result status and one-line summary |
| `prompt_tokens`, `completion_tokens` | integer >= 0 | Token counts |
| `latency_seconds` | number | Wall time of the step |
| `decision`, `rationale` | string | Final decision (`dismiss`/`escalate`) and rationale (decision entries) |
| `data` | object | Kind-specific JSON (gate requirements, cited steps, `error` for a forced escalate) |
| `prev_hash` | string | `entry_hash` of the previous line; `"0" * 64` (`GENESIS_HASH`) on line 1 |
| `entry_hash` | string | SHA-256 (hex) of the canonical form of this entry without `entry_hash` |

The `run_start` entry (written by `TriageRunService`, always line 1) has in `data`: `mode`
(`one` or `sample`), `split` (`dev`), `n`, `alert_ids` (run order), `scenarios`,
`split_hash` (`SplitManifest.content_hash()`), `seed`, and `horizon`
(`look_back_seconds`, `look_ahead_seconds`). Strategies write their own steps and their
`decision` entry; if a strategy raises, the run service writes one `decision` entry with
`decision = "escalate"`, `step = 0` and `data = {"error": "<Type>: <message>",
"forced": true, "forced_reason": "strategy_error"}`, then continues with the next alert.

## Hash canonicalisation

```
canonical = json.dumps(body_without_entry_hash, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False)
entry_hash = sha256(canonical.encode("utf-8")).hexdigest()
```

`json.dumps` uses its default `allow_nan=True`, so a NaN or infinite latency would be
written as `NaN`/`Infinity` (Python reads these back; strict JSON tools do not). Strings with
lone surrogates cannot be encoded as UTF-8 and make `LedgerEntry.chained` raise
`UnicodeEncodeError`; model output should be sanitised before it is put into an entry.

## Verification

`JsonlLedgerReader.verify(path)` reads the file, and for each line in order (1-based):

1. parses it strictly (UTF-8, JSON object, exact field set, exact JSON types, valid kind,
   timezone-aware timestamp, domain invariants); failure: `unparseable entry ...`;
2. recomputes the hash; mismatch: `entry_hash does not match ... (edited entry)`;
3. checks `prev_hash` against the previous line's hash (genesis for line 1); mismatch:
   `first entry does not start from the genesis hash` or `prev_hash does not match the
   previous entry (line deleted, added or moved)`;
4. finally, a last line without `\n` is reported as a truncated write.

It returns `LedgerVerification(location, entries=<number of lines>, valid, first_bad_line,
reason)`. A missing file raises `NotFoundError`. An edited entry whose hash was recomputed is
caught on the next line (its `prev_hash` no longer matches). Limitation: deleting whole lines
from the *end* of a file leaves a valid shorter chain; this is only detectable against an
external record of the head hash or the entry count (for example the run's report).

`JsonlLedgerReader.entries(path)` parses the lines without checking the chain (it raises
`IntegrityError` naming the line if one cannot be parsed); round trip is exact, including
`arguments`/`data` (JSON arrays come back as tuples inside frozen mappings) and timestamps
in UTC.

### By hand

```python
import hashlib, json, sys

prev = "0" * 64
with open(sys.argv[1], "rb") as handle:
    for number, raw in enumerate(handle, start=1):
        body = json.loads(raw.decode("utf-8"))
        stored = body.pop("entry_hash")
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        ok = hashlib.sha256(canonical.encode("utf-8")).hexdigest() == stored
        if not ok or body["prev_hash"] != prev:
            sys.exit(f"line {number}: broken chain")
        prev = stored
print("ok, head", prev)
```

## Writing and durability

- `JsonlLedgerFactory(runs_dir).open(run_id)` validates the run id, creates `runs_dir` and
  the file if needed, and verifies an existing file first: a broken ledger raises
  `IntegrityError` and is never extended. Otherwise the writer continues the chain from the
  last entry's hash.
- Each `append` opens the file in `ab` mode, checks with `os.fstat` that its size is what this
  writer last saw (another writer or an edit raises `IntegrityError` instead of forking the
  chain), writes the line, `flush()`es and `os.fsync()`s, and closes the file. Entries of
  another run id are refused (`IntegrityError`). `OSError` becomes `ExternalServiceError`.
- Decision: fsync per entry, file closed between entries. The `LedgerWriter` port has no
  `close()`, so "fsync at close" would leave the last entries unsynced; per-entry sync keeps
  at most one partially written line after a crash, which verification reports as truncated.
  Measured with `uv run python fsync_bench.py` (300 appends of a ~620-byte line, Python
  3.12.10, Windows 11, NTFS, i3-1305U), milliseconds per entry:

  | Variant | Temp dir (two runs) | Repository `data/` |
  |---|---|---|
  | open + fstat + write + flush + fsync + close (chosen) | 2.83 | 1.08 |
  | open + write + flush + close (no fsync) | 0.90 | 0.64 |
  | file kept open, flush + fsync | 0.52 | 0.67 |

  A ReAct step costs seconds of CPU inference, so 1 to 3 ms per entry is negligible.

## Sources checked

- Python 3.12.10 standard library, checked in the project interpreter
  (`uv run python -c ...`): `inspect.signature(json.dumps)` shows `ensure_ascii=True,
  allow_nan=True, separators=None, sort_keys=False` defaults (so the code passes them
  explicitly); `os.fsync.__doc__` is "Force write of fd to disk."; `datetime.fromisoformat`
  parses the output of `isoformat()` (exercised by the round-trip contract test);
  `random.Random(seed).shuffle` shuffles in place (determinism for a fixed seed and Python
  version is exercised by `test_sample_order_is_deterministic_and_prefix_stable`). Opening
  with mode `ab` appends at the end of the file; `os.fstat(fd).st_size` gives its size.
- structlog 26.1.0 installed source `.venv/Lib/site-packages/structlog/contextvars.py`:
  `merge_contextvars` uses `event_dict.setdefault(...)`, so a `run_id` bound on the run
  service's logger takes precedence over the command's `run_id` context variable.
  `structlog/testing.py`: `capture_logs()` (used in the unit tests) swaps the configured
  processors for a `LogCapture` and yields the event dicts including bound values.
- `SplitGuard.verify(*, allow_change=False)` in `application/splits.py` satisfies the
  `SplitVerifier` protocol in `application/runs.py` (an extra keyword-only argument with a
  default is compatible with `verify(self) -> SplitManifest`). `runs.py` does not import
  `application.splits`, which the Phase 2 import contract forbids.
