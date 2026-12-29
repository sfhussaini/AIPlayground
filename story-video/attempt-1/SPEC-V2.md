> **OBSOLETE — DO NOT USE.**
> This is **SPEC-V2**, superseded by [SPEC-V3.md](SPEC-V3.md).
> V3 keeps every V2 rule and adds the `h3-prompts` build specification
> derived from `H3-RESEARCH.md` (MiniMax H3 I2VA prompt format, field order,
> mode mapping, anchor prompts, validation gates).
> Kept for historical reference only.

# SPEC-V2: AI Story-to-Video Pipeline with MiniMax H3

**Version:** 2.0 (consolidated research)
**Supersedes:** `SPEC-V1.md` (obsolete)
**Status date:** 2026-12-28

Local-only pipeline. No cost analysis. No clip candidates or seed-selection stage. One render unit produces one clip.

---

## 0. What changed in V2

V2 keeps every rule from V1 (characters/locations first-class, wardrobe per beat, wardrobe change as cut point, rule-based shot planner, discrete duration menu, H3 grid) and consolidates the research findings from the current implementation:

1. **Step execution model is explicit: LLM-backed vs deterministic.**
   Only LLM-backed steps have RISCOREG prompt templates in `prompts/`:
   `parse-story.md`, `scenes.md`, `scene-beats.md`, `rag-ingest.md`.
   Deterministic steps have **no prompt** by design. In particular, **`coverage-segments` is a rule-based shot planner (section 4) and never calls an LLM, so there is no `prompts/coverage-segments.md`.** Adding one would contradict section 4.

2. **The RAG bridge is part of the canonical chain (Stage 1).**
   `rag-prep` (deterministic CSV queue) → `rag-ingest` (LLM authors one action+outfit document per queued row and ingests it). Story documents live inside `<story>/rag_docs/`; the RAG store is **shared** across stories at `data/chroma_rag/`.

3. **RAG search belongs to `h3-prompts`, not `h3-render-plan`.**
   `render-plan.json` is purely structural and matches section 3.5 exactly — no `rag_grounding` field.
   Hybrid RAG search runs per render unit at the start of `h3-prompts`, where the delivery mode is known (so the `mode` metadata filter is meaningful) and the hits are consumed to write prompt text (movement order, delivery mode wording, clothing/coverage continuity). The `rag_grounding` data model moves to the `h3-prompts` artifact (section 3.6).

4. **No 3-step camera pattern.**
   V1, the implementation, and the `riscor-minimax-prompt` skill define **no** "wide shot camera → any shot camera → wide shot camera" sandwich. The shot planner emits one `camera` object per shot (`setup`, `angle`, `movement`, `lens`); `h3-prompts` describes that shot's own camera in prose. A 3-step camera rule is **not adopted in V2** — it is listed as an open option in section 12.

5. **`h3-prompts` is not implemented yet.**
   `render-plan.json` currently emits `prompt_ref: "h3-prompts.json#<render_unit_id>"` as a forward reference. `h3-prompts`, `clips`, `edit-plan`, and `final.mp4` remain to be built (section 11).

6. **Conformance landed in code.**
   `h3-render-plan` has been updated to V2: it is deterministic and RAG-free (no store/CSV access, no `rag_grounding`, no `--top-k` / `--docs-dir` / `--chroma-dir`), matching schema 3.5. The RAG grounding models (`RagQueryResult`, `RagMatch`) now live in `schemas/h3_prompts.py` (schema 3.6). The `rag` CLI keeps the shared store usable until `h3-prompts` is built.

---

## 1. Terminology

| Term | Meaning | Decided at |
|---|---|---|
| **Story** | Complete narrative/script. | Input |
| **Character** | Identity-level entity: name, description, reference assets. No wardrobe. | **Parse story** |
| **Location** | Place-level entity: name, description, reference assets. | **Parse story** |
| **Scene** | Instance of characters + location + time + situation. References character_id and location_id. | Scene plan |
| **Beat** | Smallest meaningful story change: action, reaction, decision, reveal, dialogue turn. **No camera info.** Carries **wardrobe assignment** for each character present. | Beat extraction |
| **Coverage Segment** | Group of consecutive beats in one location/continuity block covered by multiple camera setups. | Coverage grouping |
| **Shot Spec** | One camera setup/angle/framing/movement covering a range of beats. | Coverage grouping |
| **Render Unit** | One MiniMax H3 generation unit. Integer duration **4–15 s**. Derived from a shot spec. Purely structural: no RAG hits. | Render plan |
| **RAG Entry** | One queued action+outfit specification derived from coverage artifacts (CSV row in `<story>/rag_docs/to_be_ingested.txt`). | `rag-prep` |
| **RAG Document** | Markdown action+outfit knowledge authored per RAG entry: outfit layers, step-by-step movement per delivery mode, per-step covered/exposed accounting. | `rag-ingest` |
| **Delivery Mode** | One of 20 modes (10 SFW + 10 NSFW) a RAG document describes an action in (e.g. `normal`, `commanding`, `teasing`, `sensual`). | `rag-ingest` / `h3-prompts` |
| **RAG Grounding** | Hybrid-search hits + parent documents fetched for one render unit's linked RAG entry; used to ground prompt text. | `h3-prompts` (planned) |
| **Clip** | Generated media file for one render unit. | Render |
| **Edit** | Ordering clips, cuts, audio alignment, final video. | Edit |

