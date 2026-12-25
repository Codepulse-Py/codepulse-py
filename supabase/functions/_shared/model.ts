// How a connected model is asked, and how its answer becomes label probabilities.
// The same as backend/worker/llm.py. No Deno here, so `npm test` can check it.

export const LABELS = [
  "mutable_default",
  "aliasing",
  "identity_literal",
  "indentation_scope",
  "global_local",
  "self_confusion",
  "int_division",
  "NONE",
] as const;

export type Probs = Record<string, number>;
export interface Message {
  role: string;
  content: string;
}
export interface Endpoint {
  kind: "vllm" | "chat";
  base_url: string;
  model_name: string;
  secret: string | null;
}

const MAX_TOKENS = 4096; // as in training: a longer prompt keeps its end
const TIMEOUT_MS = 30_000;

export class ModelError extends Error {}

/** Qwen3.5's chat template with thinking off, up to where the label goes. */
export function chatPrompt(messages: Message[]): string {
  const turns = messages.map((m) => `<|im_start|>${m.role}\n${m.content}<|im_end|>\n`).join("");
  return `${turns}<|im_start|>assistant\n<think>\n\n</think>\n\nlabel:`;
}

/** Sum over the label's tokens: the last ones, before the one generated token. */
export function labelLogprob(label: string, tokens: string[], logprobs: (number | null)[]): number {
  let text = "";
  let total = 0;
  for (let i = tokens.length - 2; i >= 0 && text.length < label.length + 1; i--) {
    text = tokens[i] + text;
    total += logprobs[i] ?? -Infinity;
  }
  if (text !== ` ${label}`) throw new ModelError(`the tokens do not end with the label ${label}`);
  return total;
}

export function softmax(scores: number[]): number[] {
  const top = Math.max(...scores);
  const exp = scores.map((s) => Math.exp(s - top));
  const sum = exp.reduce((a, b) => a + b, 0);
  return exp.map((e) => e / sum);
}

/** The label in a written answer such as `label: aliasing`. */
export function parseLabel(answer: string): string {
  const named = answer.match(/label"?\s*[:=]\s*"?`?(\w+)/i)?.[1] ?? answer.trim();
  const label = LABELS.find((l) => l.toLowerCase() === named.toLowerCase());
  if (!label) throw new ModelError("the answer holds no known label");
  return label;
}

async function post(e: Endpoint, path: string, body: object, fetcher: typeof fetch) {
  let r: Response;
  try {
    r = await fetcher(`${e.base_url.replace(/\/+$/, "")}/${path}`, {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: {
        "Content-Type": "application/json",
        ...(e.secret && { Authorization: `Bearer ${e.secret}` }),
      },
      body: JSON.stringify({ model: e.model_name, temperature: 0, ...body }),
    });
  } catch (error) {
    throw new ModelError(`no answer (${(error as Error).name})`);
  }
  // Not the body: it could repeat the prompt, which is the student's code.
  if (!r.ok) throw new ModelError(`the server answered ${r.status}`);
  try {
    return (await r.json()).choices;
  } catch {
    throw new ModelError("the server's answer is not JSON");
  }
}

async function chat(e: Endpoint, messages: Message[], maxTokens: number, fetcher: typeof fetch) {
  const choices = await post(e, "chat/completions", {
    messages,
    max_tokens: maxTokens,
    ...(e.kind === "vllm" && { chat_template_kwargs: { enable_thinking: false } }),
  }, fetcher);
  const text = choices?.[0]?.message?.content;
  if (typeof text !== "string") throw new ModelError("the server's answer has no text");
  return text;
}

/**
 * `vllm`: the probability of each label's tokens, renormalised over the eight labels.
 * `chat`: any chat model. It names one label and gives no probability, so that label gets 1.
 */
export async function classify(
  e: Endpoint,
  messages: Message[],
  fetcher: typeof fetch = fetch,
): Promise<Probs> {
  if (e.kind === "chat") return { [parseLabel(await chat(e, messages, 30, fetcher))]: 1 };
  const prompt = chatPrompt(messages);
  const choices = await post(e, "completions", {
    prompt: LABELS.map((l) => `${prompt} ${l}`),
    max_tokens: 1,
    logprobs: 1,
    echo: true,
    truncate_prompt_tokens: MAX_TOKENS,
  }, fetcher);
  if (!Array.isArray(choices) || choices.length !== LABELS.length)
    throw new ModelError("the server did not score every label");
  const sorted = [...choices].sort((a, b) => a.index - b.index);
  const scores = LABELS.map((l, i) => {
    const { tokens, token_logprobs } = sorted[i]?.logprobs ?? {};
    if (!Array.isArray(tokens) || !Array.isArray(token_logprobs))
      throw new ModelError("the server gave no log-probabilities");
    return labelLogprob(l, tokens, token_logprobs);
  });
  const p = softmax(scores);
  if (p.some((x) => !Number.isFinite(x))) throw new ModelError("the scores are not numbers");
  return Object.fromEntries(LABELS.map((l, i) => [l, p[i]]));
}

export const best = (probs: Probs): string =>
  Object.entries(probs).reduce((a, b) => (b[1] > a[1] ? b : a))[0];

/** The model's own question to the student. The page checks it before it is shown. */
export async function question(e: Endpoint, messages: Message[], fetcher = fetch): Promise<string> {
  return (await chat(e, messages, 80, fetcher)).slice(0, 1000);
}
