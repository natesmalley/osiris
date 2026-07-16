"""Generate synthetic inference telemetry: prefix waste, semantic dupes, idle gaps.

Produces a JSONL stream to stdout. Pipe to sample/requests.jsonl for the
quickstart::

    python3 scripts/gen_synthetic.py > sample/requests.jsonl

The generated workload bakes in all three waste patterns Osiris detects:

1. ``duplicate_prefix`` — 40 requests share a large static system prompt.
   Each pays full prefill cost because the prefix is never cached.

2. ``semantic_dupe`` — 8 near-identical questions each generate an independent
   full completion (an exact-match or semantic cache would have caught them).

3. ``idle_capacity`` — total busy time is a tiny fraction of the window,
   leaving the host mostly idle.
"""

import json
import random
import time

random.seed(42)
now = time.time()

# Simulate a documentation assistant with a large, repeated system prompt.
# This is the canonical duplicate_prefix scenario: the static context block
# is prepended to every request instead of being prefix-cached at the serving
# layer, so every request pays full prefill cost for the same tokens.
SYSTEM = (
    "You are a helpful technical documentation assistant. Provide accurate, "
    "concise answers with references to relevant sections where applicable. "
    "Always explain your reasoning step by step before giving the final answer. "
    "Format code examples in fenced blocks with the appropriate language tag. "
) * 4  # repeated to produce a realistically large static prefix

out = []

# 1. duplicate-prefix group: same large system prompt, tiny dynamic tail
for i in range(40):
    q = random.choice([
        "How do I configure connection pooling?",
        "What is the difference between authentication and authorization?",
        "How do I set up structured logging in Python?",
        "What are the retry semantics for failed requests?",
    ])
    out.append({
        "ts": now - random.uniform(0, 600),
        "model": "llama3:8b",
        "prompt": f"{SYSTEM}\n[request-id {i}] {q}",
        "prompt_tokens": len(SYSTEM) // 4 + 15,
        "completion_tokens": random.randint(80, 200),
        "latency_ms": random.randint(900, 2600),
    })

# 2. semantic dupes: users asking effectively the same question in slightly
#    different ways, each generating an independent full completion
base = "how do I paginate through large API result sets"
for i in range(8):
    variant = base + random.choice(["", "?", " efficiently", " using cursors", "??"])
    out.append({
        "ts": now - random.uniform(0, 600),
        "model": "llama3:8b",
        "prompt": variant,
        "prompt_tokens": 14,
        "completion_tokens": 150,
        "latency_ms": 1400,
    })

# 3. sparse total traffic -> idle_capacity fires because busy_seconds is a
#    small fraction of the observation window
out.sort(key=lambda r: r["ts"])
for r in out:
    print(json.dumps(r))
