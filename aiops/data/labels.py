"""Ground truth and splits. ONLY for evaluation and for training code that is
restricted to the train split - never imported by the online pipeline
(detection / correlation / RCA / agent / API)."""
from __future__ import annotations

from functools import lru_cache

import pandas as pd

from aiops import config


@lru_cache(maxsize=1)
def labels() -> pd.DataFrame:
    df = pd.read_csv(config.COMBINED_DIR / "combined_evaluation_labels.csv")
    return df.set_index("combined_case_id", drop=False)


@lru_cache(maxsize=1)
def split_of() -> dict[str, str]:
    out = {}
    for split in config.SPLITS:
        for cid in pd.read_csv(config.SPLITS_DIR / f"{split}_cases.csv")["combined_case_id"]:
            out[cid] = split
    return out


def cases_in(split: str, sources: list[str] | None = None) -> list[str]:
    ids = [c for c, s in split_of().items() if s == split]
    if sources:
        lab = labels()
        ids = [c for c in ids if lab.loc[c, "source_dataset"] in sources]
    return sorted(ids)


def label(case_id: str) -> dict:
    return labels().loc[case_id].to_dict()


def fault_family(case_id: str) -> str | None:
    """RE1/RE2 documented fault types only; RE3 codes are undocumented -> None."""
    ft = label(case_id)["fault_type"]
    return None if str(ft).startswith("UNDOCUMENTED") else ft
