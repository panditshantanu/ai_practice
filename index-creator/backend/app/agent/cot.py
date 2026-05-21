"""Chain-of-thought (visible reasoning) delimiters for the index agent.

The model is instructed to wrap step-by-step thinking in these markers so
the UI can show it in the Reasoning tab while the Chat panel stays readable.
"""
from __future__ import annotations

import re

THINKING_START = "<<<THINKING>>>"
THINKING_END = "<<<END_THINKING>>>"


def split_reply_and_thinking(text: str) -> tuple[str, str | None]:
    """Split a raw assistant message into (chat_reply, thinking_or_none).

    If the model used thinking markers, the middle section is the CoT. Any
    text outside the markers (typically after END_THINKING) becomes the
    user-visible reply. If no markers, the whole string is the reply and
    thinking is None.
    """
    s = (text or "").strip()
    if not s:
        return ("", None)
    if THINKING_START in s and THINKING_END in s:
        a = s.find(THINKING_START) + len(THINKING_START)
        b = s.find(THINKING_END)
        thinking = s[a:b].strip() or None
        rest = (s[: s.find(THINKING_START)] + s[b + len(THINKING_END) :]).strip()
        # Prefer explicit reply after the thinking block; if only thinking+empty rest, use rest as main if non-empty
        if not rest and thinking:
            return ("", thinking)  # edge case: only thinking, no user reply
        return (rest or "(see reasoning tab)", thinking)
    return (s, None)
