# All dataset variants: inventory and projects

Generated 2026-11-27 by `python -m aiops.projects setup` from the actual files (archives hashed and CRC-checked 2026-11-27T08:54:49+00:00). Regenerate with the same command.

## Summary

- Dataset families: RE1, RE2, RE3
- Distinct variants: **9** (RE1-OB, RE1-SS, RE1-TT, RE2-OB, RE2-SS, RE2-TT, RE3-OB, RE3-SS, RE3-TT)
- Original project: `PRJ-d0c534fe80` (AI Incident Response Engineer, unchanged)
- Dataset-variant projects: **9** (one per variant)

## Source archives

| Archive | Variant | Size | Entries | Integrity | Duplicate of | Role |
|---|---|---|---|---|---|---|
| `LS/RE1-OB.zip` | RE1-OB | 30 MB | 401 | ok | none | source archive |
| `LS/RE1-SS.zip` | RE1-SS | 75 MB | 526 | ok | none | source archive |
| `LS/RE1-TT.zip` | RE1-TT | 267 MB | 526 | ok | none | source archive |
| `LS/RE3-OB.zip` | RE3-OB | 182 MB | 251 | ok | none | source archive |
| `LS/RE3-SS.zip` | RE3-SS | 97 MB | 241 | ok | none | source archive |
| `LS/RE3-TT.zip` | RE3-TT | 231 MB | 221 | ok | none | source archive |
| `RE2-OB/RE2-OB/checkoutservice_cpu/multi-source-data.zip` | RE2-OB | 12 MB | 10 | ok | none | part of an extracted copy |
| `RE2-OB.zip` | RE2-OB | 1,136 MB | 1214 | ok | none | source archive |
| `RE2-SS.zip` | RE2-SS | 234 MB | 931 | ok | none | source archive |
| `RE2-TT.zip` | RE2-TT | 2,672 MB | 1201 | ok | none | source archive |

Extracted folders found: `RE2-OB/`. They are partial extractions of the archive with the same name (not separate variants), so no project was created for them.

## Variants, modalities and records

| Variant | Project | Cases (train/val/test) | Metrics rows | Log rows | Trace rows | Label rows | Missing |
|---|---|---|---|---|---|---|---|
| RE1-OB | `PRJ-053a9c676a` RE1-OB · Online Boutique | 125 (75/25/25) | 228,010 | 0 | 0 | 125 | logs, traces |
| RE1-SS | `PRJ-03eb308f1a` RE1-SS · Sock Shop | 125 (75/25/25) | 95,410 | 0 | 0 | 125 | logs, traces |
| RE1-TT | `PRJ-66a923498b` RE1-TT · Train Ticket | 125 (75/25/25) | 427,323 | 0 | 0 | 125 | logs, traces |
| RE2-OB | `PRJ-0e6d85065a` RE2-OB · Online Boutique | 91 (55/18/18) | 165,162 | 9,018 | 191,313 | 91 | none |
| RE2-SS | `PRJ-d50bf9c498` RE2-SS · Sock Shop | 90 (54/18/18) | 171,133 | 512,431 | 0 | 90 | traces |
| RE2-TT | `PRJ-75dba51fa3` RE2-TT · Train Ticket | 90 (54/18/18) | 811,629 | 10,299 | 180,000 | 90 | none |
| RE3-OB | `PRJ-1e86e55c07` RE3-OB · Online Boutique | 30 (18/6/6) | 50,666 | 42,523 | 91,617 | 30 | none |
| RE3-SS | `PRJ-1c643da8b0` RE3-SS · Sock Shop | 30 (17/6/7) | 61,637 | 160,561 | 0 | 30 | traces |
| RE3-TT | `PRJ-2ba816485a` RE3-TT · Train Ticket | 30 (17/5/8) | 278,554 | 17,196 | 60,000 | 30 | none |

## Possible duplicate trials inside archives

Cases of the same variant with the same root-cause service, fault code and injection time (so probably the same experiment exported twice). They are kept, because they are part of the original project's 736 cases and its published results; they are listed so that analyses can account for them.

| Variant | Cases | Injection time (UTC) |
|---|---|---|
| RE2-OB | `RE2-OB__checkoutservice_cpu__1`, `RE2-OB__checkoutservice_cpu__multi-source-data` | 2024-01-15T21:36:06+00:00 |

## Where the files are

- Per-variant files: `artifacts/projects/<project id>/files/<file id>` (names and categories in the project's Datasets tab; storage is never named after user input). Not in git (`artifacts/projects/` is ignored).
- Source archives: unchanged at the paths above; each project links to its archive with size, entry count, integrity and SHA-256.
- Combined dataset they were cut from: `dataset_pipeline/data/combined/`; full-resolution per-variant files: `dataset_pipeline/data/processed/<variant>/`.

## Limitations

- Metrics files are 1-minute resampled; log files contain anomalous/error lines only (see the combination report).
- RE1 has no logs or traces; Sock Shop (RE2-SS, RE3-SS) has no usable traces. No data was created for missing modalities.
- RE3 fault codes are undocumented; RE3 labels give the root-cause service but no fault type.
- Variant projects analyse only their own cases and keep their own incidents, history and past-incident retrieval, but they use the shared detection/RCA models trained once on the train split of all variants (per-variant retraining is not implemented; RE3 variants have about 18 training cases each). Runbooks and application notes are shared general knowledge.
