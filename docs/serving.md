# Serving the fine-tuned model (#18)

The final v2 model (Qwen3.5-9B, 4-bit, with our adapter, [finetune_v2.md](finetune_v2.md)) runs on a
Colab GPU behind the API that the worker uses. **The live app is not connected to it yet**, see
"What is open".

## Files

| | |
|---|---|
| `models/serving/colab_server.py` | The server. Loads the model with the code of the training notebook |
| `notebooks/serve_v2.ipynb` | Starts it on Colab and checks it. Written by `scripts/build_serve_notebook.py` |
| `scripts/check_served_model.py` | Compares the answers with those saved after training, and measures the time |

The server has the two routes that the worker calls, in the form that vLLM gives them. Every request
needs a key (`LLM_API_KEY`), and nothing of a request is logged or stored. Questions for hints are
answered by the base model without the adapter, which only knows labels.

**One reading for eight labels.** The worker sends the prompt once with each label. The server reads the
shared part once and compares the labels at the first token that differs, as the evaluation after
training did.

## Results

Colab L4, 25 December 2026, through the worker's own client, one request at a time:

| 96 prompts of the locked 2019 half | |
|---|---:|
| Same label as after training | 96 of 96 |
| Largest difference of a probability | 0.03 |
| Time per decision, median | 0.81 s |
| Time per decision, p95 | **1.06 s** |
| GPU memory | 14 GB |

- This checks that the served model is the one that was evaluated. It is not a new test of its quality.
- **Speed test of #18: 1,000 requests, one after the other: median 0.81 s, p95 1.15 s, longest 2.72 s.
  The aim, a p95 below 1 s, is missed on an L4.** They are 581 different real prompts, 419 of them
  sent twice; the server keeps nothing between requests.
- A question for a hint took 2.3 s on a made-up example and 3.8 s on real code
  ([live_replay.md](live_replay.md)).
- The first request on a new machine took about two minutes. Send one before a demo.
- The start took 138 s, including the download of the base model.

## Running it

1. Open `notebooks/serve_v2.ipynb` in Colab, choose an L4, connect, and run the cells.
2. For the check, upload `data/interim/fusion_v2/locked/test.jsonl` to `/content`.
3. Delete the runtime when done.

After a change to one of the files in the notebook, run `python scripts/build_serve_notebook.py`; a test
fails if this was forgotten.

## What is open

- **Where the live app gets the model from.** The server can only be reached from inside its Colab
  runtime. Colab's rules forbid web services that are not related to interactive compute and
  connections to remote proxies, on all plans, so no public address was opened. The app needs a GPU
  machine of the project, for example at the university. `LLM_URL`, `LLM_MODEL` and `LLM_API_KEY` are
  then all that has to be set ([pipeline.md](pipeline.md)).
- A p95 below 1 s, and several students at the same time: the server answers one request after the
  other.
- vLLM itself was not tried with this model and adapter.
