"""
Task 4 — Escalation Decision Engine

should_escalate() applies six explicit business rules in priority order
and returns (bool, str) — (escalate?, reason).
"""

from dataclasses import dataclass, field
from typing import Optional


# ────────────────────────────────────────────────────────────────────────────────
# Re-use the CustomerContext from Task 3
# (copied here so task4/ is self-contained for pytest)
# ────────────────────────────────────────────────────────────────────────────────

@dataclass
class CustomerContext:
    crm_data:       Optional[dict]
    billing_data:   Optional[dict]
    ticket_history: Optional[dict]
    data_complete:  bool
    fetch_time_ms:  float


# ────────────────────────────────────────────────────────────────────────────────
# Engine
# ────────────────────────────────────────────────────────────────────────────────

def should_escalate(
    context:          CustomerContext,
    confidence_score: float,
    sentiment_score:  float,    # –1 (very negative) to +1 (very positive)
    intent:           str,
) -> tuple[bool, str]:
    """
    Decide whether to escalate a customer interaction to a human agent.

    Rules are evaluated in explicit priority order (highest to lowest).
    When multiple rules fire, the HIGHEST-PRIORITY rule's reason is returned
    so the human agent immediately knows the most urgent concern.

    Priority order (1 = highest):
        4 > 2 > 5 > 3 > 1 > 6

    Rationale:
        • Service cancellation (Rule 4) is an irreversible business event —
          always escalate, no exception.
        • Extreme anger (Rule 2) risks the customer leaving before being helped.
        • VIP + overdue billing (Rule 5) combines financial and relationship risk.
        • Repeat complaint (Rule 3) signals a systemic failure the AI cannot fix.
        • Low confidence (Rule 1) means the AI is likely to give wrong advice.
        • Incomplete data + moderate confidence (Rule 6) is the least urgent.

    Returns:
        (True, reason_string)  if escalation is warranted
        (False, "no_escalation") otherwise
    """

    # ── Rule 4 (HIGHEST): Service cancellation always escalates ───────────────
    if intent == "service_cancellation":
        return True, "service_cancellation"

    # ── Rule 2: Angry customer ────────────────────────────────────────────────
    if sentiment_score < -0.6:
        return True, "angry_customer"

    # ── Rule 5: VIP with overdue billing ─────────────────────────────────────
    is_vip    = bool((context.crm_data     or {}).get("is_vip",    False))
    is_overdue = bool((context.billing_data or {}).get("is_overdue", False))
    if is_vip and is_overdue:
        return True, "vip_overdue_billing"

    # ── Rule 3: Same intent ≥ 3 times in ticket history ──────────────────────
    complaints = (context.ticket_history or {}).get("last_5_complaints", [])
    matching_intent_count = sum(1 for c in complaints if c.get("intent") == intent)
    if matching_intent_count >= 3:
        return True, "repeat_complaint"

    # ── Rule 1: Low AI confidence ─────────────────────────────────────────────
    if confidence_score < 0.65:
        return True, "low_confidence"

    # ── Rule 6: Incomplete data AND confidence < 0.80 ────────────────────────
    if not context.data_complete and confidence_score < 0.80:
        return True, "incomplete_data_low_confidence"

    # ── No rules fired ────────────────────────────────────────────────────────
    return False, "no_escalation"
