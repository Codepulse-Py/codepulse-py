"""The fine-tuned model, over the OpenAI API: label probabilities (#23) and a question (#24).

As in training and evaluation (docs/finetune_v2.md), the confidence of a label is the probability of
its tokens after ``label:``, renormalised over the eight labels. The server reads the prompt with
each label appended and returns the log-probability of every token (``echo``).
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request

from annotation.codebook import LABELS

MAX_TOKENS = 4096  # as in training: a longer prompt keeps its end


class LlmError(Exception):
    pass


def chat_prompt(messages: list[dict]) -> str:
    """Qwen3.5's chat template with thinking off, up to where the label goes."""
    turns = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages)
    return f"{turns}<|im_start|>assistant\n<think>\n\n</think>\n\nlabel:"


def label_logprob(label: str, tokens: list[str], logprobs: list[float | None]) -> float:
    """Sum over the label's tokens: the last ones, before the one generated token."""
    text, total, i = "", 0.0, len(tokens) - 2
    while i >= 0 and len(text) < len(label) + 1:
        text = tokens[i] + text
        total += logprobs[i] if logprobs[i] is not None else -math.inf
        i -= 1
    if text != f" {label}":
        raise LlmError(f"the server's tokens do not end with the label {label!r}")
    return total


def softmax(scores: list[float]) -> list[float]:
    top = max(scores)
    exp = [math.exp(s - top) for s in scores]
    return [e / sum(exp) for e in exp]


class Llm:
    def __init__(self, url: str, model: str, timeout: float = 30, key: str = ""):
        self.url, self.model, self.timeout = url.rstrip("/"), model, timeout
        self.headers = {"Content-Type": "application/json", "User-Agent": "codepulse-worker"}
        if key:
            self.headers["Authorization"] = f"Bearer {key}"

    def label_probs(self, messages: list[dict]) -> dict[str, float]:
        prompt = chat_prompt(messages)
        body = {
            "model": self.model,
            "prompt": [f"{prompt} {label}" for label in LABELS],
            "max_tokens": 1,
            "temperature": 0,
            "logprobs": 1,
            "echo": True,
            "truncate_prompt_tokens": MAX_TOKENS,
        }
        try:
            choices = sorted(self._post("completions", body), key=lambda c: c["index"])
            scores = [
                label_logprob(label, c["logprobs"]["tokens"], c["logprobs"]["token_logprobs"])
                for label, c in zip(LABELS, choices, strict=True)
            ]
        except (OSError, ValueError, KeyError, TypeError) as e:
            # Not the message: it could hold a part of the prompt, which is the student's code.
            raise LlmError(type(e).__name__) from e
        return dict(zip(LABELS, softmax(scores), strict=True))

    def ask(self, messages: list[dict], max_tokens: int = 80) -> str:
        """A short answer in words."""
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},  # it would use up the tokens
            "temperature": 0,
        }
        try:
            return str(self._post("chat/completions", body)[0]["message"]["content"])
        except (OSError, ValueError, LookupError, TypeError) as e:
            raise LlmError(type(e).__name__) from e

    def _post(self, path: str, body: dict) -> list[dict]:
        request = urllib.request.Request(
            f"{self.url}/{path}",
            data=json.dumps(body).encode(),
            headers=self.headers,
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as r:
            return json.load(r)["choices"]