Key rules:

- Beat ≠ Coverage Segment. Beat is narrative; segment is a production/generation grouping.
- Shot Spec ≠ Clip. Shot spec is a plan; clip is generated media.
- Camera-angle change or cut = new Shot Spec.
- H3 limit = 15 s per generation. Longer shots split into multiple render units.
- No clip candidates, no seed-candidate selection. One render unit → one clip.
- **Characters and locations are defined once in `parsed-story.json`. Scenes, beats, coverage segments, and shot specs all reference them by ID.**
- **Wardrobe is not a character property. It is a per-beat assignment for each character present.**
- **A shot spec must not span a wardrobe change for the same character.** Wardrobe change is a cut point.
- **Deterministic steps never call an LLM and never load a RISCOREG prompt.**
- **RAG search happens in `h3-prompts` only** (pre-fetching in other steps is not part of V2).

---

## 2. Pipeline artifact chain

```text
<story>/story.txt
  → <story>/jsons/parse-story.json        # characters + locations + continuity            [LLM: parse-story.md]
  → <story>/jsons/scenes.json             # scenes reference character_id + location_id     [LLM: scenes.md]
  → <story>/jsons/scene-beats.json        # beats carry character_wardrobe[] per character  [LLM: scene-beats.md]
  → <story>/jsons/coverage-segments.json  # shot_specs[] reference beats; rule-based         [deterministic, no prompt]
  → <story>/rag_docs/to_be_ingested.txt   # Stage 1a: RAG CSV queue (action+outfit specs)   [deterministic, no prompt]
  → <story>/rag_docs/<doc>.md             # Stage 1b: authored action+outfit docs           [LLM: rag-ingest.md]
  → data/chroma_rag/                      # shared RAG store (Chroma + BM25), not per story [ingest]
  → <story>/jsons/render-plan.json        # H3-legal render_units[], each ≤15 s              [deterministic, no prompt]
  → <story>/jsons/h3-prompts.json         # one prompt per render unit + rag_grounding       [LLM: h3-prompts.md — PLANNED]
  → <story>/clips/                        # one generated clip per render unit               [PLANNED]
  → <story>/jsons/edit-plan.json          # timeline, cuts, audio                            [deterministic — PLANNED]
  → final.mp4                             # assembled video                                  [PLANNED]
```

Implemented today: stages through `render-plan.json` (7 CLI steps).
Planned: `h3-prompts`, `clips`, `edit-plan`, `final.mp4`.

---

## 3. JSON schemas

### 3.1 `parsed-story.json`

Characters and locations are identified here. Wardrobe is **not** here.

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "ParsedStory",
  "type": "object",
  "required": ["story_id", "title", "characters", "locations", "continuity", "scenes"],
  "properties": {
    "story_id": { "type": "string" },
    "title": { "type": "string" },
    "logline": { "type": "string" },
    "characters": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["character_id", "name"],
        "properties": {
          "character_id": { "type": "string" },
          "name": { "type": "string" },
          "description": {
            "type": "string",
            "description": "Identity-level description only. No wardrobe."
          },
          "reference_assets": {
            "type": "array",
            "items": { "type": "string" },
            "description": "Identity reference images/audio for the character."
          }
        }
      }
    },
    "locations": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["location_id", "name"],
        "properties": {
          "location_id": { "type": "string" },
          "name": { "type": "string" },
          "description": { "type": "string" },
          "reference_assets": {
            "type": "array",
            "items": { "type": "string" }
          },
          "notes": { "type": "string" }
        }
      }
    },
    "continuity": {
      "type": "object",
      "properties": {
        "style_id": { "type": "string" },
        "visual_style": { "type": "string" },
        "world_notes": { "type": "string" }
      }
    },
    "scenes": {
      "type": "array",
      "items": { "type": "string", "description": "scene_id reference" }
    }
  }
}
```

### 3.2 `scenes.json`

Scenes reference character_id and location_id. Scene-specific overrides live here.

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "Scenes",
  "type": "array",
  "items": {
    "type": "object",
    "required": ["scene_id", "order", "location_id", "time", "characters_present", "purpose", "beats"],
    "properties": {
      "scene_id": { "type": "string" },
      "order": { "type": "integer", "minimum": 1 },
      "location_id": {
        "type": "string",
        "description": "Reference to parsed-story.locations.location_id."
      },
      "time": { "type": "string" },
      "location_overrides": {
        "type": "object",
        "description": "Scene-specific location details: time of day, weather, set dressing.",
        "properties": {
          "time_of_day": { "type": "string" },
          "weather": { "type": "string" },
          "set_dressing": { "type": "string" }
        }
      },
      "characters_present": {
        "type": "array",
        "items": { "type": "string", "description": "character_id reference" }
      },
      "purpose": { "type": "string" },
      "continuity_ref": { "type": "string" },
      "beats": {
        "type": "array",
        "items": { "type": "string", "description": "beat_id reference" }
      }
    }
  }
}
```

