# Story-Video Pipeline

Story-to-video pipeline built on the [Locus agent SDK](https://locusagents.ai/api/), plus a ChromaDB-backed action+outfit RAG subsystem.

## Layout

```
attempt-1/
├── pyproject.toml                 # project metadata, deps, console scripts
├── requirements.txt               # `-e .` shim for pip -r requirements.txt
├── README.md
├── SPEC-V3.md                     # story-video pipeline spec (current, incl. h3-prompts format)
├── SPEC-V2.md                     # superseded spec (obsolete)
├── SPEC-V1.md                     # superseded spec (obsolete)
├── H3-RESEARCH.md                 # MiniMax H3 I2VA prompt research (source for SPEC-V3 section 6)
├── prompts/                       # LLM prompt templates (RISCOREG)
│   ├── parse-story.md
│   ├── scenes.md
│   ├── scene-beats.md
│   ├── rag-ingest.md
│   └── h3-prompts.md
├── src/
│   └── story_video_pipeline/
│       ├── cli.py                 # `story-video-pipeline` / `python -m story_video_pipeline`
│       ├── config.py              # Magnitude endpoint/model defaults
│       ├── llm.py                 # shared Locus model resolution (Magnitude / OpenAI-compatible)
│       ├── pipeline.py            # PipelineContext + StoryVideoPipeline
│       ├── prompts.py             # prompt loading + runtime input builders
│       ├── rag_entries.py         # Stage 1: derive CSV entries from coverage artifacts
│       ├── steps/                 # parse-story, scenes, scene-beats, coverage-segments,
│       │                          # rag-prep, rag-ingest, h3-render-plan, h3-prompts
│       ├── schemas/               # Pydantic artifact schemas
│       └── rag/                   # RAG store: ingest, hybrid search, validation, authoring
├── data/
│   ├── stories/
│   │   └── rice-fields/           # ONE story folder holds everything for that story
│   │       ├── story.txt
│   │       ├── jsons/             # parse-story, scenes, scene-beats, coverage-segments, render-plan, h3-prompts
│   │       └── rag_docs/          # to_be_ingested.txt (CSV queue) + authored <doc>.md files
│   └── chroma_rag/                # shared RAG store (Chroma + BM25), NOT per story (generated)
├── tests/                         # smoke tests (plain Python, no pytest required)
└── temp/                          # scratch space (gitignored)
```

Every file produced for a story (JSON artifacts, RAG queue, authored RAG docs) stays inside `data/stories/<story>/`. The **one exception is the RAG store**: it is shared across stories at `data/chroma_rag/` (override with `RAG_CHROMA_DIR` or `--chroma-dir`).

## Install

```powershell
python -m pip install -e .
```

This installs the package from `src/` in editable mode and adds the console scripts `story-video-pipeline` and `story-video-rag`. `python -m story_video_pipeline` and `python -m story_video_pipeline.rag` work the same way.

Run commands from the project root: data paths default relative to the current working directory (`./data/...`).

## Story pipeline

```powershell
# Full chain up to the H3 prompts (parse-story ... coverage-segments -> rag-prep -> rag-ingest -> h3-render-plan -> h3-prompts)
python -m story_video_pipeline run --story-short-name rice-fields --up-to h3-prompts

# Individual steps
python -m story_video_pipeline parse-story --story-short-name rice-fields
python -m story_video_pipeline scenes --story-short-name rice-fields
python -m story_video_pipeline scene-beats --story-short-name rice-fields
python -m story_video_pipeline coverage-segments --story-short-name rice-fields   # rule-based, no LLM
python -m story_video_pipeline rag-prep --story-short-name rice-fields           # Stage 1: CSV queue
python -m story_video_pipeline rag-ingest --story-short-name rice-fields         # Stage 1: author + ingest
python -m story_video_pipeline h3-render-plan --story-short-name rice-fields     # Stage 2: render units (deterministic, no RAG)
python -m story_video_pipeline h3-prompts --story-short-name rice-fields         # Stage 2: RAG grounding + H3 prompt per unit

# Rating / delivery-mode parameters
python -m story_video_pipeline h3-prompts --story-short-name rice-fields --rating sfw --mode weary
python -m story_video_pipeline h3-prompts --story-short-name rice-fields --content-rating nsfw --delivery-mode sensual  # legacy aliases
```

Story folders live under `data/stories/` by default (`--base-dir` overrides). Each folder holds `story.txt` plus everything the pipeline produces for that story: `jsons/*.json`, `rag_docs/to_be_ingested.txt`, and `rag_docs/<doc>.md`. The RAG store is shared at `data/chroma_rag/`.

`run --up-to` reruns every step up to the named one (`parse-story`, `scenes`, `scene-beats`, `coverage-segments`, `rag-prep`, `rag-ingest`, `h3-render-plan`, `h3-prompts`). Single-step subcommands overwrite only their own artifact. Pass `--force-rag-ingest` to re-author existing RAG docs, `--docs-dir` / `--chroma-dir` to override the RAG locations, and (for `h3-prompts` / `run`) `--top-k` (default 5) and `--mode <delivery-mode>` to override the per-unit delivery-mode classifier. `--rating {sfw,nsfw}` (alias `--content-rating`, default `nsfw`) works on every subcommand: it is the story content rating and the fallback unit rating for render units without a linked CSV row. `--mode` is accepted on `h3-prompts` and `run` only; it must belong to each unit's rating branch (invalid values abort before any LLM call). Precedence for a unit's search rating: linked CSV row `rating` first, then `--rating`.

## RAG bridge (Stage 1 -> Stage 2)

Story files live inside the story folder; the RAG store is shared:

```
data/stories/<story>/
├── jsons/coverage-segments.json
├── rag_docs/
│   ├── to_be_ingested.txt                 # rag-prep (deterministic): CSV queue
│   └── <doc>.md                           # rag-ingest (LLM): authored action+outfit docs
├── jsons/render-plan.json                 # h3-render-plan: render units (structural, no RAG)
└── jsons/h3-prompts.json                  # h3-prompts: H3 prompt + rag_grounding per unit

data/chroma_rag/                           # shared RAG store: Chroma + BM25 (NOT per story)
```

**Stage 1 — `rag-prep`.** Reads `jsons/parse-story.json`, `jsons/scenes.json`, `jsons/scene-beats.json`, and `jsons/coverage-segments.json`, and writes `<story>/rag_docs/to_be_ingested.txt`. Each row is one deduplicated action+outfit specification derived from a shot's covered beats:

| Column | Meaning |
| --- | --- |
| `entry_id` | stable row id (`<story>-rag-NN`) |
| `story_short_name` | story that produced the row |
| `gender` | inferred subject gender (`female` / `male` / `person`) — `rag-ingest` input |
| `action` | action phrase from the beat description (character name stripped, environment folded in) |
| `clothing` | wardrobe description for the character in that beat |
| `rating` | content rating (`sfw` / `nsfw`) |
| `environment` | location name (e.g. `Rice Fields`, `House`) |
| `subject` | character display name |
| `character_id`, `shot_ids`, `segment_ids`, `beat_ids` | provenance (`;`-separated lists) |
| `query` | ready-to-use hybrid search query (`<action> <clothing> <rating> normal`) |
| `doc_name` | filled in by `rag-ingest` once the document is authored (reused on rerun) |

Rows for other stories in the same CSV are preserved when a story is re-prepped.

**Stage 1 — `rag-ingest`.** Consumes `<story>/rag_docs/to_be_ingested.txt` and runs the LLM authoring prompt (`prompts/rag-ingest.md`) per pending row, structurally parses the Markdown, writes the authored document to `<story>/rag_docs/<doc>.md`, and ingests it via `ingest_document(..., validate=False)` into the shared store at `data/chroma_rag/` (Chroma + BM25) — no interactive review. Rows whose `doc_name` already points at an existing Markdown file are re-ingested without calling the LLM (use `--force` to re-author). One bad row never aborts the batch.

**Stage 2 — `h3-render-plan`.** Deterministic and RAG-free. Builds one H3 render unit per coverage shot (`<story>/jsons/render-plan.json`, SPEC-V3 §3.5): `render_unit_id`, `shot_id`, `order`, `duration` (the shot's duration band), `mode`, `continuity_anchor`, `character_wardrobe_refs` (resolved from the covered beats), `reference_inputs`, grid-aligned `effective_duration_seconds`, and `prompt_ref` (forward reference to `h3-prompts.json#<render_unit_id>`). It reads only `scene-beats.json` and `coverage-segments.json` and does not open the RAG store or the CSV queue. Hybrid RAG search (rating + delivery-mode filters, parent expansion) runs in the `h3-prompts` step, where the hits become prompt text and are recorded on the prompt entry under `rag_grounding` (SPEC-V3 §3.6 / §6).

**Stage 2 — `h3-prompts`.** Writes `<story>/jsons/h3-prompts.json` (SPEC-V3 §3.6 / §6): one entry per render unit. Before any LLM call, each unit gets a **delivery mode** — distinct from the render-unit `mode` — chosen deterministically from the covered beats' action/dialogue inside the SFW or NSFW mode branch matching the unit rating (default `normal` when ambiguous), or forced with `--mode` (alias `--delivery-mode`; validated against each unit's rating branch). For every linked CSV row (`shot_ids` / `beat_ids`), `hybrid_search(query, rating=<unit rating>, mode=<delivery mode>, k=--top-k, expand=True)` runs against the shared store; hits, parent doc names, and the chosen `mode` are recorded under `rag_grounding` (an empty store or a failed/zero-hit query records an explicit `error` and never aborts the batch; an unlinked unit records `entry_id: null` with an explanatory error). One LLM call per unit (`prompts/h3-prompts.md`, `reasoning_effort=none`) returns the field bodies (`H3PromptDraft`); the step compiles the canonical H3 prompt (`subject_definitions:` + the three core fields for `text` units; the literal I2VA alignment line + `<Picture 1>` anchoring + `anchor_prompt` for `image` / `continue_from_previous`), enforces gates G1–G8 (format, segment coverage, continuity, camera vocabulary, audio placement, grounding, register/rating, reference), retries once with the gate errors on failure, and rejects `reference` mode up front. Any remaining gate failure raises before `h3-prompts.json` is written.

`--docs-dir` and `--chroma-dir` are optional overrides for the RAG steps (`rag-prep`, `rag-ingest`, `h3-prompts`, `run`). By default `docs_dir` resolves inside the story folder (`<story>/rag_docs`) while `chroma_dir` resolves to the shared store (`./data/chroma_rag`, or `RAG_CHROMA_DIR`).

## RAG store

The standalone `rag` CLI operates on the shared store (`data/chroma_rag/`, optional `RAG_CHROMA_DIR`) and its own default docs dir (`data/rag_docs/`, optional `RAG_DOCS_DIR`); story-scoped RAG work uses the `story_video_pipeline` commands above, keeping story docs inside `<story>/rag_docs/` and only the store shared.

```powershell
python -m story_video_pipeline.rag validate
python -m story_video_pipeline.rag ingest
python -m story_video_pipeline.rag batch-ingest [--dry-run] [--limit N] [--force]   # shared queue only
python -m story_video_pipeline.rag search "saree pallu lift" --rating nsfw --mode teasing
python -m story_video_pipeline.rag stats

# LLM-authored document -> review -> ingest (--rating and --mode are required)
python -m story_video_pipeline.rag author --gender female `
  --action "she urinates wearing saree" `
  --clothing "Telangana silk-cotton saree" --rating nsfw --mode erotic
```

Shared docs default to `data/rag_docs/`; the shared store defaults to `data/chroma_rag/` (rebuildable from the docs via `ingest`).

`--rating` / `--mode` are required; `--gender` / `--action` / `--clothing` are optional. `--mode` must be one of the parser's configured mode tags (`normal`, `playful`, `seducing`, `erotic`, `explicit` — the taxonomy in `src/story_video_pipeline/rag/config.py`). With `--short-story-name NAME`, docs default to `data/stories/NAME/rag_docs` and any missing generation inputs are filled from the story's `to_be_ingested.txt` queue (the row's `doc_name` is stamped after approval):

```powershell
python -m story_video_pipeline.rag author --short-story-name the-urge --rating nsfw --mode erotic
```

`rag author` sends `reasoning_effort: "none"` by default so the model writes the document directly instead of spending its output budget on hidden reasoning (Magnitude's server default is `high`). Override with `--reasoning-effort low|high|xhigh` or `--reasoning-effort server` for the server default; `MAGNITUDE_REASONING_EFFORT` changes the default.

`rag author` / `ingest_by_llm` / `batch-ingest` skip the §9 validation gates (both for review and for ingestion) because the model's generated zone vocabulary cannot be constrained to the fixed zone list; only structural parse errors block ingestion. `rag validate` and the plain `rag ingest` command still enforce the full §9 gates.

## LLM backend (Magnitude)

All LLM calls default to a Magnitude server (OpenAI-compatible at `http://<host>:10100/inference/v1`, routed through Locus's `openai-compatible` provider):

| Setting | Default | Override |
| --- | --- | --- |
| model | Qwara Qwen4-35B IQ1_S Magnitude model | `STORY_VIDEO_MODEL` or `--model` |
| endpoint | `http://192.168.0.109:10100/inference/v1` | `MAGNITUDE_BASE_URL` or `--base-url` |
| API key | key saved in `~/.config/opencode/opencode.json` for the endpoint; none for loopback | `MAGNITUDE_API_KEY` or `--api-key` |

Local Magnitude service (no key needed):

```powershell
python -m story_video_pipeline parse-story --story-short-name rice-fields `
  --base-url http://127.0.0.1:10100/inference/v1
```

Other Locus providers still work by passing a `provider:model` string, e.g. `--model lmstudio:qwen3.5-4b-aggressive`.

## Other environment overrides

| Variable | Purpose | Default |
| --- | --- | --- |
| `STORY_VIDEO_STORIES_DIR` | story workspace root | `./data/stories` |
| `STORY_VIDEO_PROMPTS_DIR` | prompt template folder | `<project>/prompts` |
| `RAG_DOCS_DIR` | standalone `rag` CLI docs dir (story pipeline uses `<story>/rag_docs`) | `./data/rag_docs` |
| `RAG_CHROMA_DIR` | shared RAG store dir used by all story steps and the `rag` CLI | `./data/chroma_rag` |
| `RAG_EMBED_BACKEND` | `chroma` (offline MiniLM) or `openai` | `chroma` |
| `RAG_EMBED_BASE_URL` / `RAG_EMBED_MODEL` / `RAG_EMBED_API_KEY` | OpenAI-compatible embeddings | — |
| `MAGNITUDE_REASONING_EFFORT` | default effort for `rag author` (`none` = no hidden reasoning; `server` = omit) | `none` |

## Tests

```powershell
python tests\test_smoke.py
```
