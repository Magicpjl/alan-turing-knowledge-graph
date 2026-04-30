# Data Layout

The Turing KG repository now follows a layered data layout inspired by `career-kg`.

## Current Stable Inputs

- `source_docs.jsonl`
  - normalized source documents consumed by the extractor today
- `local_seed_entities.yml`
  - local seed taxonomy used to bootstrap entity space
- `gold/`
  - labeled evaluation sets for precision, linking, sameAs, mention detection, and NIL

## Layered Directories

- `raw/`
  - immutable upstream captures such as archive snapshots, scraped pages, export dumps, or manual evidence collections before cleanup
- `staging/`
  - cleaned documents, section splits, mention candidates, and intermediate normalization products
- `canonical/`
  - durable fact candidates, review queues, or curated records that should survive across multiple runs
- `runtime/`
  - compiled corpora meant to feed repeated experiments or serving-style runs

## Ownership Rule

Do not drop new source material straight into `outputs/`. Put new evidence into `raw/` first, normalize into `staging/`, decide what should become durable in `canonical/`, and only then compile or run into `outputs*/`.
