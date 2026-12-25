import { useState } from "react";
import { call, FUNCTIONS, type Profile, type Role, testModel, type TestResult } from "../api.ts";
import { Act, Form, Show, Tabs, text, Tiles, useLoad, when } from "../ui.tsx";

type Person = Profile & { email: string };
type Kind = "rules" | "vllm" | "chat" | "queue";
interface Model {
  id: string;
  name: string;
  kind: Kind;
  base_url: string;
  model_name: string;
  threshold: number;
  active: boolean;
  has_secret: boolean;
  answers: number;
  last_answer_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  keys: { id: string; name: string; prefix: string; created_at: string; last_used_at: string | null }[];
}
interface Models {
  waiting: number;
  oldest_waiting: string | null;
  answered_24h: number;
  latency_ms: number | null;
  models: Model[];
}

function People({ me }: { me: Profile }) {
  const page = useLoad(() => call<Person[]>("admin_people"));
  const [find, setFind] = useState("");
  return (
    <Show of={page}>
      {(all) => {
        const shown = all.filter((p) => `${p.full_name} ${p.email}`.toLowerCase().includes(find.toLowerCase()));
        return (
          <>
            <label className="find">Find a person<input value={find} onChange={(e) => setFind(e.target.value)} /></label>
            <div className="scroll">
              <table className="list">
                <thead><tr><th>Name</th><th>E-mail</th><th>Role</th><th>Joined</th></tr></thead>
                <tbody>
                  {shown.map((p) => (
                    <tr key={p.id}>
                      <th scope="row">{p.full_name}{p.wants_instructor && p.role === "student" && (
                        <span className="chip warn">Asks to be an instructor</span>
                      )}</th>
                      <td>{p.email}</td>
                      <td>{p.id === me.id ? "admin (you)" : <RoleChoice p={p} onChange={page.reload} />}</td>
                      <td>{when(p.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {shown.length === 0 && <p>Nobody found.</p>}
          </>
        );
      }}
    </Show>
  );
}

function RoleChoice({ p, onChange }: { p: Person; onChange: () => void }) {
  const [role, setRole] = useState<Role>(p.wants_instructor && p.role === "student" ? "instructor" : p.role);
  return (
    <span className="row">
      <select aria-label={`Role of ${p.full_name}`} value={role} onChange={(e) => setRole(e.target.value as Role)}>
        <option value="student">student</option>
        <option value="instructor">instructor</option>
        <option value="admin">admin</option>
      </select>
      {role !== p.role && (
        <Act className="primary" action={async () => { await call("admin_set_role", { p_person: p.id, p_role: role }); onChange(); }}
          confirm={role === "admin" ? `Make ${p.full_name} an administrator? They can then change every role and model.` : undefined}>
          Save
        </Act>
      )}
    </span>
  );
}

const KIND: Record<Kind, string> = {
  rules: "Built in: every pattern that lasts 30 seconds counts",
  vllm: "vLLM server: probability of each label (the fine-tuned model)",
  chat: "Any OpenAI-compatible chat API: names one label",
  queue: "Collects its questions here (Colab, or a GPU without a public address)",
};

function ModelForm({ m, onDone }: { m?: Model; onDone: () => void }) {
  const [kind, setKind] = useState<Kind>(m?.kind ?? "vllm");
  const address = kind === "vllm" || kind === "chat";
  return (
    <Form submit={m ? "Save" : "Add model"} done="Saved" action={async (d, form) => {
      const secret = String(d.get("secret") ?? "");
      await call("admin_save_model", {
        p_id: m?.id ?? null, p_name: text(d, "name"), p_kind: kind,
        p_base_url: address ? text(d, "base_url") : "", p_model_name: address ? text(d, "model_name") : "",
        p_threshold: Number(d.get("threshold")), p_secret: secret || null,
      });
      if (!m) form.reset();
      onDone();
    }}>
      <label>Name<input name="name" required maxLength={80} defaultValue={m?.name} placeholder="Qwen3.5-9B fine-tuned" /></label>
      <label>
        How it is connected
        <select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
          {(["vllm", "chat", "queue"] as Kind[]).map((k) => <option key={k} value={k}>{KIND[k]}</option>)}
        </select>
      </label>
      {address && (
        <>
          <label>
            Address
            <input name="base_url" type="url" required defaultValue={m?.base_url} placeholder="https://gpu.example.org/v1" />
            <small>Ends with /v1. It must use https, because student code is sent there.</small>
          </label>
          <label>Model name on that server<input name="model_name" required maxLength={200} defaultValue={m?.model_name} /></label>
          <label>
            API key
            <input name="secret" type="password" autoComplete="off" placeholder={m?.has_secret ? "Stored. Leave empty to keep it." : "If the server needs one"} />
            <small>Stored encrypted. It is never shown again, and it is removed when the address changes.</small>
          </label>
        </>
      )}
      <label>
        Confidence from which a pattern counts
        <input name="threshold" type="number" min="0" max="1" step="0.01" required defaultValue={m?.threshold ?? 0.75} />
      </label>
    </Form>
  );
}

function Keys({ m, onChange }: { m: Model; onChange: () => void }) {
  const [key, setKey] = useState("");
  return (
    <>
      <h3>Keys for this model</h3>
      {key && (
        <p className="draft">Copy this key now. It is not shown again.<br /><code className="secret">{key}</code></p>
      )}
      {m.keys.map((k) => (
        <p key={k.id} className="row">
          <span>{k.name} <code>{k.prefix}…</code> <span className="muted">last used {when(k.last_used_at)}</span></span>
          <Act className="quiet" confirm={`Revoke the key ${k.name}?`} action={async () => { await call("admin_revoke_key", { p_id: k.id }); onChange(); }}>Revoke</Act>
        </p>
      ))}
      <Form className="inline" submit="Create key" action={async (d, form) => {
        setKey(await call<string>("admin_create_key", { p_model: m.id, p_name: text(d, "name") }));
        form.reset();
        onChange();
      }}>
        <label>Name of the key<input name="name" required maxLength={80} placeholder="Colab notebook" /></label>
      </Form>
      <p className="muted">
        The model asks <code>{FUNCTIONS}/model-api</code>: <code>POST /jobs/claim</code> gives it the waiting questions, and{" "}
        <code>POST /jobs/&#123;id&#125;/result</code> takes the answer. The full description is in <code>docs/model_api.yaml</code>, and{" "}
        <code>scripts/model_worker.py</code> does it for a vLLM server.
      </p>
    </>
  );
}

function Test({ m }: { m: Model }) {
  const [result, setResult] = useState<TestResult | null>(null);
  return (
    <>
      <Act action={async () => { setResult(null); setResult(await testModel(m.id)); }}>Test connection</Act>
      {result && (
        <p role="status" className={result.ok ? "" : "error"}>
          {result.ok
            ? `✓ It answered ${result.label} (${Math.round(100 * result.probs[result.label])}%) in ${(result.latency_ms / 1000).toFixed(1)} s. The right answer for the example is int_division.`
            : `No answer: ${result.error}.`}
        </p>
      )}
    </>
  );
}

function ModelsTab() {
  const page = useLoad(() => call<Models>("admin_models"), "", 15_000);
  const act = (name: string, args: object) => async () => { await call(name, args); page.reload(); };
  return (
    <Show of={page}>
      {(d) => (
        <>
          <Tiles of={[["Waiting questions", d.waiting], ["Answered in 24 hours", d.answered_24h],
            ["Time to answer (p95)", d.latency_ms === null ? "–" : `${(d.latency_ms / 1000).toFixed(1)} s`],
            ["Oldest waiting", d.oldest_waiting ? when(d.oldest_waiting) : "–"]]} />
          <p className="lead">
            The detectors run in the student's browser. The active model decides which of their findings are misconceptions.
            Only one is active at a time. Each answer keeps the name of the model that gave it.
          </p>
          {d.models.map((m) => (
            <details className="card" key={m.id} open={m.active && m.kind !== "rules"}>
              <summary>
                <h2>{m.name}{m.active && <span className="chip good">Active</span>}</h2>
                <span className="muted">{m.answers} {m.answers === 1 ? "answer" : "answers"}</span>
              </summary>
              <p className="muted">{KIND[m.kind]}</p>
              {m.last_error && <p className="error">Last problem, {when(m.last_error_at)}: {m.last_error}</p>}
              <div className="row">
                {!m.active && <Act className="primary" action={act("admin_activate_model", { p_id: m.id })}>Use this model</Act>}
                {(m.kind === "vllm" || m.kind === "chat") && <Test m={m} />}
                {!m.active && m.kind !== "rules" && (
                  <Act className="danger" confirm={`Delete ${m.name}? Its answers stay.`} action={act("admin_delete_model", { p_id: m.id })}>Delete</Act>
                )}
              </div>
              {m.kind === "queue" && <Keys m={m} onChange={page.reload} />}
              {m.kind !== "rules" && <details><summary>Settings</summary><ModelForm m={m} onDone={page.reload} /></details>}
            </details>
          ))}
          <section className="card">
            <h2>Connect a model</h2>
            <ModelForm onDone={page.reload} />
          </section>
        </>
      )}
    </Show>
  );
}

export function Admin({ tab, me }: { tab: string; me: Profile }) {
  return (
    <>
      <h1>Administration</h1>
      <Tabs base="/admin" now={tab} tabs={[["", "People"], ["models", "Models"]]} />
      {tab === "models" ? <ModelsTab /> : <People me={me} />}
    </>
  );
}
