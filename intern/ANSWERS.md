# ANSWERS.md — Task 5: Written Design Questions

## Q1 — Partial Transcripts Every 200 ms: Query or Wait?

My approach is a **hybrid debounce strategy**: begin lightweight intent-classification on partial transcripts, but delay database queries until the transcript has been stable for ~400 ms (two consecutive identical tokens at the end of the utterance) or the STT signals end-of-speech.

**Why not query immediately on every 200 ms chunk?**  
A customer saying "I want to che–check my billi–billing" could trigger a new DB query six or seven times within a single sentence. At scale, this multiplies read load and wastes connection-pool slots. Worse, partial phrases frequently don't yet identify the intent precisely — querying "I want to" is meaningless. Premature queries also raise privacy concerns if logs capture half-formed sensitive data.

**Why not wait until completely finished?**  
Fully waiting adds hundreds of milliseconds of perceived latency after the customer stops speaking. For simple, high-confidence intents (e.g., the word "billing" appears by the 400 ms mark), we are wasting a window where we could have prefetched the account record.

**Concrete implementation**: maintain a sliding-window buffer. If the last two partials share the same detected root-intent with confidence ≥ 0.70, fire a prefetch in the background. Present no response yet — just warm the cache. This shaves ~200–350 ms from the final response time while keeping backend load manageable. Prefetches that turn out to be wrong are simply discarded.

---

## Q2 — Auto-adding CSAT ≥ 4 Resolutions to the Knowledge Base: Two Failure Modes

**Failure Mode 1 — Confidence Drift / Feedback Loop**  
Over time, the knowledge base skews toward whatever AI responses customers happen to rate ≥ 4, not toward what is *objectively* correct. A confident but subtly wrong answer ("your router reset in 30 seconds" when it actually takes 90) may receive a 4 if the customer felt heard, not because the advice worked. Six months later, every new AI is trained on confident misinformation. **Prevention**: require CSAT ≥ 4 AND `outcome = 'resolved'` with a 48-hour cool-off (allow the customer to call back and dispute). Additionally, add a human-review queue for any knowledge entry that gets contradicted by a subsequent interaction (same customer, same intent, re-opens within 3 days).

**Failure Mode 2 — Temporal Staleness / Regulatory Drift**  
Resolutions that were accurate in September (e.g., "roaming in EU is free on your plan") may violate a new policy by March. The knowledge base silently accumulates outdated entries that continue to score CSAT ≥ 4 from customers who haven't yet discovered the change. **Prevention**: every knowledge-base entry must carry a `valid_through` date, defaulting to 90 days. A nightly job flags entries that haven't been re-confirmed by a fresh resolution and moves them to a `pending_review` state until an agent or product team re-approves them. Pair this with a policy-update webhook from the CRM so any plan change automatically invalidates affected entries.

---

## Q3 — Step-by-Step: "4 days without internet, called 3 times, want to cancel"

**What the AI does, step by step:**

1. **STT & Sentiment** — end-of-speech fires; sentiment score computed immediately: approximately −0.85 (very negative). Confidence on intent is high: `service_cancellation` + `connectivity_issue` compound intent.

2. **Rule evaluation** — `should_escalate()` is called. Rule 4 fires instantly (`intent == 'service_cancellation'`) before any other check. Escalation decision: **True, "service_cancellation"**.

3. **Parallel data fetch** — while escalation routing begins, `fetch_parallel()` retrieves CRM, billing, and ticket history simultaneously (~250 ms). Ticket history confirms 3 recent `connectivity_issue` tickets (Rule 3 would also have fired). CRM shows the customer is on a business plan — elevated priority.

4. **AI response (one-sentence acknowledgment before handoff):**
   > "I can see you've been dealing with this for four days and have already called us three times — I'm so sorry, and I'm connecting you right now to a senior specialist who can resolve this and discuss your account."

   The response is deliberately short — this is a voice channel. No attempt to troubleshoot; that would further frustrate the customer.

5. **Handoff payload to human agent:**
   ```
   ESCALATION REASON : service_cancellation + sentiment −0.85 + 3× repeat complaint
   CUSTOMER          : Jordan Rivera | Business Plan | 3-year tenure | VIP: Yes
   ISSUE             : Connectivity outage — 4 days unresolved (3 prior tickets: T1001, T1002, T1003)
   BILLING           : Current (no arrears)
   RECOMMENDED ACTION: Retention offer (e.g., 1-month credit) + SLA acknowledgement + engineering escalation for the connectivity fault
   ```

The human agent receives full context and can open with an apology and an offer — not a diagnosis loop.

---

## Q4 — The Single Most Important Improvement: Real-Time Sentiment Feedback Loop

**What I'd build**: a lightweight **streaming sentiment monitor** that tracks sentiment trajectory *during* the call — not just at the beginning. Every 10 seconds, the partial transcript is scored. If sentiment is trending downward (e.g., −0.2 → −0.4 → −0.7 over three windows), the system pushes a subtle alert to the on-duty agent monitor ("Customer C001 escalating negatively — standby") even before an escalation threshold is formally crossed.

**How I'd build it**: attach a small transformer-based sentiment model (e.g., `cardiffnlp/twitter-roberta-base-sentiment`) as a sidecar service. Score each 10-second transcript window via an async queue, publish delta signals to a Redis pub/sub channel. The agent dashboard subscribes and renders a live mood graph per active call.

**How I'd measure it**: A/B test two groups of calls for 30 days. Group A: agents only see the end-of-call escalation flag. Group B: agents see the real-time mood graph. Primary metric: **CSAT score** for manually escalated calls. Secondary: **handle time** (does pre-warning reduce the time the human spends recovering a damaged interaction?). Hypothesis: Group B agents who proactively join 60 seconds earlier will see a ≥ 0.3-point better average CSAT on escalated calls.