### 3.3 `scene-beats.json`

Beats carry wardrobe assignment for each character present. Wardrobe is decided here, not earlier.

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "SceneBeats",
  "type": "array",
  "items": {
    "type": "object",
    "required": ["beat_id", "scene_id", "order", "beat_type", "description"],
    "properties": {
      "beat_id": { "type": "string" },
      "scene_id": { "type": "string" },
      "order": { "type": "integer", "minimum": 1 },
      "beat_type": {
        "type": "string",
        "enum": ["action", "dialogue", "reaction", "reveal", "transition"]
      },
      "description": { "type": "string" },
      "speaker": { "type": ["string", "null"] },
      "characters_present": {
        "type": "array",
        "items": { "type": "string", "description": "character_id reference" }
      },
      "action_tags": {
        "type": "array",
        "items": { "type": "string" }
      },
      "action_phase": {
        "type": ["string", "null"],
        "enum": ["setup", "action", "payoff", "settle", null]
      },
      "dialogue": { "type": ["string", "null"] },
      "location_id": { "type": "string" },
      "time": { "type": "string" },
      "character_wardrobe": {
        "type": "array",
        "description": "Wardrobe assignment for each character present in this beat. Required for every character_id listed in characters_present.",
        "items": {
          "type": "object",
          "required": ["character_id", "wardrobe_description"],
          "properties": {
            "character_id": { "type": "string" },
            "wardrobe_description": {
              "type": "string",
              "description": "Visible clothing/costume/props worn by the character in this beat."
            },
            "wardrobe_tags": {
              "type": "array",
              "items": { "type": "string" }
            },
            "reference_assets": {
              "type": "array",
              "items": { "type": "string" },
              "description": "Wardrobe-specific reference images."
            }
          }
        }
      }
    }
  }
}
```

Validation rule: for every `character_id` in `characters_present`, there must be a matching entry in `character_wardrobe`.

### 3.4 `coverage-segments.json`

Shot specs cover beats. Wardrobe is inherited through `covered_beats`. A shot spec must not span a wardrobe change for the same character. Produced by the deterministic rule-based shot planner (section 4) — **no LLM, no prompt**.

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "CoverageSegments",
  "type": "array",
  "items": {
    "type": "object",
    "required": ["coverage_segment_id", "scene_id", "location_id", "time", "beats", "shot_specs"],
    "properties": {
      "coverage_segment_id": { "type": "string" },
      "scene_id": { "type": "string" },
      "location_id": { "type": "string" },
      "time": { "type": "string" },
      "continuity_ref": { "type": "string" },
      "beats": {
        "type": "array",
        "items": { "type": "string" }
      },
      "shot_specs": {
        "type": "array",
        "items": {
          "type": "object",
          "required": ["shot_id", "order", "covered_beats", "shot_type", "camera", "duration_band"],
          "properties": {
            "shot_id": { "type": "string" },
            "order": { "type": "integer", "minimum": 1 },
            "covered_beats": {
              "type": "array",
              "items": { "type": "string" }
            },
            "shot_type": {
              "type": "string",
              "enum": ["wide", "medium", "close", "insert", "reaction", "establishing"]
            },
            "camera": {
              "type": "object",
              "required": ["setup", "angle", "movement"],
              "properties": {
                "setup": { "type": "string" },
                "angle": { "type": "string" },
                "movement": { "type": "string" },
                "lens": { "type": "string" }
              }
            },
            "duration_band": {
              "type": "integer",
              "enum": [4, 6, 8, 10, 12, 15]
            },
            "reference_inputs": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {
                  "asset_id": { "type": "string" },
                  "role": {
                    "type": "string",
                    "enum": ["character_identity", "wardrobe", "location", "motion", "camera", "style", "audio"]
                  },
                  "character_id": { "type": ["string", "null"] }
                }
              }
            },
            "conform_flag": {
              "type": ["string", "null"],
              "enum": ["split", "merged", "insert_trim", "wardrobe_split", null]
            }
          }
        }
      }
    }
  }
}
```

Validation rule: for any `character_id` present across `covered_beats`, the `wardrobe_description` must be identical in all covered beats. If not, the shot spec must be split at the wardrobe-change beat boundary (conform flag `wardrobe_split`).

### 3.5 `render-plan.json`

