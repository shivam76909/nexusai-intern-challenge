"""
Task 4 — Pytest test suite for should_escalate()

Run with:
    pytest task4/ -v

Each test has a docstring explaining what it tests and why it matters.
"""

import pytest
from task4.escalation import CustomerContext, should_escalate


# ────────────────────────────────────────────────────────────────────────────────
# Fixtures — reusable CustomerContext objects
# ────────────────────────────────────────────────────────────────────────────────

def _make_context(
    *,
    is_vip: bool = False,
    is_overdue: bool = False,
    complaints: list | None = None,
    data_complete: bool = True,
) -> CustomerContext:
    """Helper to build a CustomerContext with sensible defaults."""
    if complaints is None:
        complaints = []
    return CustomerContext(
        crm_data={"is_vip": is_vip},
        billing_data={"is_overdue": is_overdue},
        ticket_history={"last_5_complaints": complaints},
        data_complete=data_complete,
        fetch_time_ms=250.0,
    )


NORMAL = _make_context()   # standard, complete context, no special flags


# ────────────────────────────────────────────────────────────────────────────────
# Rule 1 — low confidence
# ────────────────────────────────────────────────────────────────────────────────

def test_rule1_low_confidence_escalates():
    """
    Rule 1: confidence < 0.65 must trigger escalation with reason 'low_confidence'.

    Why it matters: if the AI is uncertain, it risks giving wrong advice that
    damages the customer relationship or violates regulatory obligations.
    Passing a low-confidence response to a human prevents harm.
    """
    escalate, reason = should_escalate(NORMAL, confidence_score=0.64, sentiment_score=0.0, intent="connectivity_issue")
    assert escalate is True
    assert reason == "low_confidence"


def test_rule1_boundary_does_not_escalate():
    """
    Confidence exactly at 0.65 must NOT trigger Rule 1.

    Why it matters: the boundary value is a business decision; being off-by-one
    could over-escalate and add unnecessary cost. Confirm the boundary is inclusive.
    """
    escalate, reason = should_escalate(NORMAL, confidence_score=0.65, sentiment_score=0.0, intent="connectivity_issue")
    # Only Rule 1 is in play here — should not escalate
    assert escalate is False


# ────────────────────────────────────────────────────────────────────────────────
# Rule 2 — angry customer
# ────────────────────────────────────────────────────────────────────────────────

def test_rule2_angry_customer_escalates():
    """
    Rule 2: sentiment < -0.6 must escalate with reason 'angry_customer'.

    Why it matters: extreme negative sentiment signals the customer is at
    immediate churn risk. An AI continuing to respond may worsen the situation;
    a human empathy-first approach is required.
    """
    escalate, reason = should_escalate(NORMAL, confidence_score=0.9, sentiment_score=-0.7, intent="billing_query")
    assert escalate is True
    assert reason == "angry_customer"


# ────────────────────────────────────────────────────────────────────────────────
# Rule 3 — repeat complaint
# ────────────────────────────────────────────────────────────────────────────────

def test_rule3_repeat_complaint_escalates():
    """
    Rule 3: same intent appearing 3+ times in last-5 tickets must escalate.

    Why it matters: a customer who has reported the same issue three or more times
    in recent history has already failed to be resolved by normal channels.
    Another AI attempt is unlikely to succeed; escalation avoids further frustration.
    """
    complaints = [
        {"intent": "connectivity_issue", "resolved": False},
        {"intent": "connectivity_issue", "resolved": False},
        {"intent": "connectivity_issue", "resolved": False},
        {"intent": "billing_query",      "resolved": True},
        {"intent": "roaming_issue",      "resolved": True},
    ]
    ctx = _make_context(complaints=complaints)
    escalate, reason = should_escalate(ctx, confidence_score=0.9, sentiment_score=0.0, intent="connectivity_issue")
    assert escalate is True
    assert reason == "repeat_complaint"


# ────────────────────────────────────────────────────────────────────────────────
# Rule 4 — service cancellation
# ────────────────────────────────────────────────────────────────────────────────

def test_rule4_service_cancellation_always_escalates():
    """
    Rule 4: intent == 'service_cancellation' must ALWAYS escalate, no exceptions.

    Why it matters: cancellation is irreversible once processed. The business needs
    a human to make a retention offer and confirm the customer's intent before
    acting. This rule must defeat even perfect confidence and positive sentiment.
    """
    escalate, reason = should_escalate(NORMAL, confidence_score=0.99, sentiment_score=0.9, intent="service_cancellation")
    assert escalate is True
    assert reason == "service_cancellation"


