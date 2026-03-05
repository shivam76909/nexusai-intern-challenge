"""
Task 2 — Database Schema
PostgreSQL schema for call_records table + Python repository class + analytics query.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

# Use either asyncpg or psycopg3 — here we default to asyncpg.
# If you prefer psycopg3, swap the import and the pool/connection API.
try:
    import asyncpg
    _BACKEND = "asyncpg"
except ImportError:
    asyncpg = None  # type: ignore
    _BACKEND = None

logger = logging.getLogger(__name__)

# ────────────────────────────────────────────────────────────────────────────────
# DDL — Run once to create the table
# ────────────────────────────────────────────────────────────────────────────────

CREATE_TABLE_SQL = """
-- ============================================================
--  call_records — stores every customer interaction
-- ============================================================
CREATE TABLE IF NOT EXISTS call_records (
    id               BIGSERIAL        PRIMARY KEY,

    -- Who contacted us and how
    customer_phone   VARCHAR(20)      NOT NULL,
    channel          VARCHAR(20)      NOT NULL
                         CHECK (channel IN ('voice', 'whatsapp', 'chat')),

    -- Conversation content
    transcript       TEXT             NOT NULL,
    ai_response      TEXT             NOT NULL,

    -- Resolution
    outcome          VARCHAR(20)      NOT NULL
                         CHECK (outcome IN ('resolved', 'escalated', 'failed')),

    -- Model quality signals
    confidence_score NUMERIC(4, 3)   NOT NULL
                         CHECK (confidence_score BETWEEN 0 AND 1),
                         -- Stored as e.g. 0.923; NUMERIC avoids float rounding

    -- Post-call survey (nullable — collected asynchronously)
    csat_score       SMALLINT
                         CHECK (csat_score BETWEEN 1 AND 5),

    -- Timing
    timestamp        TIMESTAMPTZ      NOT NULL DEFAULT now(),
    duration_seconds INTEGER          NOT NULL CHECK (duration_seconds >= 0),

    -- Detected intent for analytics
    intent           VARCHAR(100)
);

-- ── Index 1: phone + timestamp ─────────────────────────────────────────────────
-- WHY: The most common query is "show me the recent history for this customer."
--      A compound index on (customer_phone, timestamp DESC) lets Postgres satisfy
--      that query with an index scan only, touching zero table rows it doesn't need.
CREATE INDEX IF NOT EXISTS idx_call_records_phone_ts
    ON call_records (customer_phone, timestamp DESC);

-- ── Index 2: timestamp (descending) ───────────────────────────────────────────
-- WHY: Analytics and dashboards routinely filter by time window (last 7 days, last
--      month). A dedicated timestamp index avoids a full-table scan for those
--      queries, which become expensive once the table grows to millions of rows.
CREATE INDEX IF NOT EXISTS idx_call_records_timestamp
    ON call_records (timestamp DESC);

-- ── Index 3: intent + outcome ─────────────────────────────────────────────────
-- WHY: The "lowest resolution rate by intent" analytics query (see below) groups
--      by intent and filters on outcome. This partial composite index makes that
--      GROUP BY + COUNT dramatically faster, especially because 'resolved' rows
--      are a minority and Postgres can use the index to avoid scanning everything.
CREATE INDEX IF NOT EXISTS idx_call_records_intent_outcome
    ON call_records (intent, outcome);
