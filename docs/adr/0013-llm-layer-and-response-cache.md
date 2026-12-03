# 0013. LLM layer: providers, retries, keys, digests and the response cache

Date: 2026-12-03. Status: accepted.

## Context

Every LLM strategy talks to a model through the `ChatModel` port. Results must be
reproducible and attributable to exact weights, runs on this laptop are slow (tens of
seconds per call on CPU), the project must stay zero-cost and local, and model output is
untrusted input.

## Decision

**Providers.** `OllamaChatModel` (`/api/chat`, non-streaming) is the default backend.
`OpenAICompatibleChatModel` (`{base}/chat/completions`) covers llama.cpp server, vLLM and
similar; it is off unless `llm.openai_compatible_enabled` is true, and the factory
`build_chat_model` refuses OpenAI-compatible profiles otherwise. `num_ctx` and `think` have
no Chat Completions equivalent and are not sent there. Models are registered in
`config/models.yaml` (size bands 3-4b, 7-9b, 12-14b; `default_small: llama3.2:3b`).

**Retries.** One shared HTTP helper applies `llm.request_timeout_seconds` per request and up
to `llm.max_retries` retries with delays `backoff * 2**i`, on transport errors (connect,
read, timeouts) and HTTP 5xx only. 4xx and malformed replies fail at once. After the last
attempt the adapter raises `ExternalServiceError`; strategies record that as data and force
ESCALATE. Sleep and the monotonic clock are injected. `latency_seconds` is the duration of
the successful attempt (backoff waits excluded).

**Keys.** The API key is read only from the environment variable named in
`llm.openai_compatible_api_key_env` (missing variable: no `Authorization` header). It is
held in a wrapper whose `repr` is `***`, sent only as a bearer header, redacted from any
error text the server echoes, and never logged, cached or part of a digest. Message content
is never logged at INFO; completions log model, token counts, tool-call count and latency.

**Malformed tool arguments are data.** Arguments may arrive as an object or a JSON string;
both are normalised to a mapping. Anything that is not a JSON object is kept under
`__unparsed_arguments__`, so the strategy's argument validation records an invalid step
instead of the adapter crashing. Missing call ids are replaced by a deterministic
`call_<index>_<hash>`.

**Digest.** Ollama: the `/api/tags` digest of the model, resolved once per adapter instance
(`/api/show` has no digest). OpenAI-compatible servers publish none, so the digest is
`sha256(base_url, model)`, and a response's digest also includes `system_fingerprint` when
present. A model swapped behind the same name on an OpenAI-compatible server is therefore
not detected by the cache; Ollama models are.

**Response cache.** `CachedChatModel` is a decorator with the same interface over a SQLite
file (`paths.llm_cache`, WAL mode, `schema_version` table). The key is the SHA-256 of
canonical JSON (sorted keys) of: key-format version, model id, model digest, the *effective*
generation parameters (the adapter's defaults when the caller passes none), messages
(including tool calls and call ids), tools and response schema. Errors are never cached.
`llm.cache_enabled=false` makes it a pass-through that creates no file.

**Cached latency.** A hit returns the stored response with `cached=True` and the *original*
token counts and latency. Cost tables can then report what a run costs from cold, and the
ledger excludes or separates hits through the flag; the actual cache read time (about 0) is
not recorded.

**pydantic at the LLM edge.** Backend replies and `config/models.yaml` are validated with
pydantic models inside `adapters/llm`; shape errors become `ExternalServiceError` or
`ConfigurationError`. The domain types (`domain/llm.py`) stay standard-library only.

## Consequences

Reruns of a fixed configuration are cheap and give identical results, and every response
names the weights that produced it. Changing a prompt, a tool description, a parameter or
the model's weights misses the cache by design. Cached latency figures describe the
original call, so wall-clock time of a cached rerun must be measured separately. The cache
grows without bound; deleting the file is safe.
