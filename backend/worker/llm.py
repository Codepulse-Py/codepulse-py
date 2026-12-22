"""Label probabilities from the fine-tuned model, over the OpenAI completions API (#23).

As in training and evaluation (docs/finetune.md), the confidence of a label is the probability of
its tokens after ``label:``, renormalised over the eight labels. The server reads the prompt with
each label appended and returns the log-probability of every token (``echo``).
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request

from annotation.codebook import LABELS

MAX_TOKENS = 2048  # as in training: a longer prompt keeps its end


class LlmError(Exception):
    pass


def chat_prompt(messages: list[dict]) -> str:
    """Qwen2.5's chat template, up to where the label goes."""
    turns = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages)
    return f"{turns}<|im_start|>assistant\nlabel:"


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
    def __init__(self, url: str, model: str, timeout: float = 30):
        self.url, self.model, self.timeout = url.rstrip("/"), model, timeout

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
        request = urllib.request.Request(
            f"{self.url}/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as r:
                choices = sorted(json.load(r)["choices"], key=lambda c: c["index"])
            scores = [
                label_logprob(label, c["logprobs"]["tokens"], c["logprobs"]["token_logprobs"])
                for label, c in zip(LABELS, choices, strict=True)
            ]
        except (OSError, ValueError, KeyError, TypeError) as e:
            # Not the message: it could hold a part of the prompt, which is the student's code.
            raise LlmError(type(e).__name__) from e
        return dict(zip(LABELS, softmax(scores), strict=True))
