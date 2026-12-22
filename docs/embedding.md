CONNECTION INVENTORY — GPU HOST RETRIEVAL SERVICES (embeddings + reranker)
Prepared 2026-12-05 from the GPU host. Every endpoint below was live-verified
at preparation time. Updated 2026-12-05 18:00 UTC after GPU migration and
re-verification from the client host. Updated 2026-12-14: stella_server.py fixed for
bidirectional attention (see §3B) and all `_trx` collections rebuilt.
Intended reader: the coding agent on the client host.

====================================================================
1. WHAT IS SERVED
====================================================================
Two GPU inference services on the GPU host, plain HTTP, NO authentication:

A. EMBEDDINGS — stella_en_1.5B_v5
   Base URL:   http://<GPU_HOST>:8003/v1
   Model ID:   dunzhang/stella_en_1.5B_v5
   Output:     1024-dim, L2-normalized (unit vectors: dot product = cosine)
   Bind:       Tailscale/VPN address only (LAN exposure removed 2026-12-05)
   Endpoints:  POST /v1/embeddings | GET /v1/models | GET /health

B. RERANKER — BAAI/bge-reranker-large (cross-encoder)
   Base URL:   http://<GPU_HOST>:8004
   Model ID:   BAAI_bge-reranker-large
   Output:     raw relevance logit per (query, document) pair, higher = better
   Bind:       Tailscale/VPN address only (LAN exposure removed 2026-12-05)
   Endpoints:  POST /v1/rerank | GET /v1/models | GET /health

====================================================================
2. HOW TO REACH THEM FROM A CLIENT HOST
====================================================================
Both machines are on the same private tailnet (<TAILNET_DOMAIN>):
  gpu-host    = <GPU_HOST>  (private tailnet address)
  client-host = <CLIENT_HOST>

Use the private/VPN address (or MagicDNS name) configured in
`ECFS_EMBED_URL` / `ECFS_RERANK_URL`. Prerequisite on the client host:
Tailscale running and logged in. Nothing else — no API keys, no tokens,
no headers.

Note: sshd is not running on the client host by default, so the
verification commands in section 6 must be run locally on each host. IP-level
tailnet connectivity between the two boxes was confirmed from both sides.

====================================================================
3. AUTHENTICATION
====================================================================
None at the application layer. Network boundary as of 2026-12-05: the
services bind only the private/VPN address, not 0.0.0.0. Verified
that LAN addresses refuse connections while the
private/tailnet endpoints remain reachable.

Keep Tailscale ACLs restricted to the users/devices that need these services.
If the tailnet is not a sufficient trust boundary, put the services behind
Tailscale Serve or an authenticated reverse proxy; do not re-bind to 0.0.0.0.
A host firewall can provide defense in depth when sudo is available, but the
service-level bind is the enforced control today.