"""


# ────────────────────────────────────────────────────────────────────────────────
# Repository
# ────────────────────────────────────────────────────────────────────────────────

class CallRecordRepository:
    """
    Async repository for call_records.

    Usage:
        repo = CallRecordRepository(dsn="postgresql://user:pass@host/db")
        await repo.connect()
        await repo.save({...})
        rows = await repo.get_recent("+14151234567", limit=5)
        await repo.close()
    """

    def __init__(self, dsn: str):
        self._dsn = dsn
        self._pool: Optional[Any] = None   # asyncpg.Pool

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def connect(self) -> None:
        """Create connection pool."""
        if _BACKEND != "asyncpg":
            raise RuntimeError("asyncpg is not installed. pip install asyncpg")
        self._pool = await asyncpg.create_pool(self._dsn, min_size=2, max_size=10)
        logger.info("CallRecordRepository: pool connected (%s)", self._dsn)

    async def close(self) -> None:
        """Gracefully close the pool."""
        if self._pool:
            await self._pool.close()
            self._pool = None

    # ── Write ──────────────────────────────────────────────────────────────────

    async def save(self, call_data: dict) -> int:
        """
        Insert a new call record. Returns the new row id.

        Expected keys in call_data:
            customer_phone, channel, transcript, ai_response,
            outcome, confidence_score, duration_seconds,
            csat_score (optional), intent (optional), timestamp (optional)
        """
        if not self._pool:
            raise RuntimeError("Repository not connected. Call await repo.connect() first.")

        # Parameterised query — NEVER use f-strings / % formatting with user data.
        query = """
            INSERT INTO call_records (
                customer_phone, channel, transcript, ai_response,
                outcome, confidence_score, csat_score,
                timestamp, duration_seconds, intent
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            RETURNING id
        """
        row_id = await self._pool.fetchval(
            query,
            call_data["customer_phone"],
            call_data["channel"],
            call_data["transcript"],
            call_data["ai_response"],
            call_data["outcome"],
            float(call_data["confidence_score"]),
            call_data.get("csat_score"),          # nullable
            call_data.get("timestamp", datetime.now(timezone.utc)),
            int(call_data["duration_seconds"]),
            call_data.get("intent"),              # nullable
        )
        logger.debug("Saved call_record id=%s for phone=%s", row_id, call_data["customer_phone"])
        return row_id

    # ── Read ───────────────────────────────────────────────────────────────────

    async def get_recent(self, phone: str, limit: int = 5) -> list[dict]:
        """
        Return the most recent `limit` call records for a given phone number,
        ordered newest-first.
        """
        if not self._pool:
            raise RuntimeError("Repository not connected.")

        # Parameterised — $1 and $2 prevent SQL injection.
        query = """
            SELECT
                id, customer_phone, channel, transcript, ai_response,
                outcome, confidence_score, csat_score,
                timestamp, duration_seconds, intent
            FROM call_records
            WHERE customer_phone = $1
            ORDER BY timestamp DESC
            LIMIT $2
        """
        rows = await self._pool.fetch(query, phone, limit)
        return [dict(r) for r in rows]


# ────────────────────────────────────────────────────────────────────────────────
# Analytics query — top 5 intents with lowest resolution rate (last 7 days)
# ────────────────────────────────────────────────────────────────────────────────

LOWEST_RESOLUTION_SQL = """
    SELECT
        intent,
        COUNT(*)                                                          AS total_interactions,
        SUM(CASE WHEN outcome = 'resolved' THEN 1 ELSE 0 END)            AS resolved_count,
        ROUND(
            100.0 * SUM(CASE WHEN outcome = 'resolved' THEN 1 ELSE 0 END)
            / NULLIF(COUNT(*), 0),
            2
        )                                                                 AS resolution_rate_pct,
        ROUND(AVG(csat_score), 2)                                         AS avg_csat
    FROM call_records
    WHERE
        timestamp >= NOW() - INTERVAL '7 days'
        AND intent IS NOT NULL          -- ignore unclassified interactions
    GROUP BY intent
    HAVING COUNT(*) >= 5               -- ignore intents with too few samples
    ORDER BY resolution_rate_pct ASC
    LIMIT 5
"""


async def get_lowest_resolution_intents(pool: Any) -> list[dict]:
    """
    Return the 5 intent types with the lowest resolution rate in the last 7 days,
    along with their average CSAT score.

    Args:
        pool: An active asyncpg connection pool.

    Returns:
        List of dicts, e.g.:
        [
          {
            "intent": "billing_dispute",
            "total_interactions": 42,
            "resolved_count": 10,
            "resolution_rate_pct": 23.81,
            "avg_csat": 2.10
          },
          ...
        ]
    """
    rows = await pool.fetch(LOWEST_RESOLUTION_SQL)
    return [dict(r) for r in rows]


# ────────────────────────────────────────────────────────────────────────────────
# Demo / smoke-test (requires a running Postgres instance)
# ────────────────────────────────────────────────────────────────────────────────

async def _demo():
    import os
    dsn = os.getenv("DATABASE_URL", "postgresql://postgres:password@localhost/nexusai")
    repo = CallRecordRepository(dsn=dsn)
    await repo.connect()

    # Save a sample record
    new_id = await repo.save({
        "customer_phone": "+14151234567",
        "channel":        "chat",
        "transcript":     "Why is my bill double this month?",
        "ai_response":    "I can see an unexpected charge — let me pull your account details.",
        "outcome":        "resolved",
        "confidence_score": 0.87,
        "csat_score":     4,
        "duration_seconds": 93,
        "intent":         "billing_query",
    })
    print(f"Saved record id={new_id}")

    # Retrieve recent records
    records = await repo.get_recent("+14151234567", limit=5)
    print(f"Recent records: {records}")

    # Analytics
    intents = await get_lowest_resolution_intents(repo._pool)
    print(f"Lowest resolution intents: {intents}")

    await repo.close()


if __name__ == "__main__":
    asyncio.run(_demo())
