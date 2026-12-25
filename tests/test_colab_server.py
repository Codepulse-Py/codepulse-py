"""The server for the real model, with a made-up engine in place of the GPU (docs/serving.md)."""

import json
import math
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from annotation.codebook import LABELS
from backend.worker.llm import Llm, LlmError
from models.serving.colab_server import handler
from scripts.build_serve_notebook import OUT, notebook
from scripts.check_served_model import compare

KEY = "k" * 32
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "secret code"}]


class Engine:
    def __init__(self):
        self.fail, self.most = False, None

    def complete(self, prompts, most):
        self.most = most
        if self.fail:
            raise RuntimeError(prompts[0])
        out = []
        for p in prompts:
            head, _, label = p.rpartition(" ")
            score = math.log(0.65 if label == "int_division" else 0.05)
            out.append({"tokens": [head, f" {label}", "\n"], "token_logprobs": [None, score, 0.0]})
        return out

    def chat(self, messages, max_tokens):
        return f"{len(messages)} messages, {max_tokens} tokens?"


@pytest.fixture
def served():
    engine = Engine()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(engine, KEY))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1", engine
    httpd.shutdown()
    httpd.server_close()


def test_the_worker_gets_probabilities_and_text(served):
    url, engine = served
    llm = Llm(url, "m", key=KEY)
    probs = llm.label_probs(MESSAGES)
    assert list(probs) == list(LABELS) and probs["int_division"] == pytest.approx(0.65)
    assert engine.most == 4096
    assert llm.ask(MESSAGES, 80) == "2 messages, 80 tokens?"


@pytest.mark.parametrize("key", ["", "wrong", KEY + "x"])
def test_nothing_without_the_key(served, key):
    url, engine = served
    with pytest.raises(LlmError):
        Llm(url, "m", key=key).label_probs(MESSAGES)
    assert engine.most is None
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{url}/models")
    assert e.value.code == 401


def test_a_failure_says_nothing_about_the_code(served, capsys):
    url, engine = served
    engine.fail = True
    with pytest.raises(LlmError):
        Llm(url, "m", key=KEY).label_probs(MESSAGES)
    printed = capsys.readouterr()
    assert "RuntimeError" in printed.out and "secret" not in printed.out + printed.err


@pytest.mark.parametrize("body", [b"no json", b"{}", json.dumps({"prompt": ["a"] * 9}).encode()])
def test_a_bad_request_is_refused(served, body):
    request = urllib.request.Request(
        f"{served[0]}/completions", data=body, headers={"Authorization": f"Bearer {KEY}"}
    )
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(request)
    assert e.value.code == 400


def test_the_check_compares_with_the_saved_predictions(served):
    saved = {f"p_{x}": 0.65 if x == "int_division" else 0.05 for x in LABELS}
    examples = [{"id": "a", "messages": MESSAGES}, {"id": "b", "messages": MESSAGES}]
    rows = {"a": saved | {"pred": "int_division"}, "b": saved | {"pred": "NONE", "p_NONE": 0.25}}
    got = compare(Llm(served[0], "m", key=KEY), examples, rows)
    assert (got["prompts"], got["same_label"]) == (2, 1)
    assert got["largest_probability_gap"] == pytest.approx(0.2)


def test_the_notebook_holds_the_current_code():
    assert json.loads(OUT.read_text()) == notebook()  # else run scripts/build_serve_notebook.py
    code = ["".join(c["source"]) for c in notebook()["cells"] if c["cell_type"] == "code"]
    for text in code:
        lines = text.split("\n")
        if lines[0].startswith("%%"):
            lines = lines[1:]
        compile("\n".join(re.sub(r"^(\s*)!.*", r"\1pass", x) for x in lines), "cell", "exec")