Purely structural: reference inputs include both identity refs and wardrobe refs, drawn from the shot spec's covered beats. **No RAG fields** — `rag_grounding` is not part of this artifact in V2 (it moves to `h3-prompts.json`).

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "RenderPlan",
  "type": "array",
  "items": {
    "type": "object",
    "required": ["render_unit_id", "shot_id", "order", "duration", "mode"],
    "properties": {
      "render_unit_id": { "type": "string" },
      "shot_id": { "type": "string" },
      "order": { "type": "integer", "minimum": 1 },
      "duration": {
        "type": "integer",
        "minimum": 4,
        "maximum": 15,
        "description": "Explicit H3 duration parameter in seconds."
      },
      "mode": {
        "type": "string",
        "enum": ["text", "image", "reference", "continue_from_previous"]
      },
      "continuity_anchor": {
        "type": ["object", "null"],
        "properties": {
          "from_render_unit_id": { "type": "string" },
          "anchor_type": {
            "type": "string",
            "enum": ["last_frame", "latent", "first_frame_ref"]
          },
          "context_frames": { "type": "integer" }
        }
      },
      "character_wardrobe_refs": {
        "type": "array",
        "description": "Resolved wardrobe for each character in this render unit, drawn from the covering beat's character_wardrobe entry.",
        "items": {
          "type": "object",
          "required": ["character_id", "wardrobe_description"],
          "properties": {
            "character_id": { "type": "string" },
            "wardrobe_description": { "type": "string" },
            "wardrobe_asset_ids": {
              "type": "array",
              "items": { "type": "string" }
            }
          }
        }
      },
      "reference_inputs": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "asset_id": { "type": "string" },
            "role": {
              "type": "string",
              "enum": ["character_identity", "wardrobe", "location", "motion", "camera", "style", "audio"]
            }
          }
        }
      },
      "effective_duration_seconds": {
        "type": "number",
        "description": "Grid-aligned effective duration (17k+5 frames at 24 fps)."
      },
      "prompt_ref": {
        "type": "string",
        "description": "Forward reference to the prompt entry: 'h3-prompts.json#<render_unit_id>'."
      }
    }
  }
}
```

### 3.6 `h3-prompts.json` (planned)

One entry per render unit. The prompt must include wardrobe descriptions for present characters and location references. `rag_grounding` (moved from the render plan) records the hybrid-search results that grounded this prompt.

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "H3Prompts",
  "type": "array",
  "items": {
    "type": "object",
    "required": ["render_unit_id", "duration", "prompt"],
    "properties": {
      "render_unit_id": { "type": "string" },
      "duration": { "type": "integer", "minimum": 4, "maximum": 15 },
      "prompt": { "type": "string" },
      "segments": {
        "type": "array",
        "items": {
          "type": "object",
          "required": ["start_s", "end_s", "description"],
          "properties": {
            "start_s": { "type": "number", "minimum": 0 },
            "end_s": { "type": "number", "maximum": 15 },
            "description": { "type": "string" }
          }
        }
      },
      "final_state": { "type": "string" },
      "rag_grounding": {
        "type": "array",
        "description": "Hybrid RAG search outcome per linked Stage 1 CSV entry query, used to ground movement order, delivery mode, and clothing coverage.",
        "items": {
          "type": "object",
          "required": ["query"],
          "properties": {
            "entry_id": { "type": ["string", "null"] },
            "query": { "type": "string" },
            "subject": { "type": "string" },
            "gender": { "type": "string" },
            "action": { "type": "string" },
            "clothing": { "type": "string" },
            "environment": { "type": "string" },
            "mode": { "type": ["string", "null"], "description": "Delivery-mode filter used for the search, if any." },
            "matches": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {
                  "chunk_id": { "type": "string" },
                  "doc_name": { "type": "string" },
                  "source_path": { "type": "string" },
                  "chunk_type": { "type": "string" },
                  "rating": { "type": ["string", "null"] },
                  "mode": { "type": ["string", "null"] },
                  "heading_path": { "type": "array", "items": { "type": "string" } },
                  "score": { "type": "number" },
                  "sources": { "type": "array", "items": { "type": "string" } },
                  "preview": { "type": "string" }
                }
              }
            },
            "parent_docs": { "type": "array", "items": { "type": "string" } },
            "error": { "type": ["string", "null"] }
          }
        }
      }
    }
  }
}
```

### 3.7 `edit-plan.json`

