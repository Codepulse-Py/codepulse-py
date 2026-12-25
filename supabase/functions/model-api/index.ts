// For a model that runs somewhere without a public address, such as a notebook with a GPU: it
// collects the waiting questions here and posts its answers. Described in docs/model_api.yaml.

import { body, json, Refused, rpc, serve } from "../_shared/http.ts";
import { LABELS } from "../_shared/model.ts";

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

serve(async (req) => {
  const path = new URL(req.url).pathname.replace(/^.*\/model-api/, "").replace(/\/+$/, "") || "/";
  if (req.method === "GET" && path === "/health") return json({ status: "ok", labels: LABELS });

  const [scheme, key] = (req.headers.get("Authorization") ?? "").split(" ");
  if (scheme?.toLowerCase() !== "bearer" || !key) throw new Refused(401, "unauthorized");
  const p_key_hash = await sha256(key);

  if (req.method === "GET" && path === "/model") return json(await rpc("queue_model", { p_key_hash }));
  if (req.method === "POST" && path === "/jobs/claim") {
    const { limit = 8 } = await body(req);
    return json({ jobs: await rpc("queue_claim", { p_key_hash, p_limit: limit }) });
  }
  const job = path.match(/^\/jobs\/(\d{1,18})\/result$/);
  if (req.method === "POST" && job) {
    const { label, probs, question = null, latency_ms = null } = await body(req);
    return json(await rpc("queue_answer", {
      p_key_hash,
      p_detection: Number(job[1]),
      p_probs: probs ?? (typeof label === "string" ? { [label]: 1 } : null),
      p_question: question,
      p_latency_ms: latency_ms,
    }));
  }
  return json({ error: "not_found" }, 404);
});
