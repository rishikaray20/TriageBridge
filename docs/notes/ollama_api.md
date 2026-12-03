# Chat-model backends: verified facts (Ollama, OpenAI-compatible)

Verified 2026-12-03 against the local Ollama 0.40.19 (http://localhost:11434), the official
docs and the Ollama Go source. Used by `src/triagebench/adapters/llm/` (ADR 0013).

## Sources

- Ollama API docs: https://github.com/ollama/ollama/blob/main/docs/api.md (read as
  `raw.githubusercontent.com/ollama/ollama/main/docs/api.md`).
- Ollama request/response types: https://github.com/ollama/ollama/blob/main/api/types.go.
- Local calls: `GET /api/version`, `GET /api/tags`, `POST /api/show`, and two tiny
  `POST /api/chat` calls with `llama3.2:3b` (`num_ctx` 2048, `num_predict` <= 32).
- OpenAI Chat Completions reference: https://developers.openai.com/api/reference/resources/chat
  (where https://platform.openai.com/docs/api-reference/chat/create redirects to).
- llama.cpp server README: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md.
- Model library pages: https://ollama.com/library/<name>; registry manifests
  `https://registry.ollama.ai/v2/library/<name>/manifests/<tag>` (lead, see "Model registry").
- httpx 0.29.0 installed source (`.venv/Lib/site-packages/httpx`): `MockTransport(handler)`,
  exception tree (`TransportError` > `TimeoutException` / `NetworkError` > `ConnectError`),
  `Client(base_url=..., timeout=..., transport=...)`, `Client.request(method, url, json=,
  headers=, timeout=)`.

## `GET /api/version`

Observed: `{"version":"0.40.19"}`.

## `GET /api/tags` (source of the model digest)

Observed (abridged):

```json
{"models":[{"name":"llama3.2:3b","model":"llama3.2:3b",
  "modified_at":"2026-12-03T15:26:47.3226809+05:30","size":2019393189,
  "digest":"a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72",
  "details":{"family":"llama","parameter_size":"3.2B","quantization_level":"Q4_K_M",
             "context_length":131072, ...},
  "capabilities":["completion","tools"]},
 {"name":"qwen3:4b", ..., "size":2497293931,
  "digest":"359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7",
  "capabilities":["completion","tools","thinking"]}]}
```

`digest` is the manifest digest of the local model (plain hex, no `sha256:` prefix). The
adapter matches `name` or `model` against the configured id (and `<id>:latest` if the id has
no tag), once per adapter instance.

## `POST /api/show`

Observed keys: `thinking, license, modelfile, parameters, template, template_source, details,
model_info, capabilities, modified_at`. **There is no `digest`**, which the docs confirm, so
`/api/show` is not used for the digest. Unknown model: HTTP 404,
`{"error":"model 'nope:1b' not found"}` (the error shape Ollama uses for 4xx).

## `POST /api/chat`

Request fields used (docs + `ChatRequest` in `api/types.go`): `model`, `messages`, `tools`,
`format` (raw JSON: `"json"` or a JSON Schema object), `options` (map), `stream` (pointer bool,
we send `false`), `think` (bool or level). Option keys used: `temperature`, `seed`, `num_ctx`,
`num_predict` (our `max_tokens`), `top_p` (listed in the docs' options example; the full
list is the Modelfile parameter table).

Message (`Message` in `api/types.go`): `role`, `content`, `thinking,omitempty`,
`images,omitempty`, `tool_calls,omitempty`, `tool_name,omitempty`, `tool_call_id,omitempty`.
`ToolCall`: `id,omitempty`, `function` `{index, name, arguments}`; `arguments` is a JSON
object (custom ordered-map marshalling). Tool-result message per the docs:
`{"role":"tool","content":"11 degrees celsius","tool_name":"get_weather"}`; we also send
`tool_call_id` when we have one (the field exists in `Message`).

Response (`ChatResponse` + embedded `Metrics`): `model`, `created_at`, `message`, `done`,
`done_reason`, `total_duration` (ns), `load_duration`, `prompt_eval_count,omitempty`,
`prompt_eval_cached_count`, `prompt_eval_duration`, `eval_count,omitempty`, `eval_duration`.
Because the counts are `omitempty`, the adapter defaults missing counts to 0.

Observed call 1 (tool), request
`{"model":"llama3.2:3b","stream":false,"think":false,"messages":[{"role":"user","content":
"What is the weather in Tokyo? Use the tool."}],"tools":[{"type":"function","function":
{"name":"get_weather",...}}],"options":{"temperature":0,"seed":1,"num_ctx":2048,"num_predict":32}}`:

```json
{"model":"llama3.2:3b","created_at":"2026-12-03T10:18:05.9288452Z",
 "message":{"role":"assistant","content":"",
   "tool_calls":[{"id":"call_70kmr4ck",
     "function":{"index":0,"name":"get_weather","arguments":{"city":"Tokyo"}}}]},
 "done":true,"done_reason":"stop","total_duration":47167669200,"load_duration":36174081400,
 "prompt_eval_count":159,"prompt_eval_cached_count":0,"prompt_eval_duration":8361982000,
 "eval_count":14,"eval_duration":2089518000}
```

Facts: 0.40.19 returns a tool-call `id` and `function.index` (the docs examples show
neither); `arguments` arrived as an object. `think: false` is accepted by a model without the
`thinking` capability (llama3.2:3b).

Observed call 2 (structured output), `format` =
`{"type":"object","properties":{"prime":{"type":"boolean"}},"required":["prime"]}`:

```json
{"model":"llama3.2:3b","message":{"role":"assistant","content":"{\"prime\": true}"},
 "done":true,"done_reason":"stop","total_duration":16334552600,
 "prompt_eval_count":34,"prompt_eval_cached_count":15,"eval_count":6, ...}
```

The constrained reply is JSON text in `message.content`.

Cost on this laptop: first call 47 s (36 s model load), second 16 s.

## OpenAI-compatible `POST {base}/chat/completions`

From the OpenAI reference:

- `messages[]`: roles `system`, `user`, `assistant`, `tool` (also `developer`). Assistant
  `tool_calls[]` = `{id, type:"function", function:{name, arguments}}` where **`arguments` is
  a JSON string** that may be invalid. Tool results: `{"role":"tool","content":...,
  "tool_call_id":...}` (no tool name field).
- `tools[]` = `{"type":"function","function":{name, description, parameters, strict}}`.
- `response_format` = `{"type":"json_schema","json_schema":{name (required), description,
  schema, strict (default false)}}`. We send `name: "response"` and no `strict`, because
  strict mode requires schema restrictions pydantic schemas do not always meet.
- `temperature` [0, 2], `top_p`, `seed` (best effort; watch `system_fingerprint`),
  `max_tokens` (deprecated by OpenAI in favour of `max_completion_tokens`, but it is what
  llama.cpp/vLLM-style servers accept; we send `max_tokens`).
- Response: `choices[0].message.{content (string|null), tool_calls}`, `finish_reason`,
  `usage.{prompt_tokens, completion_tokens, total_tokens}`, optional `system_fingerprint`.
- No equivalent of `num_ctx` or `think`: the server's own settings apply (ignored by the
  adapter, documented in ADR 0013).

