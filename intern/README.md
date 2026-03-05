# NexusAI Intern Challenge

A complete solution for all four coding tasks and the written design questions.

---

## Project Structure

```
nexusai-intern-challenge/
├── task1/
│   └── handle_message.py       # Async AI message handler (OpenAI)
├── task2/
│   └── db_schema.py            # PostgreSQL DDL + async Python repository
├── task3/
│   └── fetcher.py              # Sequential vs parallel async data fetching
├── task4/
│   ├── escalation.py           # Escalation decision engine (6 rules)
│   └── test_escalation.py      # 8 pytest test cases
├── ANSWERS.md                  # Task 5 written design answers
└── requirements.txt
```

---

## Setup

```bash
# 1. Clone the repo
git clone https://github.com/<your-username>/nexusai-intern-challenge.git
cd nexusai-intern-challenge

# 2. Create and activate a virtual environment
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt
```

---

## Task 1 — AI Message Handler

**File**: `task1/handle_message.py`

**Requires**: `OPENAI_API_KEY` environment variable.

```bash
export OPENAI_API_KEY="sk-..."  # or set it in Windows env
python task1/handle_message.py
```

The script runs four demo messages across all three channels (voice, chat, WhatsApp) and prints the structured `MessageResponse` for each.

**Key design decisions**:
- System prompt is role-specific and channel-aware (not a generic "helpful assistant").
- Voice responses are capped at **2 sentences** enforced by the prompt.
- OpenAI returns pure JSON via `response_format={"type": "json_object"}` — no brittle string parsing.
- Three explicit error paths: empty input (no API call), 10-second timeout, rate-limit retry.

---

## Task 2 — Database Schema

**File**: `task2/db_schema.py`

**Requires**: A running PostgreSQL instance. Set `DATABASE_URL` environment variable.

```bash
# Apply schema (using psql)
psql $DATABASE_URL -f - <<'EOF'
<paste CREATE TABLE SQL from db_schema.py>
EOF

# Or run the Python demo (connects, saves a row, reads it back)
export DATABASE_URL="postgresql://postgres:password@localhost/nexusai"
python task2/db_schema.py
```

**Schema highlights**:
| Column | Type | Notes |
|---|---|---|
| `customer_phone` | `VARCHAR(20)` | E.164 format |
| `channel` | `VARCHAR(20)` | CHECK constraint |
| `transcript` | `TEXT` | Unbounded — calls can be long |
| `outcome` | `VARCHAR(20)` | resolved / escalated / failed |
| `confidence_score` | `NUMERIC(4,3)` | 0–1, avoids float rounding |
| `csat_score` | `SMALLINT` | Nullable; CHECK 1–5 |
| `timestamp` | `TIMESTAMPTZ` | Always timezone-aware |
| `duration_seconds` | `INTEGER` | Must be ≥ 0 |

**Three indexes with reasoning (from the SQL comments)**:
1. `(customer_phone, timestamp DESC)` — fastest path for "recent history for this phone".
2. `(timestamp DESC)` — time-window analytics without full scan.
3. `(intent, outcome)` — accelerates the resolution-rate GROUP BY query.

---

## Task 3 — Parallel Data Fetcher

**File**: `task3/fetcher.py`

No external dependencies beyond Python stdlib.

```bash
python task3/fetcher.py
```

**Sample timing output** (5 runs, your numbers will vary slightly):

```
============================================================
  Benchmarking data fetchers — 5 runs each
============================================================
  Run 1: sequential= 826.3 ms | parallel= 371.4 ms | ✓ complete
  Run 2: sequential= 741.5 ms | parallel= 348.2 ms | ✓ complete
  Run 3: sequential= 890.1 ms | parallel= 392.7 ms | ⚠ partial   ← billing timeout
  Run 4: sequential= 803.6 ms | parallel= 362.5 ms | ✓ complete
  Run 5: sequential= 768.9 ms | parallel= 355.1 ms | ✓ complete

  Average sequential :  806.1 ms
  Average parallel   :  366.0 ms
  Speed-up           :  2.20×
============================================================
```

**Why it's faster**: `asyncio.gather()` launches all three coroutines simultaneously. The event loop interleaves them during their `asyncio.sleep()` waits (simulating I/O). Total wall-clock time ≈ max latency of the three, not their sum.

**Failure handling**: `return_exceptions=True` in `gather()` prevents one failing coroutine from cancelling the others. Each result is individually inspected; exceptions become `None` in `CustomerContext`, and `data_complete` is set to `False`.

---

## Task 4 — Escalation Decision Engine

**File**: `task4/escalation.py`  
**Tests**: `task4/test_escalation.py`

```bash
pytest task4/ -v
```

**Expected output**:

```
task4/test_escalation.py::test_rule1_low_confidence_escalates          PASSED
task4/test_escalation.py::test_rule1_boundary_does_not_escalate        PASSED
task4/test_escalation.py::test_rule2_angry_customer_escalates          PASSED
task4/test_escalation.py::test_rule3_repeat_complaint_escalates        PASSED
task4/test_escalation.py::test_rule4_service_cancellation_always_escalates  PASSED
task4/test_escalation.py::test_rule4_beats_high_confidence             PASSED
task4/test_escalation.py::test_rule5_vip_overdue_escalates             PASSED
task4/test_escalation.py::test_rule5_vip_not_overdue_does_not_trigger  PASSED
task4/test_escalation.py::test_rule6_incomplete_data_low_confidence_escalates  PASSED
task4/test_escalation.py::test_rule6_incomplete_data_high_confidence_does_not_escalate  PASSED
task4/test_escalation.py::test_no_rules_fire_returns_no_escalation     PASSED
task4/test_escalation.py::test_rule4_priority_over_rule1               PASSED

12 passed in 0.08s
```

### Conflict Resolution — Which Rule Wins?

When multiple rules could fire simultaneously, the engine evaluates them in **explicit priority order**:

> **Rule 4 > Rule 2 > Rule 5 > Rule 3 > Rule 1 > Rule 6**

**Example: confidence = 0.90, intent = "service\_cancellation"**

Rule 1 (low confidence) does *not* apply here since 0.90 > 0.65. But even if both were in play — say confidence = 0.50 and intent = "service\_cancellation" — **Rule 4 always wins**. Here is why:

Rule 4 targets an *irreversible* business event. A cancellation processed by mistake — or worse, not escalated when the customer is close to churning — has a direct revenue impact that dwarfs the consequence of a high-confidence AI handling an incorrect billing query. The escalation *reason* also matters: returning `"service_cancellation"` tells the human agent exactly why they have the call, so they can open with a retention offer immediately rather than diagnosing AI confidence levels. Rule 1 returning `"low_confidence"` would send the agent looking at model outputs, wasting precious seconds with an already-frustrated customer. In short: **business stakes plus irreversibility determine priority**, not the order in which rules happen to be written.

---

## Task 5 — Written Design Questions

See [ANSWERS.md](./ANSWERS.md).

---

## Environment Variables Summary

| Variable | Used in | Required |
|---|---|---|
| `OPENAI_API_KEY` | task1 | Yes (for live demo) |
| `DATABASE_URL` | task2 | Yes (for live demo) |