====================================================================
3A. VECTOR-SPACE COMPATIBILITY — DO NOT MIX ENDPOINTS
====================================================================
The same model ID does NOT imply interchangeable vectors. Measured
2026-12-05 between the GPU host and the now-retired client-host local Stella service on
identical texts: cosine 0.6979 and 0.6971. The project's D52 check also
measured a large offset (roughly 0.60-0.92 over its sample), so this is a
real index/query compatibility boundary, not a rounding difference.

  - Index and query an existing collection through the SAME endpoint family.
  - Active production collections (migrated 2026-12-05 to the GPU host path,
    expanded 2026-12-13; all rebuilt in bidirectional vector space 2026-12-14):
    * fcc_docs_trx (3,230 points — FCC orders/notices)
    * fcc_25_110_trx (7,875 points as of D79 across 269 WT 25-110 PNT party
      filings; was 8,879 pre-paragraph)
    * fcc_26_263_trx (473 points as of D80 across 29 MB 26-263 5G Broadcast TV
      party filings)
    * fcc_25_168_trx (713 points as of D80/D81 across 50 MB 25-168 HC2 5G
      Broadcast LPTV party filings, incl. 3 OCR + 2 DOCX salvaged filings)
    * fcc_25_306_trx (8,437 points as of 2026-12-14 across 252 SB 25-306 Space
      Modernization party filings)
    * fcc_25_322_trx (972 points as of 2026-12-14/15 across 42 MB 25-322
      network/affiliate party filings)
    Project defaults point at the local GPU embedder/reranker endpoints
    (override via `ECFS_EMBED_URL` / `ECFS_RERANK_URL`), docket
    collection names get the _trx suffix (ECFS_COLLECTION_SUFFIX overrides it),
    and `<repo>/venv` now includes qdrant-client (D80 — the legacy
    split `/mnt/data/embed/venv` is no longer needed).
  - CPU baseline fcc_25_110 was purged 2026-12-05 (D56, owner order); CPU
    baseline fcc_docs remains stored for A/B only; it has no active
    inference service and must not be queried via the GPU host. Current production
    uses only the _trx collections.
  - fcc_docs_4k is a separate 4096-dim experiment. ws-* is the Kilo workspace
    index, now GPU-backed and outside the ECFS corpus migration.
  - The embedding server pads each request to full 32-item internal batches
    and discards padding outputs, preventing partial-tail vector drift.
    GPU bf16 can still show small numerical differences across batch shapes;
    use cosine/Qdrant Cosine rather than exact vector equality.
  - The 2026-12-05 CPU -> GPU bf16 migration changed vectors too. Across 13
    sampled points from the pre-migration CPU-built fcc_docs_trx, fresh GPU
    embeddings had cosine min 0.99253 / mean 0.99925 / max 0.99995 against
    stored vectors. That old collection has now been rebuilt entirely on the
    final GPU path.

====================================================================
3B. 2026-12-14 BIDIRECTIONAL-ATTENTION FIX (CRITICAL)
====================================================================
`dunzhang/stella_en_1.5B_v5` is a bidirectional Qwen2 encoder
(`modeling_qwen.py` uses `is_causal=False`), but its bundled custom code
crashes on `transformers 5.13.0`. `stella_server.py` therefore loads stock
`Qwen2Model`, which defaults to CAUSAL attention. Under causal attention +
mean pooling the 19-token S2P prefix dominates short queries: unrelated
queries collapse to cos ≈ 0.99 and passages score inverted (relevant 0.42 vs
footnote 0.49).

Fix applied on the GPU host in `~/Documents/vllm/stella_server.py` (backup
`stella_server.py.bak-20261214`): after loading `SentenceTransformer`, set
`layer.self_attn.is_causal = False` on all 28 Qwen2 layers and replace
`transformers.models.qwen2.modeling_qwen2.create_causal_mask` /
`create_sliding_window_causal_mask` with `create_bidirectional_mask`.
Restart with `systemctl --user restart stella-embeddings`; verify log line
`Enabled bidirectional attention mask for Stella Qwen2Model (28 layers)`.

Live verification after fix (GPU bf16):
  NO_S2P cos(FCC_law, cookies):   0.9462 -> 0.3024
  S2P    cos(FCC_law, cookies):   0.9904 -> 0.2050
  S2P good_faith vs relevant/footnote: 0.4225/0.4864 -> 0.7223/0.2867
  Mixed-length batch invariance: 0.999925

All 6 `_trx` collections (21,700 points total) and all 5
`enrichment/*/issue_vectors.json` caches were re-embedded in this space on
2026-12-14; stale `.reuse_*.json` caches were removed. `ws-b8326ca7ee123120`
(Kilo workspace index) was NOT re-indexed. Never mix causal and bidirectional
vectors — if stella_server.py is reverted/rebuilt without this patch, rebuild
every `_trx` collection with `tools/index_chunks_qdrant.py --docket <d> --fresh`.