llama.cpp server: accepts `response_format` as `{"type":"json_schema","schema":{...}}` or the
OpenAI wrapper form; tool calling needs `--jinja` (on by default); keys via `--api-key`,
sent as `Authorization: Bearer <key>`. Its README does not mention `system_fingerprint`.

## Digests

- Ollama: the `/api/tags` digest of the configured model.
- OpenAI-compatible: no weight digest is published. `model_digest()` (used in cache keys) is
  `sha256(base_url + "\n" + model)`; a response's `model_digest` is
  `sha256(base_url + "\n" + model + "\n" + system_fingerprint)` when the server sends a
  fingerprint, else the same as `model_digest()`. `base_url` is httpx's normalised form,
  which always ends in `/`.

## Model registry (`config/models.yaml`)

Lead-verified 2026-12-03 (registry manifests for sizes, library badges for capabilities):
llama3.2:3b 2.02 GB tools; qwen3:4b 2.50 GB tools+thinking; ministral-3:3b 2.95 GB tools;
granite4:3b 2.10 GB tools; qwen3:8b 5.23 GB; llama3.1:8b 4.92 GB tools; ministral-3:8b
6.02 GB tools; qwen3:14b 9.28 GB; ministral-3:14b 9.08 GB tools; gemma4:12b 8.02 GB
tools+thinking; gemma3 has no tool support (excluded).

Re-checked by package A on 2026-12-03:

- Local `/api/tags`: llama3.2:3b `size` 2019393189 B and capabilities `completion, tools`;
  qwen3:4b 2497293931 B and `completion, tools, thinking`.
- https://ollama.com/library/qwen3: badges `tools`, `thinking`; tags qwen3:4b 2.5 GB (256K
  context), qwen3:8b 5.2 GB (40K), qwen3:14b 9.3 GB (40K). So qwen3:8b and qwen3:14b are
  registered with `tools, thinking`.

`capabilities` in the registry lists the library badges only (`tools`, `thinking`); Ollama's
local `completion` capability is implicit for every text model.
