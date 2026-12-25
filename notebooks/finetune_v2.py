"""Fine-tune v2 on a Colab GPU (docs/finetune_v2.md). Run from notebooks/finetune_v2.ipynb.

    python finetune_v2.py cv <model> <syn|real> [round ...]
    python finetune_v2.py final <model> <syn|real> <epochs>

Reads /content/fusion_v2 and writes MyDrive/codepulse/runs_v2. A finished round is not repeated.
"""

import csv
import gc
import json
import math
import os
import random
import sys
import time

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import torch  # noqa: E402
import torch.nn.functional as F
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    get_cosine_schedule_with_warmup,
)

DATA = "/content/fusion_v2"
OUT = "/content/drive/MyDrive/codepulse/runs_v2"
MODELS = {
    "coder7b": "Qwen/Qwen2.5-Coder-7B-Instruct",
    "qwen35_9b": "Qwen/Qwen3.5-9B",
    "qwen38_27b": "Qwen/Qwen3.8-27B",
}
LORA = {"r": 32, "lora_alpha": 64, "lora_dropout": 0.1}
LR, EPOCHS, BATCH, MICRO, MAX_LEN, SEED = 1e-4, 2, 8, 4, 4096, 1400
REPEAT_POSITIVE, REPEAT_NONE = 3, 1  # real examples; simulated ones are used once
LABELS = [
    "mutable_default", "aliasing", "identity_literal", "indentation_scope",
    "global_local", "self_confusion", "int_division", "NONE",
]  # fmt: skip


def read(name):
    with open(f"{DATA}/{name}.jsonl") as f:
        return [json.loads(line) for line in f if line.strip()]


def load(name):
    tok = AutoTokenizer.from_pretrained(MODELS[name])
    four_bit = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    model = AutoModelForCausalLM.from_pretrained(
        MODELS[name], dtype=torch.bfloat16, device_map={"": 0}, quantization_config=four_bit
    )
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=False)
    print(name, type(model).__name__, f"{torch.cuda.memory_allocated() / 1e9:.1f} GB", flush=True)
    return tok, model


def encode(tok, ex, answer=None):
    text = tok.apply_chat_template(
        ex["messages"][:2], tokenize=False, add_generation_prompt=True, enable_thinking=False
    )
    a = tok(answer or ex["messages"][2]["content"], add_special_tokens=False)["input_ids"]
    a = a + [tok.eos_token_id]
    p = tok(text, add_special_tokens=False)["input_ids"][-(MAX_LEN - len(a)) :]
    return p, a


def batch_of(rows, pad):
    n = max(len(p) + len(a) for p, a in rows)
    ids = [p + a + [pad] * (n - len(p) - len(a)) for p, a in rows]
    lab = [[-100] * len(p) + a + [-100] * (n - len(p) - len(a)) for p, a in rows]
    att = [[1] * (len(p) + len(a)) + [0] * (n - len(p) - len(a)) for p, a in rows]
    return [torch.tensor(x, device="cuda") for x in (ids, lab, att)]


@torch.no_grad()
def full_label_probs(tok, model, ex):
    """Probability of each label's tokens after the prompt, normalised over the 8 labels."""
    rows = [encode(tok, ex, f"label: {lab}") for lab in LABELS]
    try:
        totals = answer_logps(model, rows, tok.pad_token_id)
    except torch.OutOfMemoryError:
        totals = None
    if totals is None:  # outside the except block, which keeps the failed tensors alive
        torch.cuda.empty_cache()
        totals = torch.cat([answer_logps(model, [row], tok.pad_token_id) for row in rows])
    return torch.softmax(totals, 0).tolist()


def answer_logps(model, rows, pad):
    ids, lab, att = batch_of(rows, pad)
    keep = max(len(a) for _, a in rows) + 1
    with torch.autocast(ids.device.type, dtype=torch.bfloat16):
        out = model(input_ids=ids, attention_mask=att, logits_to_keep=keep, use_cache=False)
    logp = F.log_softmax(out.logits[:, :-1].float(), -1)
    target = lab[:, -keep:][:, 1:]
    picked = logp.gather(-1, target.clamp(min=0).unsqueeze(-1)).squeeze(-1)
    return (picked * (target != -100)).sum(-1)