====================================================================
4. EMBEDDINGS API
====================================================================
Request — POST /v1/embeddings, Content-Type: application/json
  {
    "input": "text"  or  ["text 1", "text 2", ...],   // required
    "model": "dunzhang/stella_en_1.5B_v5",            // optional, ignored by
                                                      // server (uses loaded model)
    "dimensions": 512                                 // optional Matryoshka
  }                                                   // truncation, <= 1024;
                                                      // truncated vectors are
                                                      // re-normalized
Response:
  {
    "object": "list",
    "data": [ {"object": "embedding", "index": 0, "embedding": [0.012, ...]} ],
    "model": "dunzhang/stella_en_1.5B_v5",
    "usage": {"prompt_tokens": 12, "total_tokens": 12}   // rough word-count estimate
  }

curl (verified 2026-12-05):
  curl -s http://<GPU_HOST>:8003/v1/embeddings \
    -H "Content-Type: application/json" \
    -d '{"input": ["first passage", "second passage"]}'

Python, zero dependencies:
  import json, urllib.request

  def embed(texts):
      req = urllib.request.Request(
          "http://<GPU_HOST>:8003/v1/embeddings",
          data=json.dumps({"input": texts}).encode(),
          headers={"Content-Type": "application/json"})
      return [d["embedding"] for d in json.load(urllib.request.urlopen(req))["data"]]

Python, openai SDK:
  from openai import OpenAI
  client = OpenAI(base_url="http://<GPU_HOST>:8003/v1", api_key="not-needed")
  resp = client.embeddings.create(model="dunzhang/stella_en_1.5B_v5",
                                  input=["passage A"])
  vec = resp.data[0].embedding        # len(vec) == 1024

Notes:
  - Vectors are normalized: similarity = plain dot product (no further norm).
  - Server encodes in batches of 32 internally. GPU client timings (including
    network, measured from the client host with FCC text) for 64/128/256/512 texts were
    1.95s / 1.68s / 3.26s / 6.05s. Prefer 128-256 for bulk jobs; 512 works
    but is not automatically faster.
  - GPU inference is much faster than the old CPU path (a 64-text batch took
    roughly 45-60s before migration). /health still shares the process and can
    block briefly behind a large request; use a queue-aware timeout.
  - Re-run vector compatibility checks after hardware, precision, model, or
    server changes. Do not carry forward old CPU-derived latency guidance.

====================================================================
5. RERANKER API
====================================================================
Request — POST /v1/rerank, Content-Type: application/json
  {
    "query": "what is the passage about",   // required
    "documents": ["passage 1", "passage 2"], // required, non-empty list
    "top_n": 6,                              // optional: keep only top N
    "return_documents": false,               // optional: echo docs in response
    "model": "bge-reranker-large"            // optional, ignored by server
  }

Response (results sorted by relevance_score, descending):
  {
    "model": "BAAI_bge-reranker-large",
    "results": [
      {"index": 0, "relevance_score": 8.139, "document": null},
      ...
    ],
    "usage": {"prompt_tokens": 0, "total_tokens": 0}
  }

curl (verified 2026-12-05):
  curl -s http://<GPU_HOST>:8004/v1/rerank \
    -H "Content-Type: application/json" \
    -d '{"query": "capital of France",
         "documents": ["Paris is the capital of France.", "The weather is nice."],
         "top_n": 1, "return_documents": true}'

Python, zero dependencies:
  import json, urllib.request

  def rerank(query, documents, top_n=None):
      body = {"query": query, "documents": documents, "return_documents": True}
      if top_n:
          body["top_n"] = top_n
      req = urllib.request.Request(
          "http://<GPU_HOST>:8004/v1/rerank",
          data=json.dumps(body).encode(),
          headers={"Content-Type": "application/json"})
      return json.load(urllib.request.urlopen(req))["results"]

