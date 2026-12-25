"""Write notebooks/serve_v2.ipynb, which starts the model server on Colab (docs/serving.md).

The notebook holds copies of the files that it needs, so that no code has to be uploaded.
Run this again after a change to one of them.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "notebooks" / "serve_v2.ipynb"

# Written to /content under the same names, except the two that the server is started from.
FILES = {
    "notebooks/finetune_v2.py": "finetune_v2.py",
    "models/serving/colab_server.py": "colab_server.py",
    "annotation/codebook.py": "annotation/codebook.py",
    "backend/worker/llm.py": "backend/worker/llm.py",
    "scripts/check_served_model.py": "scripts/check_served_model.py",
}

INTRO = """\
# CodePulse-Py: serve the fine-tuned model

Runs the final v2 model (Qwen3.5-9B with our adapter) behind the API that the live app uses, and
checks its answers and speed. See `docs/serving.md`.

1. **Runtime > Change runtime type > L4**, then connect.
2. Run the cells in order. The first start downloads the base model.
3. The check in cell 6 needs `data/interim/fusion_v2/locked/test.jsonl`, uploaded to `/content`.

**Needs** `MyDrive/codepulse/runs_v2/final_qwen35_9b/adapter`. It trains nothing and writes nothing
to Drive. The server can only be reached from inside this runtime. Delete the runtime when done: it
uses compute units while it is connected."""

ENVIRONMENT = """\
# 1. Environment
!nvidia-smi --query-gpu=name,memory.total --format=csv
!pip -q install -U transformers peft accelerate bitsandbytes"""

DRIVE = """\
# 2. Drive and the adapter
import os
from pathlib import Path

from google.colab import drive

drive.mount("/content/drive")
FINAL = Path("/content/drive/MyDrive/codepulse/runs_v2/final_qwen35_9b")
assert (FINAL / "adapter/adapter_config.json").exists(), "the adapter is not in Drive"
for folder in ("annotation", "backend/worker", "scripts"):
    os.makedirs(f"/content/{folder}", exist_ok=True)
print("adapter found")"""

START = """\
# 4. Start the server. A new key each time; run this cell again to restart.
import secrets
import subprocess
import time

server = globals().get("server")
if server and server.poll() is None:
    server.terminate()
    server.wait()
KEY = secrets.token_urlsafe(32)
LOG = Path("/content/server.log")
with LOG.open("w") as log:
    server = subprocess.Popen(
        ["python", "-u", "colab_server.py", f"{FINAL}/adapter", "8200"],
        cwd="/content",
        env=os.environ | {"LLM_API_KEY": KEY},
        stdout=log,
        stderr=subprocess.STDOUT,
    )
began = time.time()
while "ready on port" not in LOG.read_text():
    if server.poll() is not None or time.time() - began > 1500:
        print(LOG.read_text()[-3000:])
        raise SystemExit("the server did not start")
    time.sleep(3)
print(f"ready after {time.time() - began:.0f} s")
!nvidia-smi --query-gpu=memory.used,memory.total --format=csv"""

TRY = """\
# 5. Does it answer? Made-up questions, with the client of the live app.
import sys

sys.path.insert(0, "/content")
from backend.worker.llm import Llm

llm = Llm("http://127.0.0.1:8200/v1", "codepulse-qwen35-9b-v2", 120, KEY)
print(llm.ask([{"role": "user", "content": "What is 7 / 2 in Python 3? One short sentence."}]))
probs = llm.label_probs([{"role": "user", "content": "Which label applies?"}])
print({label: round(p, 3) for label, p in probs.items()})"""

CHECK = """\
# 6. The answers and the speed on the 96 prompts that the final model was scored on after training.
prompts = Path("/content/test.jsonl")
assert prompts.exists(), "upload data/interim/fusion_v2/locked/test.jsonl to /content first"
os.environ |= {"LLM_URL": llm.url, "LLM_MODEL": llm.model, "LLM_API_KEY": KEY}
!python /content/scripts/check_served_model.py {prompts} {FINAL}/locked.csv"""


REPLAY = """\
# 7. Optional: replay recorded sessions through the live analysis, the model and the hints
# (docs/live_replay.md). Needs the file of `replay_sessions.py pack` in /content.
from IPython.display import HTML, display

packed, page = Path("/content/sessions.jsonl.xz"), Path("/content/replay.html")
if packed.exists():
    !pip -q install greenlet
    if not Path("/content/app").exists():
        !git clone -q --depth 1 https://github.com/Codepulse-Py/codepulse-py /content/app
    os.environ |= {"LLM_URL": llm.url, "LLM_MODEL": llm.model, "LLM_API_KEY": KEY}
    !python /content/app/scripts/replay_sessions.py run {packed} /content/replay.jsonl
    !python /content/app/scripts/replay_sessions.py show /content/replay.jsonl {page}
    display(HTML(filename=str(page)))
else:
    print("no sessions.jsonl.xz in /content: nothing to replay")"""


def notebook() -> dict:
    def cell(kind: str, text: str) -> dict:
        extra = {"execution_count": None, "outputs": []} if kind == "code" else {}
        source = text.rstrip("\n").splitlines(keepends=True)
        return {"cell_type": kind, "metadata": {}, "source": source, **extra}

    copies = [
        cell("code", f"%%writefile /content/{there}\n{(ROOT / here).read_text()}")
        for here, there in FILES.items()
    ]
    cells = [
        cell("markdown", INTRO),
        cell("code", ENVIRONMENT),
        cell("code", DRIVE),
        cell("markdown", "3. The next cells only write copies of the project's files."),
        *copies,
        *(cell("code", text) for text in (START, TRY, CHECK, REPLAY)),
    ]
    return {
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "colab": {"gpuType": "L4", "provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 0,
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(notebook(), indent=1, ensure_ascii=False) + "\n")
    print("wrote", OUT.relative_to(ROOT))
