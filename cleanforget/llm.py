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

    def select(self, question: str, notes: list[str]) -> list[int]:
        """Which notes the campaign should use."""
        return list(range(len(notes)))

    def draft(self, brand: list[str], notes: list[str]) -> str:
        return "Campaign draft\n" + "\n".join(brand + notes)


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

    def select(self, question, notes):
        numbered = "\n".join(f"{i}. {n}" for i, n in enumerate(notes))
        reply = self._ask(
            "Which numbered notes help answer the campaign question? Reply with the numbers only, separated "
            f"by commas.\nQuestion: {question}\n{numbered}"
        )
        return sorted({int(n) for n in re.findall(r"\d+", reply) if int(n) < len(notes)})

    def draft(self, brand, notes):
        return self._ask(
            "Write a short campaign message in the brand voice from these customer notes. Keep any "
            "[bracketed] tokens exactly as they are and add no names, numbers or addresses.\n"
            "Brand voice: " + " ".join(brand) + "\nNotes:\n" + "\n".join(notes)
        )


def from_env() -> OfflineLLM:
    url, key = os.environ.get("CF_LLM_URL"), os.environ.get("CF_LLM_API_KEY")
    if url and key:
        return HttpLLM(url, key, os.environ.get("CF_LLM_MODEL", "gpt-4o-mini"))
    return OfflineLLM()
