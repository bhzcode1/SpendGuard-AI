# SpendGuard AI — Ollama Local AI Integration Guide

SpendGuard AI keeps its **deterministic Tier 0 parser** (0 tokens, ~5–18 ms) as the primary extraction layer. **Ollama** plugs in as an optional, zero-cost, 100% private **Tier 2** escalation provider invoked *only* when Tier 0 confidence falls below `AI_ESCALATION_CONFIDENCE_THRESHOLD` (default `0.72`).

## Environment Availability & Live Verification (2026-12-29)
> **Verified Live:** Ollama (`ollama/ollama:latest` Docker container on `127.0.0.1:11434`) is running with **`qwen2.5:3b`** (1.9 GB) pulled and verified end-to-end through `check_ai_provider_health()` and `escalate_to_llm()` on CPU (4 vCPU, 15 GiB RAM):
> - **Cold call (7 targeted fields, includes model load):** `40,549.6 ms`, `331` tokens, `$0.00`, **7/7 fields extracted accurately** (`merchant_name`, `invoice_number`, `purchase_date`, `total_amount`, `payment_method`, `warranty_months: 24`, `return_window_days: 7`).
> - **Warm call (3 targeted fields, `keep_alive=5m`):** `10,879.3 ms` (**3.7× faster**), `249` tokens (**-24.8% tokens**), `$0.00`, **3/3 fields extracted accurately**.
> - **Tip:** On CPU-only hosts, set `OLLAMA_TIMEOUT_SECONDS=60` so cold model loads never trip the default timeout.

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