def test_rule4_beats_high_confidence():
    """
    Sanity-check that Rule 4 overrides even when the AI is very confident.

    Why it matters: a confident AI giving wrong cancellation advice is worse than
    a less confident one. The rule must be unconditional.
    """
    escalate, reason = should_escalate(NORMAL, confidence_score=1.0, sentiment_score=1.0, intent="service_cancellation")
    assert escalate is True
    assert reason == "service_cancellation"


# ────────────────────────────────────────────────────────────────────────────────
# Rule 5 — VIP + overdue billing
# ────────────────────────────────────────────────────────────────────────────────

def test_rule5_vip_overdue_escalates():
    """
    Rule 5: VIP customer with overdue billing must escalate.

    Why it matters: VIP customers generate disproportionate revenue. An overdue
    balance combined with VIP status is a high churn-risk signal. A human agent
    can negotiate a payment plan or offer a loyalty credit.
    """
    ctx = _make_context(is_vip=True, is_overdue=True)
    escalate, reason = should_escalate(ctx, confidence_score=0.9, sentiment_score=0.0, intent="billing_query")
    assert escalate is True
    assert reason == "vip_overdue_billing"


def test_rule5_vip_not_overdue_does_not_trigger():
    """
    Rule 5 must NOT fire if the VIP customer is NOT overdue.

    Why it matters: VIP alone is not a reason to escalate — VIPs should still
    benefit from efficient AI resolution. Only the combination of VIP + overdue
    warrants human intervention.
    """
    ctx = _make_context(is_vip=True, is_overdue=False)
    escalate, reason = should_escalate(ctx, confidence_score=0.9, sentiment_score=0.0, intent="billing_query")
    assert escalate is False


# ────────────────────────────────────────────────────────────────────────────────
# Rule 6 — incomplete data + low confidence
# ────────────────────────────────────────────────────────────────────────────────

def test_rule6_incomplete_data_low_confidence_escalates():
    """
    Rule 6: data_complete=False AND confidence < 0.80 must escalate.

    Why it matters: the AI is making a decision without full customer context.
    An incorrect resolution — e.g., restoring a service that's been suspended
    for non-payment — could have financial or operational consequences.
    """
    ctx = _make_context(data_complete=False)
    escalate, reason = should_escalate(ctx, confidence_score=0.75, sentiment_score=0.0, intent="connectivity_issue")
    assert escalate is True
    assert reason == "incomplete_data_low_confidence"


def test_rule6_incomplete_data_high_confidence_does_not_escalate():
    """
    Rule 6 must NOT fire if confidence >= 0.80, even with incomplete data.

    Why it matters: a highly confident AI response can still be useful even
    when one data source is missing. Over-escalation adds cost and wait time,
    so we only block if confidence is also below 0.80.
    """
    ctx = _make_context(data_complete=False)
    escalate, reason = should_escalate(ctx, confidence_score=0.85, sentiment_score=0.0, intent="connectivity_issue")
    assert escalate is False


# ────────────────────────────────────────────────────────────────────────────────
# Edge case 1 — no rules fire
# ────────────────────────────────────────────────────────────────────────────────

def test_no_rules_fire_returns_no_escalation():
    """
    Edge case: when no rule conditions are met, should_escalate returns False.

    Why it matters: the function must have a clean default path. Noise in this
    branch would cause unnecessary escalations for perfectly normal interactions.
    """
    ctx = _make_context(is_vip=False, is_overdue=False, data_complete=True)
    escalate, reason = should_escalate(ctx, confidence_score=0.90, sentiment_score=0.1, intent="plan_upgrade")
    assert escalate is False
    assert reason == "no_escalation"


# ────────────────────────────────────────────────────────────────────────────────
# Edge case 2 — rule 4 beats rule 1 (conflicting rules)
# ────────────────────────────────────────────────────────────────────────────────

def test_rule4_priority_over_rule1():
    """
    Edge case: when BOTH Rule 4 (service_cancellation) and Rule 1 (low confidence)
    would fire, Rule 4 wins because it is evaluated first in priority order.

    Why it matters: the escalation *reason* drives what the human agent does next.
    If Rule 1 reason 'low_confidence' were returned, the agent might only review
    the AI's certainty — missing that the customer wants to cancel.
    Returning 'service_cancellation' directs the human immediately to retention.
    """
    escalate, reason = should_escalate(NORMAL, confidence_score=0.50, sentiment_score=0.0, intent="service_cancellation")
    assert escalate is True
    assert reason == "service_cancellation"   # not "low_confidence"