Unchanged.

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "EditPlan",
  "type": "object",
  "required": ["timeline"],
  "properties": {
    "timeline": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["order", "render_unit_id", "clip_path", "in_s", "out_s"],
        "properties": {
          "order": { "type": "integer", "minimum": 1 },
          "render_unit_id": { "type": "string" },
          "shot_id": { "type": "string" },
          "clip_path": { "type": "string" },
          "in_s": { "type": "number", "minimum": 0 },
          "out_s": { "type": "number", "minimum": 0 },
          "transition": {
            "type": "string",
            "enum": ["cut", "dissolve", "fade", "none"]
          },
          "audio_offset_s": { "type": "number" }
        }
      }
    },
    "audio_tracks": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "asset_id": { "type": "string" },
          "start_s": { "type": "number" },
          "gain_db": { "type": "number" }
        }
      }
    }
  }
}
```

### 3.8 Stage 1 RAG CSV queue `<story>/rag_docs/to_be_ingested.txt`

One row per deduplicated action+outfit specification derived from a shot's covered beats. First four columns mirror the RAG ingest inputs (`gender`, `action`, `clothing`, `rating`).

| Column | Meaning |
|---|---|
| `entry_id` | stable row id (`<story>-rag-NN`) |
| `story_short_name` | story that produced the row |
| `gender` | inferred subject gender (`female` / `male` / `person`) |
| `action` | action phrase from the beat description (character name stripped, environment folded in) |
| `clothing` | wardrobe description for the character in that beat |
| `rating` | content rating (`sfw` / `nsfw`) |
| `environment` | location name (e.g. `Rice Fields`, `House`) |
| `subject` | character display name |
| `character_id` | character reference |
| `shot_ids`, `segment_ids`, `beat_ids` | provenance (`;`-separated lists) |
| `query` | ready-to-use hybrid search query (`<action> <clothing> <rating> normal`) |
| `doc_name` | filled by `rag-ingest` once the document is authored (reused on rerun) |

---

## 4. Rule-based shot planner algorithm

**Deterministic step — no LLM, no RISCOREG prompt.**
Runs in milliseconds. Every step is a comparison, lookup, split, or merge. No LLM call for boundaries or duration.

### Step 1 — Mark candidate cut points

Walk beats in order. Between beat N and N+1, mark a candidate cut if any is true, in priority order:

1. Speaker changed.
2. Character entered or exited the characters-present set.
3. **Wardrobe changed for a character present in both beats.** If a character is present in both beats but their `character_wardrobe` entry differs, cut here. A single shot cannot span a wardrobe change.
4. Beat type changed across a major boundary: dialogue → action, action → reaction, anything → reveal.
5. Action phase changed: setup → action, action → payoff, action → settle.
6. Location changed — scene boundary; close the current shot list and start a new scene.

No condition true → beats stay in the same shot group.

### Step 2 — Group consecutive beats into shot groups

Start a new shot group at every candidate cut.

A shot group must not span two speakers, two locations, an entry/exit, or a wardrobe change for the same character. If it does, split it.

### Step 3 — Assign coverage pattern (lookup)

| Group content | Coverage pattern | Resulting shots |
|---|---|---|
| Dialogue between two speakers | Shot/reverse-shot | One medium per speaker, alternating |
| Single speaker, long speech | Medium → close on emphasis | Medium, then close-up on key line |
| Pure action, one character | Wide → closer | Wide establishing, then medium/close |
| Action with two characters | Wide → singles | Wide master, then one shot per participant |
| Reaction after reveal | Cut to reactor | One close-up on reactor |
| Reveal/information beat | Insert or close | One insert or close-up |
| Transition/establishing | Wide | One wide |
| Object detail | Insert | One insert |

Split beats between resulting shots at the most natural action boundary inside the group.

### Step 4 — Classify each shot type

Closed list: **wide, medium, close, insert, reaction, establishing**.

Each shot also gets a camera record (`setup`, `angle`, `movement`, `lens`) from a fixed per-shot-type lookup.

### Step 5 — Duration lookup (discrete menu)

| Shot type | Duration band |
|---|---|
| Reaction, insert | 4 s |
| Close | 6 s |
| Medium | 6–8 s |
| Wide, establishing | 8 s |
| Action/movement | 10 s |
| Complex continuous action | 12–15 s |

Dialogue cross-check: **2.5 words/second + 1 s settle**. If word-count duration exceeds menu band, raise to next band, capped at 15 s.

### Step 6 — Conform pass: enforce 4–15 s and wardrobe consistency

1. Shot > 15 s → split at strongest internal boundary: speaker change, then action phase, then midpoint. Each half gets its own shot type. Set `conform_flag = "split"`.
2. Shot < 4 s → merge with adjacent shot of same type if one exists; otherwise mark as insert generated inside neighboring longer unit, trimmed in edit. Set `conform_flag = "merged"` or `"insert_trim"`.
3. Shot spans a wardrobe change for the same character → split at the wardrobe-change beat boundary. Set `conform_flag = "wardrobe_split"`.
4. Shot in 4–15 s, no wardrobe violation → pass through unchanged.

Repeat until no violation. Loop terminates because each split reduces duration and each merge reduces shot count.

### Step 7 — Emit shot list

Each shot carries shot ID, shot type, covered beat IDs, camera, duration band, conform flag. This feeds the render planner.

---

## 5. Duration policy for MiniMax H3

H3 requires an explicit integer `duration` in **4–15 s**. It does not infer duration from the prompt.

### Recommended

Use the discrete duration menu from Step 5 + conform pass. Deterministic, avoids LLM duration estimation, no wasted long generations on short beats.

### Optional simplification: fixed 10 s

Fix every render unit to 10 s.

Consequences:

- Prompt must fill 10 s with timecoded action/dialogue, no trailing dead air.
- Short beats padded to 10 s and trimmed in edit.
- Shot becomes editorial overlay chosen after generation.
- 10 s request → **243 frames ≈ 10.125 s** on the `17k + 5` frame grid.
- **8 s** = 192 frames = 8.00 s exactly (only whole-second duration aligned to grid).

### C2V continuation units

For shots exceeding 15 s without a cut:

- overhead = context frames / 24
- API duration = round(delivered target + overhead), clamped to endpoint range
- 22-frame context ≈ 0.92 s overhead: deliver 8 s → request 9 s; deliver 12 s → request 13 s
- If endpoint rejects >15, a 15 s delivered unit is impossible in one request; use shorter delivered target or split

### Effective duration

```text
effective_frames = nearest_valid_frame_count(duration * 24)   # valid grid: 17k + 5
effective_duration = effective_frames / 24
```

Store `effective_duration_seconds` in `render-plan.json` for seam alignment and prompt timestamp planning.

---

## 6. MiniMax H3 prompt generation (`h3-prompts`, planned)

One prompt per render unit, generated from shot spec + chosen duration + wardrobe resolved from covered beats + RAG grounding. This is the **only** stage where RAG search runs and where hits become prompt text.

### Inputs

- `render-plan.json` render units (duration, mode, wardrobe refs, reference inputs, `prompt_ref`)
- `coverage-segments.json` shot specs (`camera`, `covered_beats`) and `scene-beats.json`/`scenes.json`/`parse-story.json` for dialogue, action, identity, location
- `<story>/rag_docs/to_be_ingested.txt` CSV queue (queries, `doc_name`, provenance)
- Shared RAG store `data/chroma_rag/`

### RAG grounding step (runs first inside `h3-prompts`)

For each render unit:

1. Find the linked CSV row(s) via `shot_ids` / `beat_ids`.
2. Determine the delivery mode for the unit, then call hybrid search:
   `hybrid_search(query, rating=<unit rating>, mode=<delivery mode>, k=<top_k>, expand=True, store=<shared store>)`.
   - Hybrid retrieval = vector search (Chroma) + BM25, fused with reciprocal rank fusion (RRF).
   - `rating` and `mode` metadata filters narrow candidates *before* ranking.
   - Parent expansion (small-to-big) loads each hit's full authored Markdown from `source_path`, so the generator sees outfit layers and all mode blocks, not just the matched slice.
3. Attach hits + parent doc names to the prompt entry under `rag_grounding` (schema 3.6). One failed query records `error` and never aborts the batch. Empty store records an explicit error; prompt generation still runs (without grounding) or is flagged.

Why here (and not earlier): the query (`<action> <clothing> <rating> <mode>`) and the mode filter only exist once beats/wardrobe and the render unit exist, and only the prompt writer consumes the movement order, delivery-mode wording, and covered/exposed accounting the store provides. `h3-render-plan` therefore does **not** touch the RAG store or the CSV queue.

### Formula

**Subject (+ wardrobe) + Action + Environment (location) + Camera + Lighting/Style + Constraints**

### Prompt content rules

- **Subject:** include character identity description **and** wardrobe_description from the covering beat's `character_wardrobe` entry. Wardrobe is part of the visible subject.
- **Environment:** use the `location_id` reference (description + overrides from scene). Do not re-describe the location from scratch; reference the location asset.
- **Camera:** describe the shot's own camera from `coverage-segments.json` (`camera.setup`, `angle`, `movement`, `lens`) as natural prose with direction, amplitude, and endpoint. Example: *“The camera pans left with large amplitude at slow speed, revealing the window behind her.”* Avoid stacked camera tags.
  - **No 3-step camera sandwich:** V2 does not use "wide shot camera → any shot camera → wide shot camera". Each render unit inherits the camera planned for its shot; the rule-based planner already chooses shot size/coverage per section 4.
- **Action / movement:** grounded in the `rag_grounding` hits + parent docs — step order, delivery-mode wording, and clothing coverage at each step.
- **Constraints:** fill the entire duration; final state anchor for continuation anchoring.

### Rules for duration D

- Timecoded segments covering **0 to D**, no gaps.
- 10 s unit → roughly **4–5 temporal segments**.
- One clear action node per segment.
- Fill whole duration with speech and physical movement; no trailing dead air.
- State the final state for continuation anchoring.
- Reference inputs: assign each a clear job (character_identity, wardrobe, location, motion, camera, style, audio).

The prompt generator receives the already-decided duration. It must not estimate duration.

### Prompt template

`prompts/h3-prompts.md` (RISCOREG format) — **to be authored** when the stage is implemented. All other LLM steps already have templates; deterministic steps must not.

---

## 7. Render units and clips

`render-plan.json`: one render unit per H3 generation.

- render unit ID
- parent shot ID
- duration: integer 4–15
- mode: text, image, reference, continue_from_previous
- continuity anchor for continuation units
- **character_wardrobe_refs:** resolved wardrobe descriptions and asset IDs for each character in the unit, taken from the covering beat's `character_wardrobe`
- reference inputs: identity refs, wardrobe refs, location refs
- prompt reference (`h3-prompts.json#<render_unit_id>`)
- effective duration

