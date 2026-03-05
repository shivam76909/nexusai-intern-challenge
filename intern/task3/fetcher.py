"""
Task 3 — Parallel Data Fetcher
Demonstrates async parallelism vs sequential fetching for customer data,
including graceful degradation when one source fails.
"""

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


# ────────────────────────────────────────────────────────────────────────────────
# Result dataclass
# ────────────────────────────────────────────────────────────────────────────────

@dataclass
class CustomerContext:
    crm_data:       Optional[dict]   # None if fetch failed
    billing_data:   Optional[dict]   # None if fetch failed
    ticket_history: Optional[dict]   # None if fetch failed
    data_complete:  bool             # False if any source failed
    fetch_time_ms:  float            # Wall-clock ms for the full fetch


# ────────────────────────────────────────────────────────────────────────────────
# Mock data sources
# ────────────────────────────────────────────────────────────────────────────────

async def _fetch_crm(phone: str) -> dict:
    """Simulate CRM lookup: 200–400 ms latency."""
    await asyncio.sleep(random.uniform(0.2, 0.4))
    return {
        "source": "crm",
        "phone": phone,
        "name": "Jordan Rivera",
        "account_status": "active",
        "plan": "Unlimited Pro 5G",
        "account_since": "2021-08-14",
        "is_vip": random.choice([True, False]),
        "preferred_language": "en",
    }


async def _fetch_billing(phone: str) -> dict:
    """
    Simulate billing system lookup: 150–350 ms latency.
    10% chance of raising TimeoutError.
    """
    # 10 % random failure
    if random.random() < 0.10:
        logger.warning("Billing system timeout for phone=%s", phone)
        raise TimeoutError("billing_system: request timed out")

    await asyncio.sleep(random.uniform(0.15, 0.35))
    return {
        "source": "billing",
        "phone": phone,
        "current_balance_usd": round(random.uniform(0, 200), 2),
        "is_overdue": random.choice([False, False, True]),   # 33% overdue
        "last_payment_date": "2024-02-28",
        "next_invoice_date": "2024-03-28",
        "auto_pay_enabled": True,
    }


async def _fetch_ticket_history(phone: str) -> dict:
    """Simulate ticket-history lookup: 100–300 ms latency."""
    await asyncio.sleep(random.uniform(0.1, 0.3))
    intents = ["connectivity_issue", "billing_query", "service_cancellation",
               "roaming_issue", "plan_upgrade", "connectivity_issue"]
    complaints = random.sample(intents, k=min(5, len(intents)))
    return {
        "source": "tickets",
        "phone": phone,
        "total_tickets": random.randint(1, 20),
        "last_5_complaints": [
            {"id": f"T{1000+i}", "intent": complaints[i], "resolved": random.choice([True, False])}
            for i in range(5)
        ],
    }


# ────────────────────────────────────────────────────────────────────────────────
# Sequential fetch — baseline (slow)
# ────────────────────────────────────────────────────────────────────────────────

async def fetch_sequential(phone: str) -> CustomerContext:
    """
    Fetch CRM, billing, and ticket data one after the other.
    Total time ≈ sum of all three latencies.
    """
    t0 = time.perf_counter()

    crm_data = billing_data = ticket_history = None
    data_complete = True

    try:
        crm_data = await _fetch_crm(phone)
    except Exception as exc:
        logger.warning("CRM fetch failed: %s", exc)
        data_complete = False

    try:
        billing_data = await _fetch_billing(phone)
    except Exception as exc:
        logger.warning("Billing fetch failed: %s", exc)
        data_complete = False

    try:
        ticket_history = await _fetch_ticket_history(phone)
    except Exception as exc:
        logger.warning("Ticket history fetch failed: %s", exc)
        data_complete = False

    elapsed_ms = (time.perf_counter() - t0) * 1000
    return CustomerContext(
        crm_data=crm_data,
        billing_data=billing_data,
        ticket_history=ticket_history,
        data_complete=data_complete,
        fetch_time_ms=round(elapsed_ms, 1),
    )


# ────────────────────────────────────────────────────────────────────────────────
# Parallel fetch — production approach
# ────────────────────────────────────────────────────────────────────────────────

async def fetch_parallel(phone: str) -> CustomerContext:
    """
    Fetch CRM, billing, and ticket data concurrently with asyncio.gather().

    Why it's faster:
        All three network calls are in-flight simultaneously.
        Total wall-clock time ≈ max(crm, billing, tickets) instead of their sum.
        For three I/O-bound calls averaging ~250 ms each, that's ~750 ms → ~250 ms.

    Resilience:
        return_exceptions=True means a failure in one coroutine does NOT cancel
        the others. We inspect each result individually and log a warning for any
        exception, returning None for the failed source so callers can decide
        how to degrade gracefully.
    """
    t0 = time.perf_counter()

    results = await asyncio.gather(
        _fetch_crm(phone),
        _fetch_billing(phone),
        _fetch_ticket_history(phone),
        return_exceptions=True,    # <-- critical: don't let one failure kill all
    )

    crm_result, billing_result, ticket_result = results
    data_complete = True

    # Unpack, treating exceptions as None
    crm_data: Optional[dict] = None
    if isinstance(crm_result, Exception):
        logger.warning("CRM fetch failed: %s", crm_result)
        data_complete = False
    else:
        crm_data = crm_result

    billing_data: Optional[dict] = None
    if isinstance(billing_result, Exception):
        logger.warning("Billing fetch failed: %s", billing_result)
        data_complete = False
    else:
        billing_data = billing_result

    ticket_history: Optional[dict] = None
    if isinstance(ticket_result, Exception):
        logger.warning("Ticket history fetch failed: %s", ticket_result)
        data_complete = False
    else:
        ticket_history = ticket_result

    elapsed_ms = (time.perf_counter() - t0) * 1000
    return CustomerContext(
        crm_data=crm_data,
        billing_data=billing_data,
        ticket_history=ticket_history,
        data_complete=data_complete,
        fetch_time_ms=round(elapsed_ms, 1),
    )


# ────────────────────────────────────────────────────────────────────────────────
# Demo / benchmarking entry-point
# ────────────────────────────────────────────────────────────────────────────────

async def benchmark(phone: str = "+14151234567", runs: int = 5) -> None:
    """
    Run both fetch strategies `runs` times and print timing comparison.
    With no failures the parallel version should be ~2-3× faster.
    """
    print(f"\n{'='*60}")
    print(f"  Benchmarking data fetchers — {runs} runs each")
    print(f"{'='*60}")

    seq_times   = []
    par_times   = []

    for i in range(1, runs + 1):
        seq_ctx = await fetch_sequential(phone)
        seq_times.append(seq_ctx.fetch_time_ms)

        par_ctx = await fetch_parallel(phone)
        par_times.append(par_ctx.fetch_time_ms)

        status_par = "✓ complete" if par_ctx.data_complete else "⚠ partial"
        print(
            f"  Run {i}: sequential={seq_ctx.fetch_time_ms:6.1f} ms | "
            f"parallel={par_ctx.fetch_time_ms:6.1f} ms | {status_par}"
        )

    avg_seq = sum(seq_times) / len(seq_times)
    avg_par = sum(par_times) / len(par_times)
    speedup = avg_seq / avg_par if avg_par > 0 else float("inf")

    print(f"\n  Average sequential : {avg_seq:6.1f} ms")
    print(f"  Average parallel   : {avg_par:6.1f} ms")
    print(f"  Speed-up           : {speedup:.2f}×")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    asyncio.run(benchmark())