@torch.no_grad()
def label_probs(tok, model, ex):
    """The same from one reading of the prompt: the first token that differs between the labels
    decides, as the rest of a label then follows almost surely. ``score`` checks this."""
    rows = [encode(tok, ex, f"label: {lab}") for lab in LABELS]
    answers = [a for _, a in rows]
    same = 0
    while len({a[same] for a in answers}) == 1:
        same += 1
    first = [a[same] for a in answers]
    if len(set(first)) < len(LABELS):
        return full_label_probs(tok, model, ex)
    ids, _, att = batch_of([(min((p for p, _ in rows), key=len) + answers[0][:same], [])], 0)
    with torch.autocast(ids.device.type, dtype=torch.bfloat16):
        out = model(input_ids=ids, attention_mask=att, logits_to_keep=1, use_cache=False)
    return torch.softmax(out.logits[0, -1].float()[first], 0).tolist()


def score(tok, model, examples, path):
    model.eval()
    gap = 0.0
    for ex in examples[:6]:
        pair = zip(label_probs(tok, model, ex), full_label_probs(tok, model, ex), strict=True)
        gap = max(gap, *(abs(a - b) for a, b in pair))
    print(f"  one reading against eight: largest difference {gap:.4f}", flush=True)
    quick = label_probs if gap < 0.02 else full_label_probs
    rows = []
    for ex in examples:
        pr = quick(tok, model, ex)
        row = {"id": ex["id"], "label": ex["label"], "pred": LABELS[pr.index(max(pr))]}
        row.update({f"p_{lab}": round(v, 6) for lab, v in zip(LABELS, pr, strict=True)})
        rows.append(row)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    pos = [r for r in rows if r["label"] != "NONE"]
    return {
        "right": sum(r["label"] == r["pred"] for r in rows),
        "items": len(rows),
        "found": sum(r["label"] == r["pred"] for r in pos),
        "positives": len(pos),
        "flagged": sum(r["pred"] != "NONE" for r in rows),
    }


def train_set(name, synthetic):
    out = []
    for ex in read(name):
        out += [ex] * (REPEAT_NONE if ex["label"] == "NONE" else REPEAT_POSITIVE)
    return out + (read("synthetic") if synthetic else [])


def answer_loss(model, batch):
    """Mean loss of the answers. Scores are computed at the answers' positions only: those of a
    whole prompt take gigabytes."""
    ids, lab, att = batch
    at = (lab != -100).any(0).nonzero().squeeze(-1)
    with torch.autocast(ids.device.type, dtype=torch.bfloat16):
        out = model(input_ids=ids, attention_mask=att, logits_to_keep=at - 1, use_cache=False)
    target = lab[:, at]
    each = F.cross_entropy(out.logits.float().transpose(1, 2), target, reduction="none")
    return (each.sum(1) / (target != -100).sum(1)).mean()