Notes:
  - relevance_score is a RAW cross-encoder logit — NOT 0..1, not normalized.
    Typical range roughly -10..+10, higher = more relevant. Fine for ranking
    within one query; do not threshold across queries without calibration.
    Pin endpoint AND hardware/precision, and record model ID/revision with
    evaluation output. CPU and GPU bf16 scores are not directly comparable.
  - Each (query, document) pair is truncated to 512 tokens.
  - GPU reranking measured from the client host: 50 docs = 0.35s, 200 docs = 1.03s.
    A 500-doc request FAILED with CUDA OOM because GPU1 is shared with the
    qwen vLLM. Keep requests at or below the verified 200-doc level until the
    server implements mini-batching or more VRAM is available. "Hundreds+"
    is not unlimited.
  - results[].index = position in the request's documents array.
  - Standard two-stage retrieval pattern: embed query + corpus via :8003,
    vector top-K (e.g. 15-50), rerank to top-N (e.g. 5-10) via :8004.

====================================================================
6. VERIFICATION CHECKLIST (run on the client host)
====================================================================
  # 1. tailnet up?
  tailscale status | grep -E "gpu-host|client-host"

  # 2. embedder alive? expect {"status":"ok",...} (may queue behind inference)
  curl -s -m 30 http://<GPU_HOST>:8003/health

  # 3. reranker alive? expect {"status":"ok",...}
  curl -s -m 30 http://<GPU_HOST>:8004/health

  # 4. embedding smoke test — expect a 1024-float vector
  curl -s -m 30 http://<GPU_HOST>:8003/v1/embeddings \
    -H "Content-Type: application/json" -d '{"input": "hello"}' | head -c 200

  # 5. rerank smoke test — expect Paris to score highest
  curl -s -m 60 http://<GPU_HOST>:8004/v1/rerank \
    -H "Content-Type: application/json" \
    -d '{"query": "capital of France",
         "documents": ["Paris is the capital of France.", "The weather is nice."],
         "top_n": 1}'

# 6. LAN exposure check — both should fail with connection refused
  curl -s -m 5 http://<LAN_IP>:8003/health
  curl -s -m 5 http://<LAN_IP>:8004/health

  # 7. Vector compatibility — before pointing a NEW collection at an endpoint,
  # compare same-text vectors to the collection's reference endpoint and
  # confirm dimension/norm. Do not assume model ID equality is sufficient.

If step 1 passes but steps 2-5 time out, check service load/queueing first
(a bulk embedding job can block /health). Then check the tailnet ACL on the
device in the Tailscale admin console. Also verify a host firewall or
local bind has not intentionally blocked a non-Tailscale caller.

====================================================================
7. SERVER-SIDE FACTS (ops context, not needed to call the APIs)
====================================================================
Host:    gpu-host (Ubuntu, private/Tailscale address <GPU_HOST>)
         All inference runs here. The legacy embedder/reranker user units on
         the client host are stopped and disabled; it has no inference listeners.
Services: systemd USER units, lingering enabled (survive reboot):
           stella-embeddings.service  -> <GPU_HOST>:8003
           reranker-server.service    -> <GPU_HOST>:8004
Runtime:  GPU0 = stella_en_1.5B_v5 bf16, GPU1 =
          BAAI/bge-reranker-large bf16; both share cards with qwen4 vLLM
          (vLLM virtualenv, FastAPI/uvicorn + torch)
Binding:  unit drop-ins pass `--host <GPU_HOST>`; both scripts now default
          to 127.0.0.1 for ad-hoc/manual starts
GPU flags: unit drop-ins pass --device cuda --dtype bfloat16 and set
          CUDA_VISIBLE_DEVICES=0 (stella) / 1 (reranker). A manual start
          without these flags still uses the scripts' CPU defaults.
          Startup log lines saying "ready on CPU" are stale hard-coded text;
          nvidia-smi confirms the service processes use GPU memory.
Weights:  stella in local HF cache (~/.cache/huggingface);
          reranker at /mnt/4tb-nvme/4tb-nvme-models/hf_models/
          BAAI_bge-reranker-large (model.safetensors, 2.24 GB)
Source:   ~/Documents/vllm/stella_server.py, ~/Documents/vllm/reranker_server.py
Manual restart if ever needed:
  systemctl --user restart stella-embeddings reranker-server