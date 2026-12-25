// The student's page asks here whether the patterns it found are misconceptions.
// Who answers is the administrator's choice: the active row of `models` (docs/platform.md).

import { body, json, Refused, rpc, serve, userOf } from "../_shared/http.ts";
import {
  best,
  classify,
  type Endpoint,
  LABELS,
  type Message,
  ModelError,
  type Probs,
  question,
} from "../_shared/model.ts";

interface Model {
  id: string;
  name: string;
  kind: "rules" | "vllm" | "chat" | "queue";
  base_url: string;
  model_name: string;
  threshold: number;
  secret: string | null;
}
interface Waiting {
  id: number;
  detector: string;
  prompt: { classify: Message[]; question: Message[] | null };
}

// A made-up case with a clear answer.
const SAMPLE: Message[] = [
  {
    role: "system",
    content: "You are an expert Python tutor. Answer with exactly one line: `label: <LABEL>`, " +
      `where <LABEL> is one of: ${LABELS.join(", ")}.`,
  },
  {
    role: "user",
    content: "Candidate: Int vs float division (int_division). Detector: line 2: '/' gives a " +
      "float, but an index needs an int\n\n```\n   1 | xs = [1, 2, 3]\n>>  2 | " +
      "print(xs[len(xs) / 2])\n```\nThe student ran it, got a TypeError, wrote int(2) and ran it " +
      "again.\n\nWhich label applies?",
  },
];

/** Ask a model about the made-up case, for the administrator. */
async function test(person: string, id: unknown): Promise<Response> {
  const m = await rpc<Model | null>("gateway_model", { p_person: person, p_model: id });
  if (!m) throw new Refused(403, "unauthorized");
  if (m.kind !== "vllm" && m.kind !== "chat") throw new Refused(400, "no_address");
  const began = Date.now();
  try {
    const probs = await classify(m as Endpoint & Model, SAMPLE);
    return json({ ok: true, label: best(probs), probs, latency_ms: Date.now() - began });
  } catch (e) {
    if (e instanceof ModelError) return json({ ok: false, error: e.message });
    throw e;
  }
}

async function answer(m: Model, d: Waiting): Promise<void> {
  const began = Date.now();
  let probs: Probs;
  let asked: string | null = null;
  if (m.kind === "rules") probs = { [d.detector]: 1 };
  else {
    const e = m as Endpoint & Model;
    try {
      probs = await classify(e, d.prompt.classify);
    } catch (error) {
      if (!(error instanceof ModelError)) throw error;
      await rpc("gateway_failed", { p_detection: d.id, p_model: m.id, p_error: error.message });
      return; // the page asks again
    }
    if (d.prompt.question && best(probs) !== "NONE") {
      // Without a question from the model the student gets the written one.
      asked = await question(e, d.prompt.question).catch(() => null);
    }
  }
  await rpc("gateway_answer", {
    p_detection: d.id,
    p_model: m.id,
    p_probs: probs,
    p_question: asked,
    p_latency_ms: Date.now() - began,
  });
}

serve(async (req) => {
  if (req.method !== "POST") return json({ error: "not_found" }, 404);
  const student = await userOf(req);
  const { session_id, candidates, test_model } = await body(req);
  if (test_model) return await test(student, test_model);
  const open = await rpc<{ model: Model; waiting: Waiting[] }>("gateway_open", {
    p_student: student,
    p_session: session_id,
    p_candidates: candidates ?? [],
  });
  // A `queue` model collects its questions itself, through model-api.
  if (open.model.kind !== "queue") await Promise.all(open.waiting.map((d) => answer(open.model, d)));
  return json({ detections: await rpc("gateway_detections", { p_session: session_id }) });
});