def micro_batch(model, rows, pad):
    """The largest micro-batch that fits, tried on the longest examples before training."""
    longest = sorted(rows, key=lambda r: -len(r[0]))
    shortest = longest[-1]
    for micro in (MICRO, MICRO // 2, 1):
        try:
            answer_loss(model, batch_of(longest[:micro], pad)).backward()
            answer_loss(model, batch_of(([shortest] + longest)[:micro], pad)).backward()
            print(f"micro-batch {micro}: {torch.cuda.max_memory_allocated() / 1e9:.1f} GB at most")
            return micro
        except torch.OutOfMemoryError:
            print(f"micro-batch {micro} does not fit", flush=True)
        finally:
            model.zero_grad(set_to_none=True)
            gc.collect()
            torch.cuda.empty_cache()
    raise SystemExit("the longest example does not fit on this GPU")


def step_grads(model, rows, micro, pad):
    """Gradients of one batch. If it runs out of memory, the batch is done again from the start,
    one example at a time, which gives the same gradients except for the dropout draws."""
    for size in (micro, 1):
        try:
            total = 0.0
            for i in range(0, len(rows), size):
                part = rows[i : i + size]
                loss = answer_loss(model, batch_of(part, pad)) * len(part) / len(rows)
                loss.backward()
                total += loss.item()
            return total
        except torch.OutOfMemoryError:
            if size == 1:
                raise
            print("  out of memory: this batch again, one example at a time", flush=True)
        loss = None
        model.zero_grad(set_to_none=True)
        gc.collect()
        torch.cuda.empty_cache()


def train(tok, base, examples, epochs, after_epoch):
    torch.manual_seed(SEED)
    rng = random.Random(SEED)
    lora = LoraConfig(**LORA, target_modules="all-linear", task_type="CAUSAL_LM")
    model = get_peft_model(base, lora)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    params = [p for p in model.parameters() if p.requires_grad]
    for p in params:
        p.data = p.data.float()
    rows = [encode(tok, ex) for ex in examples]
    print(len(rows), "examples, longest", max(len(p) + len(a) for p, a in rows), "tokens")
    model.train()
    micro = micro_batch(model, rows, tok.pad_token_id)
    # the schedule always spans EPOCHS, so a final model stopped early matches its comparison run
    steps = math.ceil(len(rows) / BATCH) * EPOCHS
    opt = torch.optim.AdamW(params, lr=LR, weight_decay=0.01)
    plan = get_cosine_schedule_with_warmup(opt, max(1, steps // 20), steps)
    log, t0 = [], time.time()
    for epoch in range(1, epochs + 1):
        model.train()
        order = list(range(len(rows)))
        rng.shuffle(order)
        batches = [order[i : i + BATCH] for i in range(0, len(order), BATCH)]
        total = 0.0
        for n, b in enumerate(batches, start=1):
            b = sorted(b, key=lambda j: len(rows[j][0]))  # similar lengths share a micro-batch
            total += step_grads(model, [rows[j] for j in b], micro, tok.pad_token_id)
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            plan.step()
            opt.zero_grad(set_to_none=True)
            if n % 10 == 0:
                used = torch.cuda.max_memory_allocated() / 1e9
                spent = (time.time() - t0) / 60
                print(f"  epoch {epoch} {n}/{len(batches)} loss {total / n:.3f}, "
                      f"{spent:.1f} min, {used:.1f} GB", flush=True)  # fmt: skip
        minutes = round((time.time() - t0) / 60, 1)
        log.append({"epoch": epoch, "loss": total / len(batches), "minutes": minutes})
        after_epoch(epoch, model, log[-1])
    base = model.unload()
    for p in base.parameters():
        p.requires_grad_(False)
    gc.collect()
    torch.cuda.empty_cache()
    return base, log


def cross_validate(name, synthetic, folds):
    run = f"{OUT}/{name}_{'syn' if synthetic else 'real'}"
    os.makedirs(run, exist_ok=True)
    todo = [k for k in folds if not os.path.exists(f"{run}/fold{k}.json")]
    if not todo:
        print(run, "is done")
        return
    tok, base = load(name)
    for k in todo:

        def after(epoch, model, row, k=k):
            for split in ("val", "test"):
                path = f"{run}/fold{k}_{split}_e{epoch}.csv"
                got = score(tok, model, read(f"fold{k}/{split}"), path)
                if split == "val":  # test results are only looked at by scripts/score_v2.py
                    print("ROUND", k, name, synthetic, row, got, flush=True)

        base, log = train(tok, base, train_set(f"fold{k}/train", synthetic), EPOCHS, after)
        cfg = {
            "model": MODELS[name], "synthetic": synthetic, "quantization": "4-bit nf4",
            "lora": LORA, "lr": LR, "batch": BATCH, "seed": SEED,
            "repeat": [REPEAT_POSITIVE, REPEAT_NONE],
            "gpu": torch.cuda.get_device_name(0), "log": log,
        }  # fmt: skip
        with open(f"{run}/fold{k}.json", "w") as f:
            json.dump(cfg, f, indent=1)


def final(name, synthetic, epochs):
    run = f"{OUT}/final_{name}"
    os.makedirs(run, exist_ok=True)
    tok, base = load(name)

    def keep(epoch, model, row):
        print(row, flush=True)
        if epoch == epochs:
            model.save_pretrained(f"{run}/adapter")
            tok.save_pretrained(f"{run}/adapter")
            print("locked test:", score(tok, model, read("locked/test"), f"{run}/locked.csv"))

    train(tok, base, train_set("final/train", synthetic), epochs, keep)


if __name__ == "__main__":
    what, which, data, *rest = sys.argv[1:]
    if what == "cv":
        cross_validate(which, data == "syn", [int(k) for k in rest] or range(5))
    else:
        final(which, data == "syn", int(rest[0]))
