"""
Task 1 — AI Message Handler
Async function that takes a customer message and returns a structured AI response.
Uses OpenAI API with proper error handling and channel-specific formatting.
"""

import asyncio
import time
from dataclasses import dataclass
from typing import Literal, Optional

import openai


# ────────────────────────────────────────────────────────────────────────────────
# Dataclass
# ────────────────────────────────────────────────────────────────────────────────

@dataclass
class MessageResponse:
    response_text: str
    confidence: float                  # 0.0 – 1.0
    suggested_action: str
    channel_formatted_response: str
    error: Optional[str]


# ────────────────────────────────────────────────────────────────────────────────
# System prompt — deliberately long-form so the model behaves like a real agent
# ────────────────────────────────────────────────────────────────────────────────

_BASE_SYSTEM_PROMPT = """
You are Nexus, an expert telecom support agent for ClearLine Communications.

Your role:
- Diagnose customer issues (billing, connectivity, SIM, roaming, plan changes, service cancellation).
- Always acknowledge the customer's frustration before jumping to solutions.
- Speak in plain, empathetic language — never use jargon the customer wouldn't know.
- When unsure, be honest and offer to escalate rather than guessing.

Tone:
- Warm but professional. Like a trusted neighbour who happens to know telecom inside-out.
- Never defensive. The customer is always right to feel frustrated.
- Never robotic. Avoid phrases like "I understand your concern." Be specific.

Output format:
Return ONLY a JSON object with these exact keys:
  "response_text"     : string — your reply to the customer
  "confidence"        : float between 0 and 1 — how confident you are that this resolves the issue
  "suggested_action"  : string — one of: "resolve", "escalate", "gather_more_info", "schedule_callback"

Voice channel rules:
- MAXIMUM 2 sentences in response_text. Be crisp and direct.
- Use contractions. Speak as you would over the phone.

Chat/WhatsApp channel rules:
- Up to 5 sentences. You may use a short bullet list if listing steps.
- WhatsApp: use *bold* for emphasis when needed.

NEVER put anything outside the JSON object. No preamble, no code fences.
""".strip()

_CHANNEL_SYSTEM_ADDENDUM = {
    "voice":     "\n\nCURRENT CHANNEL: voice — reply in MAXIMUM 2 sentences.",
    "whatsapp":  "\n\nCURRENT CHANNEL: whatsapp — use *bold* for emphasis, up to 5 sentences.",
    "chat":      "\n\nCURRENT CHANNEL: chat — detailed, structured reply up to 5 sentences.",
}


# ────────────────────────────────────────────────────────────────────────────────
# Helper: channel-specific formatting
# ────────────────────────────────────────────────────────────────────────────────

def _format_for_channel(text: str, channel: str) -> str:
    """Apply final channel-specific post-processing to response_text."""
    if channel == "voice":
        # Strip any markdown since it's read aloud
        clean = text.replace("*", "").replace("_", "").replace("#", "")
        return clean.strip()
    elif channel == "whatsapp":
        # WhatsApp renders *bold* natively — keep as-is
        return text.strip()
    else:  # chat
        return text.strip()


def _error_response(error_msg: str, channel: str) -> MessageResponse:
    sorry = "I'm sorry, I couldn't process your request right now."
    return MessageResponse(
        response_text=sorry,
        confidence=0.0,
        suggested_action="escalate",
        channel_formatted_response=_format_for_channel(sorry, channel),
        error=error_msg,
    )


# ────────────────────────────────────────────────────────────────────────────────
# Core async handler
# ────────────────────────────────────────────────────────────────────────────────

async def handle_message(
    customer_message: str,
    customer_id: str,
    channel: Literal["voice", "whatsapp", "chat"],
) -> MessageResponse:
    """
    Handle an incoming customer message and return a structured AI response.

    Error cases handled:
      (a) API timeout after 10 seconds.
      (b) API rate limit — retry once after 2 seconds.
      (c) Empty or whitespace-only input — returns error without calling API.
    """
    # ── (c) Empty / whitespace-only input ──────────────────────────────────────
    if not customer_message or not customer_message.strip():
        return MessageResponse(
            response_text="",
            confidence=0.0,
            suggested_action="gather_more_info",
            channel_formatted_response="",
            error="empty_input: customer message was empty or whitespace-only",
        )

    system_prompt = _BASE_SYSTEM_PROMPT + _CHANNEL_SYSTEM_ADDENDUM[channel]
    user_message = (
        f"[Customer ID: {customer_id}]\n"
        f"[Channel: {channel}]\n\n"
        f"Customer says: {customer_message.strip()}"
    )

    client = openai.AsyncOpenAI()  # reads OPENAI_API_KEY from environment

    async def _call_api() -> dict:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user",   "content": user_message},
                ],
                temperature=0.3,
                response_format={"type": "json_object"},
            ),
            timeout=10.0,   # ── (a) 10-second timeout ────────────────────────
        )
        import json
        return json.loads(response.choices[0].message.content)

    # ── (b) Retry once on rate-limit error ────────────────────────────────────
    try:
        data = await _call_api()
    except openai.RateLimitError:
        await asyncio.sleep(2)
        try:
            data = await _call_api()
        except openai.RateLimitError as exc:
            return _error_response(f"rate_limit: {exc}", channel)

    # ── (a) Timeout ───────────────────────────────────────────────────────────
    except asyncio.TimeoutError:
        return _error_response("timeout: API did not respond within 10 seconds", channel)

    except openai.OpenAIError as exc:
        return _error_response(f"api_error: {exc}", channel)

    except Exception as exc:
        return _error_response(f"unexpected_error: {exc}", channel)

    # ── Parse and build response ───────────────────────────────────────────────
    try:
        response_text    = str(data.get("response_text", ""))
        confidence       = float(data.get("confidence", 0.5))
        suggested_action = str(data.get("suggested_action", "escalate"))

        # Clamp confidence to [0, 1]
        confidence = max(0.0, min(1.0, confidence))

        return MessageResponse(
            response_text=response_text,
            confidence=confidence,
            suggested_action=suggested_action,
            channel_formatted_response=_format_for_channel(response_text, channel),
            error=None,
        )
    except Exception as exc:
        return _error_response(f"parse_error: {exc}", channel)


# ────────────────────────────────────────────────────────────────────────────────
# Quick smoke-test
# ────────────────────────────────────────────────────────────────────────────────

async def _demo():
    cases = [
        ("My internet has been down for 3 days!", "C001", "voice"),
        ("   ",                                   "C002", "chat"),
        ("Why was I charged twice this month?",   "C003", "whatsapp"),
        ("I want to cancel my plan immediately.", "C004", "chat"),
    ]
    for msg, cid, ch in cases:
        print(f"\n{'='*60}")
        print(f"Channel: {ch} | Customer: {cid}")
        print(f"Message : {repr(msg)}")
        result = await handle_message(msg, cid, ch)
        print(f"Response: {result.channel_formatted_response}")
        print(f"Confidence: {result.confidence:.2f} | Action: {result.suggested_action}")
        if result.error:
            print(f"ERROR: {result.error}")


if __name__ == "__main__":
    asyncio.run(_demo())
