# SpendGuard AI — Ollama Local AI Integration Guide

SpendGuard AI keeps its **deterministic Tier 0 parser** (0 tokens, ~5–18 ms) as the primary extraction layer. **Ollama** plugs in as an optional, zero-cost, 100% private **Tier 2** escalation provider invoked *only* when Tier 0 confidence falls below `AI_ESCALATION_CONFIDENCE_THRESHOLD` (default `0.72`).

## Environment Availability Note
> **Honest Status:** The Ollama daemon is **not installed** in this remote cloud sandbox VM (`which ollama` returned none; `127.0.0.1:11434` refused connection). All wire contracts (`/api/tags`, `/api/chat`, markdown-fenced JSON parsing, strict Pydantic validation, fallback models, timeouts, retries, and circuit breaker fallback to Tier 0) are verified via `httpx.MockTransport` integration tests in `backend/tests/test_ai_providers.py`. Live model throughput/accuracy benchmarks should be recorded on a host running Ollama.

## Quick Setup (Local Host or Docker Compose)

### Option A: Docker Compose Profile
```bash
docker compose --profile ollama up -d --build
docker compose exec ollama ollama pull qwen2.5:3b
```
Set in `.env`:
```env
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://ollama:11434
OLLAMA_MODEL=qwen2.5:3b
OLLAMA_FALLBACK_MODEL=llama3.2:3b
OLLAMA_KEEP_ALIVE=5m
OLLAMA_NUM_CTX=4096
OLLAMA_TIMEOUT_SECONDS=45
```

### Option B: Local Ollama Daemon
```bash
ollama pull qwen2.5:3b
LLM_PROVIDER=ollama OLLAMA_MODEL=qwen2.5:3b uvicorn app.main:app --port 8000
```

## Recommended Local Models (Receipt JSON Extraction)

| Model | RAM Needed | Best Use Case | Trade-off |
|---|---:|---|---|
| **`qwen2.5:3b`** *(default)* | ~3 GB | Low-latency CPU/laptop extraction; strong structured JSON adherence | May struggle on severely smudged handwriting |
| `qwen2.5:7b-instruct` | ~6–8 GB | Messy Indian GST layouts & noisy OCR repair | Slower on CPU (~2–3× latency vs 3B) |
| `llama3.2:3b` | ~3 GB | Lightweight fallback model | Slightly weaker on non-US tax terminology |
| `qwen2.5:1.5b` | ~1.5 GB | Constrained edge devices / quick fallback | Higher review rate on complex invoices |

## Health Check & Model Availability
Authenticated endpoint:
```bash
GET /api/v1/intelligence/ai-status
```
Returns:
```json
{
  "tier0_deterministic": {"status": "ready", "ocr_enabled": true},
  "tier2_escalation_threshold": 0.72,
  "tier2_provider": {
    "provider": "ollama",
    "configured": true,
    "reachable": true,
    "model": "qwen2.5:3b",
    "model_available": true,
    "available_models": ["qwen2.5:3b"],
    "detail": "Model 'qwen2.5:3b' ready."
  }
}
```
If Ollama is stopped, times out, or returns malformed JSON, the circuit breaker trips cleanly and SpendGuard AI falls back to Tier 0 output without failing receipt uploads.
