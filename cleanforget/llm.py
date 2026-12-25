"""The language model, pluggable and optional. It only ever sees tokenised text.

Default: deterministic and offline. Set CF_LLM_URL (an OpenAI-compatible chat completions URL),
CF_LLM_API_KEY and CF_LLM_MODEL to use a real one. No other credential is ever read.
"""

import os
import re

import httpx

from .pii import TOKEN


class OfflineLLM:
    name = "offline"

    def lesson(self, notes: list[str]) -> str:
        """An aggregate with no subject in it: the most common campaign signals."""
        signals = ("morning", "evening", "discount", "premium", "whatsapp", "email", "festival", "renewal")
        text = " ".join(TOKEN.sub(" ", n) for n in notes).lower()
        top = sorted((s for s in signals if s in text), key=lambda s: (-text.count(s), s))[:3]
        return "Campaign learning: customers in this segment respond to " + ", ".join(top or ["relevance"]) + "."

    def rewrite(self, lesson: str, subject: str) -> str:
        """Drop the sentences that are about the subject."""
        return " ".join(s for s in re.split(r"(?<=[.!?])\s+", lesson) if subject not in s).strip()


class HttpLLM(OfflineLLM):
    name = "http"

    def __init__(self, url: str, key: str, model: str):
        self.url, self.key, self.model = url, key, model

    def _ask(self, prompt: str) -> str:
        response = httpx.post(
            self.url,
            headers={"Authorization": f"Bearer {self.key}"},
            json={"model": self.model, "messages": [{"role": "user", "content": prompt}], "temperature": 0},
            timeout=60,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()

    def lesson(self, notes):
        return self._ask(
            "Write one sentence of campaign learning from these notes. Mention no person, token or detail "
            "that fits only one customer.\n" + "\n".join(TOKEN.sub("a customer", n) for n in notes)
        )

    def rewrite(self, lesson, subject):
        return self._ask(f"Remove everything about {subject} from this text, add nothing:\n{lesson}")


def from_env() -> OfflineLLM:
    url, key = os.environ.get("CF_LLM_URL"), os.environ.get("CF_LLM_API_KEY")
    if url and key:
        return HttpLLM(url, key, os.environ.get("CF_LLM_MODEL", "gpt-4o-mini"))
    return OfflineLLM()