**`render-plan.json` carries no RAG data.** RAG grounding lives in `h3-prompts.json` (section 3.6).

Each render unit produces **one clip** in `clips/`.

No candidate clips, no seed-candidate selection, no ranking.

---

## 8. Edit and assembly

`edit-plan.json`:

- Orders clips per shot list
- Applies cuts/transitions
- Trims fixed-duration padding if used
- Verifies continuation seams for chained units
- Aligns audio
- Produces `final.mp4`

---

## 9. Stage execution model: LLM vs deterministic

Only LLM-backed steps load a RISCOREG prompt via `prompts.load_prompt`. Deterministic steps have no prompt (and the CLI flags `--model`, `--base-url`, `--api-key` are accepted by every subcommand only because they share common argument parsing — they are unused by deterministic steps).

| # | Step | LLM? | Prompt template | Status |
|---|---|---|---|---|
| 1 | `parse-story` | Yes (1 call) | `prompts/parse-story.md` | Implemented |
| 2 | `scenes` | Yes (1 call) | `prompts/scenes.md` | Implemented |
| 3 | `scene-beats` | Yes (1 call) | `prompts/scene-beats.md` | Implemented |
| 4 | `coverage-segments` | **No — rule-based (section 4)** | **none (by design)** | Implemented |
| 5 | `rag-prep` (Stage 1a) | No — deterministic derivation | none | Implemented |
| 6 | `rag-ingest` (Stage 1b) | Yes (1 call per pending row) | `prompts/rag-ingest.md` | Implemented |
| 7 | `h3-render-plan` (Stage 2) | No - deterministic structural expansion (no RAG) | none | Implemented |
| 8 | `h3-prompts` | Yes (1 call per render unit; plus hybrid RAG search) | `prompts/h3-prompts.md` (to add) | **Not implemented** |
| 9 | `clips` | External MiniMax H3 generation (consumes prompts) | none (uses `h3-prompts.json`) | **Not implemented** |
| 10 | `edit-plan` | No — deterministic timeline | none | **Not implemented** |
| 11 | `final.mp4` assembly | No — deterministic render/mux | none | **Not implemented** |

