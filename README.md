# codepulse-py
Real-time misconception detection and adaptive interention for introductory Python, fusing keystroke behviour and AST structure with a fine-tuned Qwen2.5-Coer-7B (SLIIT SE4012 final-year research).


## Layout

| Path | Purpose |
|---|---|
| `data/` | Raw ProgSnap2 datasets (`data/raw/`, git-ignored), labels, synthetic snippets |
| `detectors/` | Behaviour-state labeller and AST misconception detectors |
| `features/` | Sliding-window feature extraction |
| `models/` | Baselines, fine-tuning and serving (`models/serving/`) |
| `backend/` | FastAPI + Socket.IO API |
| `frontend/` | React + TypeScript + Monaco editor; `frontend/platform/` is the full platform |
| `supabase/` | Database and functions of the platform |
| `sandbox/` | Isolated CPython 3.11 code runner |
| `eval/` | Replay harness and evaluation stages |
| `docs/`, `scripts/` | Plan, write-ups and one-off tooling |

## The platform

Student editor with hints, instructor dashboard, accounts, courses and model connections, on
<http://localhost:5180>. Needs Docker, Node 24 and the Supabase CLI (see [docs/platform.md](docs/platform.md)):

```bash
scripts/platform.sh demo
```

## Development

Requires Python 3.11.

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest
```

The ingest tests need a throwaway PostgreSQL (their tables are dropped) and are skipped without one:

```bash
docker run -d --rm --name ingest-test -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:15-alpine
TEST_DATABASE_URL=postgresql://test:test@127.0.0.1:55432/test pytest tests/test_ingest.py
```

## Data

The Edwards 2019 and 2021 CS1 keystroke datasets live under the git-ignored `data/raw/`. See [docs/data.md](docs/data.md) for setup, schema and known issues, then check your copy with:

```bash
python scripts/validate_data.py
```

Rebuild code states from the edit logs (see [docs/replay.md](docs/replay.md)):

```bash
python scripts/replay_cohort.py 2021
```

Open one student's rebuilt files in VS Code:

```bash
python scripts/export_snapshot.py 2021 Student1 Assign10 --open
```

The 2021 students are divided into five frozen cross-validation folds in
[data/folds.json](data/folds.json) (see [docs/data.md](docs/data.md)). Check that they still
match the raw data with:

```bash
python scripts/make_folds.py
```

Flag candidate misconception patterns in a code state (see [docs/detectors.md](docs/detectors.md)):

```python
from detectors import analyse

analyse("def add(x, items=[]):\n    items.append(x)\n").findings
```

Count candidate misconception episodes in both cohorts (RQ1, see [docs/rq1.md](docs/rq1.md)):

```bash
python scripts/mine_candidates.py
```

Generate training-only synthetic windows for the rare misconceptions (see [docs/synthetic.md](docs/synthetic.md)):

```bash
python scripts/make_synthetic.py
```

Extract 30 s / 10 s window features with behavioural states (see [docs/features.md](docs/features.md) and [docs/states.md](docs/states.md)):

```bash
python scripts/extract_features.py
```

Validate synthetic windows against real data (the panel's check; see [docs/synthetic_validation.md](docs/synthetic_validation.md)):

```bash
python scripts/validate_synthetic.py run
```

Manually verify candidates in a local labelling tool (see [docs/annotation.md](docs/annotation.md)):

```bash
python scripts/annotate.py prepare && python scripts/annotate.py serve --annotator A
```

## Running the stack

```bash
docker compose up --build
```

Starts `api` (:8000), `frontend` (:5173), `postgres:15` (:5432), `redis:7` (:6379), `sandbox`, `worker` and a CPU `vllm` stand-in (:8200). The `api` service stores live keystroke events (see [docs/ingest.md](docs/ingest.md)); `sandbox` runs student programs with no network access (see [docs/sandbox.md](docs/sandbox.md)). `frontend` is the student editor, at <http://localhost:5173> (see [docs/editor.md](docs/editor.md)). `worker` looks for misconceptions every 10 s while students work (see [docs/pipeline.md](docs/pipeline.md)) and gives hints in five levels (see [docs/interventions.md](docs/interventions.md)). The instructor dashboard is at <http://localhost:5173/instructor.html> once an access code is set (see [docs/dashboard.md](docs/dashboard.md)). `vllm` is still a stub. Copy `.env.example` to `.env` to override database credentials.
