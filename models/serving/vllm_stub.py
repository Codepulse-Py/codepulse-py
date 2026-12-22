"""Stand-in for the vLLM OpenAI-compatible server (stdlib only).

Lets the stack run on machines without a GPU. It mimics the handful of vLLM
routes the pipeline calls; real serving of the fine-tuned Qwen2.5-Coder-7B
adapter lands in #18.

**It is not a model.** On ``/v1/completions`` it agrees with the first detector
flag in the prompt (90%), or answers NONE if there is no flag.
"""

import json
import math
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_NAME = os.getenv("MODEL_NAME", "qwen2.5-coder-7b-stub")


def completion(index: int, prompt: str) -> dict:
    """One ``echo`` choice: the prompt's tokens with their log-probabilities, then one new token."""
    head, _, label = prompt.rpartition(" ")
    flag = re.search(r"^Detector flags:\n- .*? \((\w+)\), line", prompt, re.M)
    p = 0.9 if label == (flag[1] if flag else "NONE") else 0.1 / 7
    return {
        "index": index,
        "text": f"{prompt}\n",
        "finish_reason": "length",
        "logprobs": {
            "tokens": [head, f" {label}", "\n"],
            "token_logprobs": [None, math.log(p), 0.0],
        },
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, {"status": "ok", "service": "vllm-stub"})
        elif self.path == "/v1/models":
            self._send(200, {"object": "list", "data": [{"id": MODEL_NAME, "object": "model"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/v1/completions":
            choices = [completion(i, p) for i, p in enumerate(json.loads(body)["prompt"])]
            self._send(200, {"object": "text_completion", "model": MODEL_NAME, "choices": choices})
            return
        if self.path != "/v1/chat/completions":
            self._send(404, {"error": "not found"})
            return
        self._send(
            200,
            {
                "object": "chat.completion",
                "model": MODEL_NAME,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"label": "none"}'},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    def _send(self, code: int, body: dict) -> None:
        payload = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def main() -> None:
    port = int(os.getenv("PORT", "8200"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
