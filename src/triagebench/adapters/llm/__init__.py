"""Chat-model adapters: Ollama, OpenAI-compatible servers and an on-disk response cache (ADR 0013).

The adapters implement `triagebench.ports.llm.ChatModel`. They also expose
`model_digest()` and `default_params` (see `DigestingChatModel`) so that the cache and the
ledger know exactly which weights and options produced a reply.
"""
