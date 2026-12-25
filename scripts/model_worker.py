"""Answer the platform's waiting questions with a model that has no public address.

Runs next to the model, for example in a Colab notebook with a GPU. It only makes outgoing
requests: it collects the questions from the ``model-api`` function, asks the vLLM server beside it
and posts the label probabilities (docs/model_api.yaml).

    export MODEL_KEY=cpk_...          # Administration > Models > Create key
    python -m scripts.model_worker --api https://<project>.supabase.co/functions/v1/model-api \\
        --llm http://localhost:8000/v1 --model codepulse
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

from backend.worker.llm import Llm, LlmError


class Api:
    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "User-Agent": "codepulse-model-worker",
        }

    def __call__(self, method: str, path: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, self.headers, method=method)
        with urllib.request.urlopen(request, timeout=30) as r:
            return json.load(r)


def answer(llm: Llm, job: dict) -> dict:
    began = time.monotonic()
    probs = llm.label_probs(job["messages"])
    question = None
    if job["question_messages"] and max(probs, key=probs.get) != "NONE":
        with contextlib.suppress(LlmError):  # then the student gets the written question
            question = llm.ask(job["question_messages"])
    latency = round(1000 * (time.monotonic() - began))
    return {"probs": probs, "question": question, "latency_ms": latency}


def work(api: Api, llm: Llm, limit: int) -> int:
    """One round. A job without an answer is offered again after two minutes."""
    jobs = api("POST", "/jobs/claim", {"limit": limit})["jobs"]
    for job in jobs:
        try:
            result = api("POST", f"/jobs/{job['id']}/result", answer(llm, job))
        except LlmError as e:
            print(f"job {job['id']}: no answer from the model ({e})", flush=True)
            continue
        stored = result["label"] if result["stored"] else "no longer needed"
        print(f"job {job['id']}: {stored}", flush=True)
    return len(jobs)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--api", required=True, help="address of the model-api function")
    p.add_argument("--llm", default="http://localhost:8000/v1", help="address of the vLLM server")
    p.add_argument("--model", required=True, help="name of the model on that server")
    p.add_argument("--limit", type=int, default=8, help="questions to collect at once")
    p.add_argument("--wait", type=float, default=2, help="seconds between two looks")
    p.add_argument("--once", action="store_true", help="answer what is waiting, then stop")
    a = p.parse_args()
    key = os.environ.get("MODEL_KEY")
    if not key:
        sys.exit("Set MODEL_KEY to a key from Administration > Models.")

    api, llm = Api(a.api, key), Llm(a.llm, a.model)
    try:
        model = api("GET", "/model")
    except urllib.error.HTTPError as e:
        sys.exit(f"The platform refused the key ({e.code}).")
    state = "active" if model["active"] else "not active yet: choose it under Models"
    print(f"{model['name']} is {state}. {model['waiting']} waiting.", flush=True)
    while True:
        try:
            n = work(api, llm, a.limit)
        except OSError as e:  # the network, or the platform for a moment
            if isinstance(e, urllib.error.HTTPError) and e.code == 401:
                sys.exit("The key was revoked.")
            print(f"the platform cannot be reached ({type(e).__name__})", flush=True)
            n = 0
            time.sleep(10)
        if a.once and not n:
            return
        if not n:
            time.sleep(a.wait)


if __name__ == "__main__":
    main()
