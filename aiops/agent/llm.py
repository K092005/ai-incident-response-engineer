"""P6.1 LLM client (Claude via the official Anthropic SDK).

One non-streaming Messages API call per investigation with a JSON-schema
structured output: {explanation, action_id (enum = the allowlist), target,
steps, cited_evidence}. The model gets ONLY the grounded context (RCA result,
evidence bundle with ids, retrieved runbooks / past incidents) and is told to
cite evidence ids and separate observation from inference.

Server-side refusal fallback is enabled (`fallbacks: "default"`). Any failure
- no credentials, network, refusal, invalid output - returns None and the
caller uses the deterministic template explainer instead.
"""
from __future__ import annotations

import json
import logging

from aiops import config
from aiops.agent.actions import ACTIONS

log = logging.getLogger(__name__)

SYSTEM = """You are an incident-response assistant for site-reliability engineers.
You are given the output of a deterministic root-cause-analysis engine (ranked
candidate services with scores and reason codes), an evidence bundle where every
item has an id (E1, E2, ...), and retrieved runbooks / similar past incidents.

Write for an on-call engineer:
- Explain which service most likely caused the incident and why, citing evidence
  ids in square brackets, e.g. [E1][E3]. Only use facts present in the evidence
  or the retrieved documents; never invent metrics, services, values or times.
- Clearly separate what was observed from what you infer. If the RCA status is
  "ambiguous" or "insufficient_evidence", say so and do not overstate certainty.
- Mention how the problem propagated (causal path) when it is given.
- Recommend exactly one action from the allowed list for the most likely root
  cause, with 2-5 concrete steps taken from the retrieved runbook. Prefer the
  least risky action that addresses the cause. The engineer must approve it.
Keep the explanation under 220 words."""

SCHEMA = {
    "type": "object",
    "properties": {
        "explanation": {"type": "string"},
        "action_id": {"type": "string", "enum": sorted(ACTIONS)},
        "target": {"type": "string"},
        "steps": {"type": "array", "items": {"type": "string"}},
        "cited_evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["explanation", "action_id", "target", "steps", "cited_evidence"],
    "additionalProperties": False,
}

_unavailable_reason: str | None = None


def credentials_present() -> bool:
    """API key, auth token, or an `ant auth login` profile on disk."""
    import os
    from pathlib import Path
    if any(os.environ.get(v) for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def available() -> bool:
    return not config.LLM_DISABLED and _unavailable_reason is None and credentials_present()


def model_name() -> str:
    return config.LLM_MODEL


def investigate(context: dict) -> dict | None:
    """Returns the parsed structured answer, or None (caller falls back)."""
    global _unavailable_reason
    if not available():
        return None
    try:
        import anthropic
    except ImportError:
        _unavailable_reason = "anthropic SDK not installed"
        return None
    try:
        client = anthropic.Anthropic(timeout=90.0, max_retries=2)
        response = client.beta.messages.create(
            model=config.LLM_MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": json.dumps(context, indent=1, default=str)}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        _unavailable_reason = "no valid Anthropic credentials"
        log.warning("LLM disabled: %s", _unavailable_reason)
        return None
    except anthropic.APIConnectionError as e:
        log.warning("LLM connection error: %s", e)
        return None
    except anthropic.APIStatusError as e:
        log.warning("LLM API error %s: %s", e.status_code, e.message)
        return None
    except Exception as e:  # missing credentials raise before any request
        _unavailable_reason = f"{type(e).__name__}: {e}"
        log.warning("LLM disabled: %s", _unavailable_reason)
        return None

    if response.stop_reason == "refusal":
        log.warning("LLM refused the request")
        return None
    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        return None
    try:
        out = json.loads(text)
    except json.JSONDecodeError:
        return None
    out["_model"] = response.model
    return out