Notes:

- `coverage-segments` has no prompt because SPEC section 4 defines every decision as a comparison, lookup, split, or merge ("No LLM call for boundaries or duration"). Its input model's `model`/`base_url`/`api_key` fields are unused.
- `h3-render-plan` likewise accepts unused LLM fields and takes no RAG arguments: `--top-k`, `--docs-dir`, `--chroma-dir` belong to the RAG steps / future `h3-prompts` step.
- `rag-prep` and `h3-render-plan` are the deterministic bridge around the LLM authoring step.

---

## 10. Storage layout and RAG subsystem

### Story vs shared storage

```text
data/stories/<story>/                  # everything produced for one story
├── story.txt
├── jsons/
│   ├── parse-story.json
│   ├── scenes.json
│   ├── scene-beats.json
│   ├── coverage-segments.json
│   ├── render-plan.json
│   └── h3-prompts.json                # planned
├── clips/                             # planned: one clip per render unit
└── rag_docs/
    ├── to_be_ingested.txt             # Stage 1a CSV queue (rag-prep)
    └── <doc>.md                       # Stage 1b authored docs (rag-ingest)

data/chroma_rag/                       # SHARED RAG store (Chroma + BM25), NOT per story
```

The one exception to story-folder containment is the RAG store: it is shared across stories at `data/chroma_rag/` (override `RAG_CHROMA_DIR` or `--chroma-dir`). Story docs/queue are always read from `<story>/rag_docs/`.

### RAG document format (authored by `rag-ingest`)

- YAML frontmatter: `name` (kebab-case), `type`, `rating`, `mode` (all 20 delivery modes), `tags`, `description` (action-led).
- `## Outfit Layers`: numbered layers (petticoat, blouse, sari, lingerie, …).
- Per-mode blocks with numbered physical steps; each step records `after → covered` and `after → exposed` zones (`garment→zone`).
- One action + one outfit per document; documents are the unit of ingestion and parent expansion.
- `rag-ingest` ingests without a human review step; rows whose `doc_name` already points at an existing Markdown file are re-ingested without an LLM call unless `--force`.

### Hybrid search (used by `h3-prompts`)

- Vector search in Chroma (local MiniLM embeddings by default, `RAG_EMBED_BACKEND=chroma`; optional OpenAI-compatible embeddings) + BM25 lexical search.
- `rating` / `mode` metadata filters narrow candidates before both channels.
- Reciprocal rank fusion: `1 / (RRF_K + rank)`.
- Small-to-big parent expansion: after fusion, load each hit's full authored Markdown from `source_path`.
- RRF discards raw score margins (near-tied chunks can swap); downstream generation consumes the whole fused set + parents, not just top-1.

---

## 11. Implementation status and roadmap

### Implemented (7 steps, CLI + `run --up-to`)

