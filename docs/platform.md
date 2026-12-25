# The platform

CodePulse-Py as one web application: students write Python and get hints, instructors run courses and
see the results, and administrators connect the models. It runs on this computer today. It is built so
that it can move to GitHub Pages and a free Supabase project without changes to the code.

## Running it on this computer

Needs Docker, Node 24 and the [Supabase CLI](https://supabase.com/docs/guides/local-development).

```bash
scripts/platform.sh demo
```

| Address | What |
|---|---|
| <http://localhost:5180> | the platform |
| <http://localhost:54323> | the database (Supabase Studio) |
| <http://localhost:54324> | e-mails that would have been sent, such as password resets |

`demo` adds a made-up course with an administrator, an instructor and six students. Their addresses
and the password are at the top of [`scripts/platform_demo.py`](../scripts/platform_demo.py). Leave
`demo` out to start without them. `scripts/platform.sh stop` stops the database and keeps the data;
`supabase db reset` empties it.

It can run beside the Docker Compose stack: the ports are different.

## Who can do what

| Role | Pages |
|---|---|
| Everybody | landing page, **Try the editor** without an account |
| Student | courses (join with a code), work on assignments, own progress and hints, profile, consent |
| Instructor | own courses, assignments, dashboard, one page for each student, work handed in |
| Administrator | everything an instructor has, people and roles, models |

New accounts are students. Someone who teaches asks for an instructor account, and an administrator
confirms it. The first administrator is made in the database:

```sql
update public.profiles set role = 'admin'
where id = (select id from auth.users where email = '...');
```

## How it works

```mermaid
flowchart LR
  subgraph browser [Student's browser]
    editor[Editor] --> recorder[Recorder]
    recorder --> detectors["Detectors, episodes, hint ladder<br>(Python in the browser)"]
    runner["Program runner<br>(Python in the browser)"]
  end
  subgraph supabase [Supabase]
    db[(PostgreSQL)]
    gateway[gateway]
    api[model-api]
  end
  recorder -->|events| db
  detectors -->|patterns found| gateway
  gateway -->|label, question| detectors
  gateway --- db
  api --- db
  gateway -->|asks| public["Model with an address<br>(vLLM, chat API)"]
  colab["Model without an address<br>(Colab)"] -->|collects questions,<br>posts answers| api
```

GitHub Pages only serves files, so there is no place for the FastAPI server, Redis and the sandbox of
the Compose stack. The work they do is divided differently here:

| Compose stack | Platform |
|---|---|
| FastAPI, Socket.IO ingest | database functions (`store_events`), with the same rules: exactly once, no gaps |
| Redis queue and worker | the student's browser runs `backend/worker/analysis.py` and `ladder.py` themselves |
| Sandbox container | Python in a web worker, a new one for every run, stopped after 10 seconds |
| `LLM_URL` | the models that an administrator connects, one of them active |
| `INSTRUCTOR_TOKEN` | accounts with roles |

**The Python code is not copied.** The page contains the project's own files
(`detectors/`, `features/`, `mining/`, `backend/worker/`) and runs them with
[Pyodide](https://pyodide.org), through `frontend/platform/python/page.py`.
`tests/test_platform_page.py` checks that they need nothing a browser does not have.

### What a program can do

A student's program runs in the student's own browser, so it can only affect that student. The page
still removes network and storage access from the worker, so that a program that someone was talked
into running cannot use their account. A program that should be graded has to be run again elsewhere:
a student controls what happens in their own browser, including the results that their page reports.

## Recording and consent

Students are asked before their first assignment. The answer holds for the account.

| | With consent | Without |
|---|---|---|
| Write, run, save and hand in programs | yes | yes |
| Hints | yes, from the active model | yes, from the rule checks, in the browser only |
| Keystrokes, detections and hints stored | yes | no |
| Appears in the instructor's results | yes | no, only the work handed in |

An instructor sees results and hints **by name**, and the work that was handed in. An instructor does
not see keystrokes or drafts. **Withdraw and delete** on the profile page deletes every recorded
session with its events, detections and hints.

> The text in `Consent.tsx` is a draft and needs approval. Its version (`platform-2026-12a`) is also in
> the database (`private.consent_version()`); a new text needs a new version in both, and then everyone
> is asked again.

## Connecting models

**Administration > Models.** One model is active. It decides which of the patterns are misconceptions,
and every answer keeps the name of the model that gave it, so results of different models can be told
apart.

| Kind | For | What is needed |
|---|---|---|
| Rule checks | before there is a model | nothing: built in |
| vLLM server | the fine-tuned model on a server with an address | address, model name, API key |
| Chat API | any OpenAI-compatible model | the same; it names one label and gives no probability |
| Queue | a model without an address, such as on Colab | an API key made on this page |

- **Test connection** asks about a made-up case with a known answer.
- An answer counts when its confidence reaches the model's own threshold.
- Indentation patterns are answered by the rule in every case (see [finetune_v2.md](finetune_v2.md)).
- When a model does not answer, the question waits and is asked again. The administrator sees the
  last problem.
- Keys are stored encrypted (Supabase Vault) and never shown again. Student code is only sent over
  HTTPS, or to this computer.

For a vLLM server on this computer the address is `http://host.docker.internal:<port>/v1`, because the
functions run in a container. The model stub of the Compose stack is
`http://host.docker.internal:8200/v1` with the model name `qwen3.5-9b-stub`.

### A model on Colab

It makes outgoing requests only, so it needs no tunnel and no public address.

1. Add a model of the kind *Queue*, create a key, and choose **Use this model**.
2. Next to the vLLM server (see [serving.md](serving.md)):

   ```bash
   export MODEL_KEY=cpk_...
   python -m scripts.model_worker --api https://<project>.supabase.co/functions/v1/model-api \
       --llm http://localhost:8000/v1 --model codepulse
   ```

Colab can only reach the hosted project, not the one on this computer. Any other program can do the
same with the three requests in [model_api.yaml](model_api.yaml).

## Security

Browsers talk to the database directly, so the rules are in the database
([migration](../supabase/migrations)) and not in the page:

- row level security on every table, and only the needed columns granted to each role;
- everything that must hold together goes through functions that check the caller;
- detections are written by the server only;
- nobody can change their own role.

`tests/test_platform_db.py` checks these rules as each role, in an ordinary PostgreSQL.
`tests/test_platform_live.py` checks the functions on the running local Supabase:

```bash
PLATFORM_LIVE=1 pytest tests/test_platform_live.py
```

## Hosting it later

`npm run build:platform` writes the whole site to `frontend/dist-platform`. It uses the project named
by `VITE_SUPABASE_URL` and `VITE_SUPABASE_KEY` (the publishable key, which is meant to be public). The
files work in any folder of any web server, so GitHub Pages is possible. Open points, in this order:

1. **Approval.** Real students' work would be stored at Supabase. This needs the approved consent text
   and ethics approval first.
2. **Database.** `supabase link`, `supabase db push` and `supabase functions deploy` set up the project.
3. **E-mail.** Supabase's built-in e-mail only reaches the project's team members, a few per hour. For
   students, connect an SMTP service, or switch off e-mail confirmation and do without resets.
4. **Addresses.** Set the site's address in Supabase (Authentication > URL Configuration).
5. **Limits of the free plan.** 500 MB of database: events are stored in batches to save room, and an
   export should be made regularly. A project without use is paused after a week.
