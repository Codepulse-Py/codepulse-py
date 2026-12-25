"""How many depths did a statement run at, for every indentation candidate?

    python scripts/indentation_depths.py

Replays the raw sessions (read only) and writes data/indentation_depths.csv, which
``scripts/score_v2.py --indentation-rule`` reads. The file holds no student code.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotation.moves import depths_tried  # noqa: E402
from scripts.annotate import SAMPLE, build_content  # noqa: E402

OUT = ROOT / "data" / "indentation_depths.csv"


def main() -> int:
    warnings.simplefilter("ignore")
    sample = pd.read_csv(SAMPLE, keep_default_na=False, dtype={"cohort": str})
    sample = sample[sample.detector == "indentation_scope"]
    rows = [(c["item_id"], depths_tried(c["states"])) for c in build_content(sample)]
    pd.DataFrame(sorted(rows), columns=["item_id", "depths"]).to_csv(OUT, index=False)
    print(f"{len(rows)} candidates, {sum(d > 1 for _, d in rows)} with two depths or more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