`parse-story` → `scenes` → `scene-beats` → `coverage-segments` → `rag-prep` → `rag-ingest` → `h3-render-plan`

Current artifacts for `rice-fields`: `parse-story.json`, `scenes.json`, `scene-beats.json`, `coverage-segments.json` (3 segments / 5 shots), `render-plan.json` (5 render units), `rag_docs/to_be_ingested.txt` (5 rows), 5 authored docs, shared store 105 chunks / 105 BM25 entries.

### Yet to implement

1. **`h3-prompts`** — schema models exist (`schemas/h3_prompts.py`: `H3PromptEntry`, `PromptSegment`, `RagQueryResult`, `RagMatch`); still needed: step module, CLI subcommand, `PIPELINE_ORDER` entry, `prompts/h3-prompts.md`, per-render-unit hybrid search with `rating` + `mode` filters, RAG-grounded timecoded prompt output.
2. **`clips`** — MiniMax H3 generation, one clip per render unit into `<story>/clips/`.
3. **`edit-plan`** — deterministic EDL (schema 3.7).
4. **`final.mp4`** — assembly/mux.

### V2 conformance landed in code

- `steps/h3_render_plan.py` is deterministic and RAG-free: reads only `scene-beats.json` + `coverage-segments.json`, emits structural render units (schema 3.5), drops the shared-store access, CSV/queue derivation fallback, `rag_grounding`, `DEFAULT_TOP_K`, and the `entries_path` result field.
- `schemas/render_plan.py` is trimmed to schema 3.5; `RagQueryResult` / `RagMatch` moved to `schemas/h3_prompts.py`, with `mode` added to the query result so the delivery-mode filter is recorded.
- `pipeline.py` / `cli.py`: `h3-render-plan` takes no RAG arguments; `--top-k` removed from `h3-render-plan` and `run`; `--docs-dir` / `--chroma-dir` remain on `rag-prep`, `rag-ingest`, `run`.
- Smoke tests and README updated accordingly.

---

## 12. Open options (not adopted in V2)

- **3-step camera pattern ("wide shot camera → any shot camera → wide shot camera"):** not in V1 or current code. If adopted later, it belongs in `h3-prompts` (section 6) as an explicit rule that opens/closes each coverage segment with the wide camera while middle shots use their planned `camera`. Not a V2 requirement.
- **Fixed 10 s duration mode** (section 5) remains optional; the discrete menu is the default.

---

## 13. Canonical consolidated chain

```text
Story (story.txt)
→ Parse story (characters + locations identified here)                [LLM: parse-story.md]
→ Scenes (reference character_id + location_id)                        [LLM: scenes.md]
→ Beats (wardrobe decided per character per beat)                      [LLM: scene-beats.md]
→ Coverage Segments / Shot Specs                                       [rule-based, no LLM, no prompt]
    (camera plan + discrete duration band; inherit wardrobe via covered_beats)
→ Conform pass (split >15s, merge <4s, split across wardrobe changes)
→ RAG Stage 1a: rag-prep -> <story>/rag_docs/to_be_ingested.txt        [deterministic]
→ RAG Stage 1b: rag-ingest -> <story>/rag_docs/<doc>.md -> data/chroma_rag/  [LLM: rag-ingest.md]
→ Render Units (H3-legal, integer 4–15s; resolved character_wardrobe_refs; no RAG fields)  [deterministic]
→ RAG search per render unit (rating + mode filters, hybrid + parent expansion)
→ H3 Prompt per Render Unit (wardrobe + location + camera + RAG-grounded action; rag_grounding)  [LLM: h3-prompts.md — PLANNED]
→ One Clip per Render Unit                                             [PLANNED]
→ Edit/EDL -> edit-plan.json                                           [PLANNED]
→ Final Video -> final.mp4                                             [PLANNED]
```

### Bottom line

- **Characters and locations** are identified once, during story parsing, and referenced by ID everywhere downstream.
- **Wardrobe** is decided per beat, for each character present. It is not a character property.
- **Wardrobe change is a cut point.** A shot spec cannot span a wardrobe change for the same character; the conform pass splits such shots.
- **Shots** are identified by boundary rules (speaker change, entry/exit, wardrobe change, beat type boundary, action phase, location change), not by duration.
- **Duration** is a lookup from a discrete menu tied to shot type, then conformed to H3's 4–15 s limit.
- **Shots >15 s** split at action boundaries; **shots <4 s** merged or treated as inserts trimmed in edit.
- **`coverage-segments` is rule-based and has no prompt.** Only LLM steps have RISCOREG prompts.
- **RAG search lives in `h3-prompts`**, where the delivery mode is known and the hits become prompt text; `render-plan.json` stays purely structural.
- **No 3-step wide→any→wide camera rule** is in force; each shot uses its planned camera.
- **H3 receives** an explicit integer duration and a prompt whose timecoded segments fill it and include wardrobe for present characters plus location reference.
- **Clip candidates and selection removed.** Each render unit produces one clip for the edit.
