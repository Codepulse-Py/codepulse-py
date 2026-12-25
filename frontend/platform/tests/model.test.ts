import assert from "node:assert/strict";
import { test } from "node:test";
import {
  best, chatPrompt, classify, type Endpoint, labelLogprob, LABELS, ModelError, parseLabel, question,
} from "../../../supabase/functions/_shared/model.ts";

const messages = [{ role: "system", content: "S" }, { role: "user", content: "U" }];
const vllm: Endpoint = { kind: "vllm", base_url: "https://x/v1/", model_name: "m", secret: "k" };

/** A server that answers with `reply(body)`, and remembers the request. */
function server(reply: (body: any) => unknown, status = 200) {
  const seen: { url: string; init: RequestInit; body: any }[] = [];
  const fetcher = (async (url: string, init: RequestInit) => {
    const body = JSON.parse(init.body as string);
    seen.push({ url, init, body });
    return Response.json(reply(body), { status });
  }) as unknown as typeof fetch;
  return { fetcher, seen };
}

const scored = (winner: string) => (body: any) => ({
  choices: body.prompt
    .map((p: string, index: number) => {
      const label = p.split(" ").at(-1)!;
      const tokens = ["…", ` ${label.slice(0, 2)}`, label.slice(2), "\n"];
      return { index, logprobs: { tokens, token_logprobs: [null, label === winner ? -0.1 : -5, -0.1, -1] } };
    })
    .reverse(), // the order is not promised
});

test("the prompt is the one of the server version", () => {
  assert.equal(
    chatPrompt(messages),
    "<|im_start|>system\nS<|im_end|>\n<|im_start|>user\nU<|im_end|>\n" +
      "<|im_start|>assistant\n<think>\n\n</think>\n\nlabel:",
  );
});

test("vLLM: every label is scored and the probabilities add up to 1", async () => {
  const s = server(scored("aliasing"));
  const probs = await classify(vllm, messages, s.fetcher);
  assert.deepEqual(Object.keys(probs), [...LABELS]);
  assert.equal(best(probs), "aliasing");
  assert.ok(Math.abs(Object.values(probs).reduce((a, b) => a + b) - 1) < 1e-9);
  assert.equal(s.seen[0].url, "https://x/v1/completions");
  assert.equal((s.seen[0].init.headers as Record<string, string>).Authorization, "Bearer k");
});

test("a label must be made of the last tokens", () => {
  assert.equal(labelLogprob("NONE", ["a", " NO", "NE", "x"], [null, -1, -2, -9]), -3);
  assert.throws(() => labelLogprob("NONE", ["a", " no", "ne", "x"], [null, -1, -2, -9]), ModelError);
});

test("a chat model names one label", async () => {
  const chat = { ...vllm, kind: "chat" as const, secret: null };
  const s = server(() => ({ choices: [{ message: { content: "label: Int_Division" } }] }));
  assert.deepEqual(await classify(chat, messages, s.fetcher), { int_division: 1 });
  assert.equal("Authorization" in (s.seen[0].init.headers as object), false);
  for (const [answer, label] of [['{"label": "NONE"}', "NONE"], ["`aliasing`", ""], ["aliasing", "aliasing"], ["label: other", ""]])
    if (label) assert.equal(parseLabel(answer), label);
    else assert.throws(() => parseLabel(answer), ModelError);
});

test("problems never repeat the prompt", async () => {
  for (const s of [server(() => ({ error: "SECRET" }), 500), server(() => ({ choices: [] })), server(() => ({}))])
    await assert.rejects(classify(vllm, messages, s.fetcher), (e: Error) => e instanceof ModelError && !/SECRET/.test(e.message));
  const down = (async () => { throw new TypeError("SECRET"); }) as unknown as typeof fetch;
  await assert.rejects(classify(vllm, messages, down), /no answer \(TypeError\)/);
  await assert.rejects(question(vllm, messages, server(() => ({ choices: [{}] })).fetcher), ModelError);
});
