"""The fine-tuned model behind the OpenAI API, for a Colab GPU (#18, docs/serving.md).

    LLM_API_KEY=... python colab_server.py ADAPTER_DIR [PORT]

It loads the model with the code of notebooks/finetune_v2.py, so that it answers as in the
evaluation. It has the two routes that the worker calls, in the form that vLLM gives them:

- ``/v1/completions`` with ``echo``: log-probabilities of the last tokens of each prompt. The
  earlier ones are null, as the scores of a whole prompt take gigabytes. Prompts that differ only
  in the label are read once, as in the evaluation: the first token that differs decides, and the
  rest of a label, which then follows almost surely, counts as certain.
- ``/v1/chat/completions``: the base model without the adapter, which only knows labels.

Every request needs the key. Nothing of a request is logged or stored.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "codepulse-qwen35-9b-v2"
TAIL = 16  # tokens at the end of a prompt that get a score; a label has at most 6
MAX_BODY = 2_000_000


class Engine:
    """One request at a time on the GPU."""

    def __init__(self, tok, model):
        self.tok, self.model, self.lock = tok, model.eval(), threading.Lock()

    def complete(self, prompts: list[str], most: int) -> list[dict]:
        """Each prompt's tokens and their log-probabilities, then one new token."""
        import torch

        rows = [self.tok(p, add_special_tokens=False)["input_ids"] for p in prompts]
        cut = max(0, max(map(len, rows)) - most)  # the same for all, so that they stay comparable
        rows = [r[cut:] for r in rows]
        same = next((i for i, at in enumerate(zip(*rows, strict=False)) if len(set(at)) > 1), 0)
        if same and len({r[same] for r in rows}) == len(rows):
            return self._labels(rows, same)
        with self.lock, torch.no_grad():
            try:
                found = self._tails(rows)
            except torch.OutOfMemoryError:
                found = None
            if found is None:  # outside the except block, which keeps the failed tensors alive
                torch.cuda.empty_cache()
                found = [self._tails([r])[0] for r in rows]
        out = []
        for row, (scores, new) in zip(rows, found, strict=True):
            out.append(
                {
                    "tokens": [self.tok.decode([t]) for t in [*row, new]],
                    "token_logprobs": [None] * (len(row) - len(scores)) + scores + [0.0],
                }
            )
        return out

    def _labels(self, rows: list[list[int]], same: int) -> list[dict]:
        """One reading of the ``same`` tokens that the rows share."""
        import torch

        device = next(self.model.parameters()).device
        ids = torch.tensor([rows[0][:same]], device=device)
        with self.lock, torch.no_grad(), torch.autocast(device.type, dtype=torch.bfloat16):
            out = self.model(input_ids=ids, logits_to_keep=1, use_cache=False)
        logp = torch.log_softmax(out.logits[0, -1].float(), -1)
        return [
            {
                "tokens": [self.tok.decode([t]) for t in r] + [""],
                "token_logprobs": [None] * same + [float(logp[r[same]])] + [0.0] * (len(r) - same),
            }
            for r in rows
        ]

    def _tails(self, rows: list[list[int]]) -> list[tuple[list[float], int]]:
        """Scores of the last TAIL tokens of each row, and the most likely next token."""
        import torch

        device = next(self.model.parameters()).device
        n = max(map(len, rows))
        ids = torch.tensor([r + [0] * (n - len(r)) for r in rows], device=device)
        att = torch.tensor([[1] * len(r) + [0] * (n - len(r)) for r in rows], device=device)
        keep = min(n, n - min(map(len, rows)) + TAIL + 1)
        with torch.autocast(device.type, dtype=torch.bfloat16):
            out = self.model(
                input_ids=ids, attention_mask=att, logits_to_keep=keep, use_cache=False
            )
        logp = torch.log_softmax(out.logits.float(), -1)
        first = n - keep  # position in the row of logp[:, 0]
        found = []
        for i, r in enumerate(rows):
            at = range(max(first + 1, len(r) - TAIL, 1), len(r))
            scores = [float(logp[i, k - 1 - first, r[k]]) for k in at]
            found.append((scores, int(logp[i, len(r) - 1 - first].argmax())))
        return found

    def chat(self, messages: list[dict], max_tokens: int) -> str:
        import torch

        text = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        ids = self.tok(text, add_special_tokens=False, return_tensors="pt").to(self.model.device)
        with (
            self.lock,
            torch.no_grad(),
            self.model.disable_adapter(),
            torch.autocast(self.model.device.type, dtype=torch.bfloat16),
        ):
            out = self.model.generate(**ids, max_new_tokens=max_tokens, do_sample=False)
        return self.tok.decode(out[0, ids["input_ids"].shape[1] :], skip_special_tokens=True)


def handler(engine, key: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _allowed(self) -> bool:
            given = self.headers.get("Authorization", "")
            if hmac.compare_digest(given.encode(), f"Bearer {key}".encode()):
                return True
            self._send(401, {"error": "a key is needed"})
            return False

        def do_GET(self) -> None:
            if not self._allowed():
                return
            if self.path == "/v1/models":
                self._send(200, {"object": "list", "data": [{"id": MODEL, "object": "model"}]})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._allowed():
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= MAX_BODY:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                if self.path == "/v1/completions":
                    most = min(int(body.get("truncate_prompt_tokens", 4096)), 4096)
                    prompts = body["prompt"]
                    if not (isinstance(prompts, list) and 0 < len(prompts) <= 8):
                        raise ValueError
                    choices = [
                        {"index": i, "finish_reason": "length", "logprobs": x}
                        for i, x in enumerate(engine.complete(prompts, most))
                    ]
                elif self.path == "/v1/chat/completions":
                    text = engine.chat(body["messages"], min(int(body["max_tokens"]), 200))
                    message = {"role": "assistant", "content": text}
                    choices = [{"index": 0, "finish_reason": "stop", "message": message}]
                else:
                    self._send(404, {"error": "not found"})
                    return
            except (ValueError, KeyError, TypeError):
                self._send(400, {"error": "bad request"})
                return
            except Exception as e:  # not the message, which could hold student code
                print("a request failed:", type(e).__name__, flush=True)
                self._send(500, {"error": "failed"})
                return
            self._send(200, {"model": MODEL, "choices": choices})

        def _send(self, code: int, body: dict) -> None:
            payload = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args) -> None:
            pass

    return Handler


def main() -> None:
    key = os.environ.get("LLM_API_KEY", "")
    if len(key) < 32:
        raise SystemExit("LLM_API_KEY must be set to a random key of at least 32 characters")
    from finetune_v2 import load
    from peft import PeftModel

    tok, base = load("qwen35_9b")
    engine = Engine(tok, PeftModel.from_pretrained(base, sys.argv[1]))
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8200
    print("ready on port", port, flush=True)
    # Only reachable from this machine (docs/serving.md).
    ThreadingHTTPServer(("127.0.0.1", port), handler(engine, key)).serve_forever()


if __name__ == "__main__":
    main()
