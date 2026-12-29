# SPEC-V3: AI Story-to-Video Pipeline with MiniMax H3

**Version:** 3.2 (h3-prompts stage — MiniMax H3 I2VA prompt format; per-unit delivery mode; pipeline `--rating` / `--mode` parameters)
**Supersedes:** `SPEC-V2.md` (obsolete)
**Status date:** 2026-12-28

Local-only pipeline. No cost analysis. No clip candidates or seed-selection stage. One render unit produces one clip.

---

## 0. What changed in V3

V3 keeps every rule from V2 and specifies + implements the `h3-prompts` stage from `H3-RESEARCH.md` — the research guide to MiniMax H3 **I2VA (Image-to-Video-Audio)** prompting.

1. **`h3-prompts` output format is the H3 I2VA template, not free prose.**
   Every prompt follows the fixed field order:
   `alignment instruction` → blank line → `subject_definitions:` → `integrated_multimodal_description:` → `overall_soundscape:` → `non_diegetic_music:`.
   - The I2VA alignment line (*"For the target video, at 0.00 seconds into the target video, `<Picture 1>` (from `[Shot 1]`) is fully referenced."*) is literal and comes first.
   - `[Shot 1]` carries no timestamp; later shots would open `[Shot n] At MM:SS.mmm, ...` (but see item 4).
   - `overall_soundscape:` is 1–4 sentences (ambient, physical action sounds, non-verbal human sounds; no dialogue/singing/diegetic music).
   - `non_diegetic_music:` is 1–3 sentences or literal `N/A`.

2. **Mode mapping (research gap made explicit).**
   `H3-RESEARCH.md` documents **I2VA only** (first-frame image + text). V3 defines how render-unit `mode` maps to the prompt format:
   - `image` (I2VA): full template with alignment line and `<Picture 1>` = the unit's first-frame image. Requires an `anchor_prompt` (static description of the 0.00 s frame) and a first-frame image; ratio is `adaptive`.
   - `continue_from_previous`: I2VA with `<Picture 1>` = previous unit's final frame (per `continuity_anchor`); previous `final_state` must match the first frame.
   - `text` (T2VA — the current render-plan default): same three core fields **without** I2VA-only parts (no alignment line, no `<Picture 1>`, no "0.00-second frame" anchor); style derived from `continuity.visual_style`. **Derived by V3** until a T2VA template is researched.
   - `reference`: **not supported by `h3-prompts` in V3** — first-frame conditioning (I2VA) and multi-reference conditioning are mutually exclusive in one request, and the reference-mode prompt format is not documented in `H3-RESEARCH.md`. The current render plan never emits it.

3. **Delivery mode is selected per render unit inside `h3-prompts`, before the RAG search.**
   Each render unit gets one **delivery mode** from the 20-mode taxonomy (10 SFW + 10 NSFW), classified from the covered beats' action/dialogue and the unit rating, restricted to the branch matching that rating, and defaulting to `normal` when ambiguous. The mode rewrites the CSV query tail (`<action> <clothing> <rating> <mode>`), filters `hybrid_search(..., rating=<unit rating>, mode=<delivery mode>)`, and is recorded on every `rag_grounding[].mode`. `--mode <delivery-mode>` (alias `--delivery-mode`) is an optional explicit CLI override applied to every render unit (validated against each unit's rating branch). Details in sections 6.2 and 9.1.

4. **Camera rules tightened.**
   Camera motion is always **type + amplitude + speed** from the official vocabulary (no unspecified camera, no stacked camera tags). The camera framing comes from the shot's `camera` in `coverage-segments.json`. **No 3-step wide→any→wide camera rule** (also none in `H3-RESEARCH.md` or the `riscor-minimax-prompt` skill). Cuts introduce new information only.

5. **One render unit = one shot spec = one `[Shot 1]` block.**
   Cuts are already separate shot specs/render units in the rule-based planner, so `h3-prompts` emits a single `[Shot 1]` timeline per prompt and does not introduce `[Shot 2]` cut lines. The `[Shot 2]` / `At MM:SS.mmm` cut syntax is documented in section 6 for completeness and remains reserved for any future multi-setup unit.

6. **Action phases are still timecoded in `segments[]`, but the prompt text is continuous prose.**
   `segments[]` covers 0..D with no gaps (a validation aid); the I2VA text describes those phases in playback order inside `[Shot 1]`. `final_state` records the end state for continuation anchoring and edit seam checks.

7. **Schema changes (section 3.6).**
   `h3-prompts.json` entries gain `mode`, `prompt_ref`, `subject_definitions`, `integrated_multimodal_description`, `overall_soundscape`, `non_diegetic_music`, and `anchor_prompt` alongside `prompt` (the fully compiled text), `segments`, `final_state`, and `rag_grounding`.

8. **Research review outcomes (details in section 6.9).**
   - `H3-RESEARCH.md` covers I2VA only; T2VA / L2VA / reference templates are gaps (V3 derives the T2VA variant and blocks reference mode).
   - Discrepancy with the `riscor-minimax-prompt` worked example: that example omits `subject_definitions:` and omits the `[Shot n]` label on cut lines. V3 follows `H3-RESEARCH.md` (canonical): include `subject_definitions:` when identity matters (always in this pipeline) and label later cuts `[Shot n] At MM:SS.mmm, ...`.
   - Positive phrasing only, no negative prompts (CFG 1); lively physical staging (no static monologues); adults only; never exceed the requested content rating.

9. **Status.** `h3-prompts` is **implemented** (`prompts/h3-prompts.md`, `steps/h3_prompts.py`, CLI subcommand, schema 3.6); `clips`, `edit-plan`, and `final.mp4` remain pending (section 11). Everything settled in V2 remains in force: deterministic `coverage-segments` (no prompt), RAG bridge layout, RAG-free structural `h3-render-plan`, hybrid RAG search inside `h3-prompts` only.

10. **First-class `rating` and `mode` pipeline parameters.** The pipeline surface now accepts `--rating {sfw,nsfw}` (alias `--content-rating`, default `nsfw`) on every subcommand and `--mode <delivery-mode>` (alias `--delivery-mode`) on `h3-prompts` and `run`, mirroring the RAG `rating` / `mode` search filters. `--rating` is the story content rating and the fallback unit rating for render units without a linked CSV row; `--mode` is the explicit delivery-mode override for every render unit (validated against each unit's rating branch). Programmatically, `PipelineContext.rating` and `.mode` are the canonical context parameters (`content_rating` / `delivery_mode` remain as alias properties), and `StoryVideoPipeline.run(rating=..., mode=...)` / `run_h3_prompts(rating=..., mode=...)` accept both. The old CLI names remain accepted aliases. Details in section 9.1.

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
| **Rating (story rating)** | The pipeline's content rating (`sfw` / `nsfw`), set with `--rating` (alias `--content-rating`; default `nsfw`). Used as prompt context, the `rating` column written by `rag-prep`, and the fallback unit rating in `h3-prompts` when no linked CSV row exists. | Pipeline input (`--rating`) |
| **Delivery Mode** | One of 20 modes (10 SFW + 10 NSFW) a RAG document describes an action in (e.g. `normal`, `commanding`, `teasing`, `sensual`). Selected per render unit in `h3-prompts` before the RAG search (classifier or `--mode` / alias `--delivery-mode` override). Distinct from render-unit `mode`. | `rag-ingest` / `h3-prompts` |
| **RAG Grounding** | Hybrid-search hits + parent documents fetched for one render unit's linked RAG entry (filtered by unit rating + delivery mode); used to ground prompt text and recorded on the prompt entry. | `h3-prompts` |
| **I2VA** | MiniMax H3 Image-to-Video-Audio mode: one text prompt + a literal first-frame image (`Picture 1`, the 0.00 s frame); the prompt describes what develops forward from that frame. | `h3-prompts` |
| **Picture 1 / First-frame image** | The literal 0.00-second frame of an I2VA generation, referenced by the alignment line and `<Picture 1>`. | `h3-prompts` / anchor image step |
| **Anchor prompt** | Static description of a render unit's 0.00 s frame (identity, wardrobe, location, framing, lighting), emitted alongside an I2VA prompt so the first-frame image can be generated/checked. | `h3-prompts` |
| **Final state** | End state of a render unit (wardrobe, coverage, positions, expression); used for continuation anchoring and edit seam verification. | `h3-prompts` |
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
- **RAG search happens in `h3-prompts` only** (pre-fetching in other steps is not part of V2/V3).
- **H3 prompts follow the H3 I2VA template** (alignment line → `subject_definitions:` → `integrated_multimodal_description:` → `overall_soundscape:` → `non_diegetic_music:`) for image/continuation units; text units use the same three core fields without the I2VA-only alignment line (section 6).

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
  → <story>/jsons/h3-prompts.json         # per-unit H3 prompt (I2VA fields + anchor_prompt) + rag_grounding  [LLM: h3-prompts.md]
  → <story>/clips/                        # one generated clip per render unit               [PLANNED]
  → <story>/jsons/edit-plan.json          # timeline, cuts, audio                            [deterministic — PLANNED]
  → final.mp4                             # assembled video                                  [PLANNED]
```

Implemented today: stages through `h3-prompts.json` (8 CLI steps).
Planned: `clips`, `edit-plan`, `final.mp4`.

Note: for `image` / `continue_from_previous` units the first-frame image (`Picture 1`) is a prerequisite for I2VA generation; generating it from `anchor_prompt` is a separate planned step outside this chain. The current render plan emits `mode: "text"` (T2VA-style), which needs no first-frame image.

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

Purely structural: reference inputs include both identity refs and wardrobe refs, drawn from the shot spec's covered beats. **No RAG fields** — `rag_grounding` is not part of this artifact in V2/V3 (it lives in `h3-prompts.json`).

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

### 3.6 `h3-prompts.json`

One entry per render unit. The prompt follows the H3 I2VA template (section 6): for `image` / `continue_from_previous` units the alignment line is literal and first; for `text` units the three core fields (`integrated_multimodal_description`, `overall_soundscape`, `non_diegetic_music`) appear after `subject_definitions:` (no alignment line / no `<Picture 1>`). The prompt must include visible identity + wardrobe descriptions for present characters and location references. `rag_grounding` (moved from the render plan) records the hybrid-search results that grounded this prompt, with `mode` = the per-unit delivery mode chosen before the search (section 6.2).

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "H3Prompts",
  "type": "array",
  "items": {
    "type": "object",
    "required": [
      "render_unit_id",
      "duration",
      "mode",
      "prompt",
      "integrated_multimodal_description",
      "overall_soundscape",
      "non_diegetic_music"
    ],
    "properties": {
      "render_unit_id": { "type": "string" },
      "duration": { "type": "integer", "minimum": 4, "maximum": 15 },
      "prompt_ref": { "type": "string", "description": "Must equal the render unit's prompt_ref: 'h3-prompts.json#<render_unit_id>'." },
      "mode": {
        "type": "string",
        "enum": ["text", "image", "reference", "continue_from_previous"],
        "description": "Copied from the render unit. image / continue_from_previous use the full I2VA template; text uses the three core fields without the alignment line; reference is unsupported in V3."
      },
      "prompt": { "type": "string", "description": "Complete prompt text sent to H3: alignment line (I2VA only) then fields in fixed order." },
      "subject_definitions": {
        "type": "string",
        "description": "Body of the subject_definitions: field. Visible appearance only (identity, hair, build, wardrobe, distinguishing marks); no personality, backstory, or voice. Required when identity matters (always for this pipeline)."
      },
      "integrated_multimodal_description": {
        "type": "string",
        "description": "Audiovisual timeline: style, composition, action, camera motion, speaker IDs, dialogue, singing, diegetic sound. [Shot 1] has no timestamp; dialogue uses (S#) says: <d>[Language] ...</d>."
      },
      "overall_soundscape": {
        "type": "string",
        "description": "1-4 sentences: ambient environment, physical action sounds, non-verbal human sounds. No dialogue, singing, or diegetic music."
      },
      "non_diegetic_music": {
        "type": "string",
        "description": "1-3 sentences: instruments, tempo, rhythm, dynamics; or the literal 'N/A' when there is no score."
      },
      "anchor_prompt": {
        "type": "string",
        "description": "I2VA only: static description of the 0.00-second first frame (Picture 1) - identity, wardrobe state at start, location, framing, lighting, key objects. Used to generate/verify the first-frame image; motion-only supplements are stripped from it."
      },
      "segments": {
        "type": "array",
        "description": "Timecoded action phases covering 0..duration with no gaps (validation aid; not cut timestamps inside the prompt text).",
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
            "mode": { "type": ["string", "null"], "description": "Delivery mode used for the search: classified per render unit from covered beats and the unit rating (default 'normal' when ambiguous) or set via --mode (alias --delivery-mode); recorded on every query result for the unit." },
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

## 6. MiniMax H3 prompt generation (`h3-prompts`)

One prompt per render unit, generated from shot spec + chosen duration + wardrobe resolved from covered beats + RAG grounding, in the exact MiniMax H3 prompt format researched in `H3-RESEARCH.md`. This is the **only** stage where RAG search runs and where hits become prompt text.

**Status:** implemented in `prompts/h3-prompts.md` (RISCOREG), `steps/h3_prompts.py`, CLI `h3-prompts`, and `schemas/h3_prompts.py` (schema 3.6). One LLM call per render unit; delivery mode is chosen deterministically before the hybrid search (6.2).

### 6.1 Inputs

- `render-plan.json` render units (`render_unit_id`, `shot_id`, `duration`, `mode`, `continuity_anchor`, `character_wardrobe_refs`, `reference_inputs`, `effective_duration_seconds`, `prompt_ref`)
- `coverage-segments.json` shot specs (`camera`: `setup`, `angle`, `movement`, `lens`; `covered_beats`; `reference_inputs`; `conform_flag`) and `scene-beats.json` / `scenes.json` / `parse-story.json` for dialogue, action, character identity, location, scene time/overrides, continuity style
- `<story>/rag_docs/to_be_ingested.txt` CSV queue (queries, `doc_name`, provenance)
- Shared RAG store `data/chroma_rag/`

### 6.2 RAG grounding step (runs first inside `h3-prompts`)

For each render unit:

1. Find the linked CSV row(s) via `shot_ids` / `beat_ids`.
2. Determine the unit rating and the delivery mode (see *Delivery-mode selection* below), then call hybrid search:
   `hybrid_search(query, rating=<unit rating>, mode=<delivery mode>, k=<top_k>, expand=True, store=<shared store>)`
   where `query` is the linked CSV row's query with its trailing mode token rewritten to the chosen delivery mode: `<action> <clothing> <rating> <delivery mode>`.
   - Hybrid retrieval = vector search (Chroma) + BM25, fused with reciprocal rank fusion (RRF).
   - `rating` and `mode` metadata filters narrow candidates *before* ranking.
   - Parent expansion (small-to-big) loads each hit's full authored Markdown from `source_path`, so the generator sees outfit layers and all mode blocks, not just the matched slice.
3. Attach hits + parent doc names to the prompt entry under `rag_grounding` (schema 3.6), with `mode` = the chosen delivery mode on every query result. One failed query records `error` and never aborts the batch. Empty store records an explicit error per query; prompt generation still runs (without grounding) for that unit and the error stays visible on the entry.
4. When no CSV row is linked to the unit (`shot_ids` / `beat_ids` match nothing), record one explicit `rag_grounding` entry with `entry_id: null`, a query built from the unit's covered beats + wardrobe + rating + delivery mode, and `error` explaining that no linked queue row exists. It never aborts the batch.

#### Delivery-mode selection (per render unit, before search)

Delivery mode is the 20-mode taxonomy from `rag/config.py` (`SFW_MODES` / `NSFW_MODES`); it is **not** the render-unit `mode` (`text` / `image` / `continue_from_previous`).

- **Unit rating:** the `rating` of the render unit's linked CSV row(s), falling back to the story rating (`--rating`, alias `--content-rating`, default `nsfw`) when no row is linked.
- **Allowed modes:** the tags of `SFW_MODES` when the unit rating is `sfw`, else the tags of `NSFW_MODES`. `normal` exists in both branches.
- **Classifier:** deterministic lexical matching over the covered beats' `description`, `action_tags`, `beat_type`, and `dialogue` against a fixed per-mode keyword lexicon in `steps/h3_prompts.py` (scored hits, ties broken by taxonomy order). It is deterministic and needs no extra LLM call: the mode must be known *before* the search that filters on it.
- **Default when ambiguous:** if no beat text/tag/dialogue matches any mode marker, the unit gets **`normal`**.
- **Explicit override:** CLI `--mode <delivery-mode>` (alias `--delivery-mode`; default: auto) replaces classification for every render unit. It must belong to each unit's rating branch; an invalid value aborts before any LLM call and lists the allowed modes for that rating. Programmatically: `PipelineContext.mode` / `delivery_mode`, `StoryVideoPipeline.run(mode=...)` / `run_h3_prompts(mode=...)`.
- **Recording and use:** the chosen mode rewrites the query tail, filters `hybrid_search`, is recorded on every `rag_grounding[].mode` for the unit, and is given to the prompt writer together with the grounded mode block (and listed in the runtime input as `delivery_mode`).

Why here (and not earlier): the query (`<action> <clothing> <rating> <mode>`) and the mode filter only exist once beats/wardrobe and the render unit exist, and only the prompt writer consumes the movement order, delivery-mode wording, and covered/exposed accounting the store provides. `h3-render-plan` therefore does **not** touch the RAG store or the CSV queue.

Grounding facts are used for: movement order (ordered physical steps), delivery-mode wording (handling of the selected mode), and clothing coverage (per-step covered/exposed body areas, expressed as physical fact - see 6.4 / gate G6).

### 6.3 H3 I2VA prompt format (canonical)

MiniMax H3 I2VA is a frame-conditioned mode: **T2VA plus a first-frame instruction, developing forward from that frame** (API "Mode 2: image-to-video using a first-frame image and text"). The first image is the **literal 0.00-second frame** (`Picture 1`), not a mood reference; the prompt describes what happens *next*, not a new scene.

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

subject_definitions:
<Subject 1> is [the person/object in Picture 1]: [visible appearance - hair, clothing, build, distinguishing marks].
[Add <Subject 2> only if another reusable entity must be named. Visible appearance only; no personality or backstory.]

integrated_multimodal_description:
[Shot 1] [Derived style], [lighting], [setting anchored to Picture 1]. <Picture 1> is the 0.00-second frame: establish composition, subject identity, clothing, colors, key objects, and spatial relationships that must remain consistent. [Describe the first action that begins from this frame, then the forward development: one main action -> visible change -> camera movement].
[Shot 2] At 00:0X.XXX, [next shot continuing the forward path].

overall_soundscape:
[1-4 sentences: ambient environment, physical action sounds, non-verbal human sounds. Do not repeat dialogue, singing, or diegetic music.]

non_diegetic_music:
[1-3 sentences: instruments, tempo, rhythm, dynamics; or N/A.]
```

**Field order is fixed:** alignment instruction -> blank line -> `subject_definitions:` -> `integrated_multimodal_description:` -> `overall_soundscape:` -> `non_diegetic_music:`. Section headers are plain text with colons (without them the model tends to invent a narrator). Field text goes on the line after the header.

**Mandatory alignment instruction (I2VA only):** the exact sentence below is the first line, followed by one blank line. Wording is fixed; `Picture 1` is the actual first frame at 0.00 s and belongs to `[Shot 1]`:

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.
```

Without it, the model may treat the image as loose inspiration rather than a pixel-level anchor. Do **not** reuse the L2VA header ("`<Picture 1> (from [Shot N]) aligns with the S.SS-second mark`") for I2VA.

**Aspect ratio (I2VA):** determined by the input image; the API `ratio` parameter is always `"adaptive"`. Do not specify a ratio for I2VA the way T2VA does.

### 6.4 The content fields

**`subject_definitions:`** (optional in the H3 format, **required by this pipeline** because characters are first-class entities)
- Name reusable visible entities visible in `Picture 1` (e.g. `<Subject 1> is ...`).
- Use **visible appearance only**: hair, clothing (including wardrobe state at 0.00 s), build, distinguishing marks, carried items.
- **No** personality, backstory, voice, or intent.
- Identity text comes from `parse-story.json` character descriptions; wardrobe comes from the render unit's `character_wardrobe_refs` (state at the start of the unit).

**`integrated_multimodal_description:`** — the audiovisual timeline; contains, in playback order: visuals, action, shot structure, speaker IDs, dialogue, singing, and diegetic sound.
- **Opening style.** `[Shot 1]` states the overall style and initial composition. Named styles: Cinematic, live-action, 2D-animated, 3D CG, claymation, watercolor, vintage film. For `image` / `continue_from_previous` units, derive style from the first-frame image; for `text` units, derive from `continuity.visual_style` + scene.
- **Shot rules.** `[Shot 1]` takes **no timestamp**. Later shots (reserved syntax; not emitted by V3 — see 6.6) open with a strictly increasing cut time inside the duration: `[Shot 2] At 00:03.500, the camera cuts to...`. Standard cut phrasings: "the camera cuts to," "the shot cuts to," "the shot transitions to," "the shot changes to," "the shot switches to." A cut must introduce **new information** about subject, space, state, viewpoint, or time; if only distance or a slight angle changes, use camera motion instead.
- **Camera motion.** Always specify **type + amplitude + speed**; never leave the camera unspecified. Official types: Zoom In/Out, Push In/Pull Out, Pan Left/Right, Truck Left/Right, Tilt Up/Down, Pedestal Up/Down, Arc Shot, Tracking Shot, Static Shot, Shake Slightly/Strongly, POV, Roll Clockwise/Counterclockwise. Use prose, not stacked camera tags: *"The camera pans left with large amplitude at slow speed, revealing the window behind her."*
- **Subject consistency.** Identity, clothing, colors, key objects, and spatial relationships inherited from `Picture 1` (or established for `text` units) stay consistent throughout.
- **Lively physical staging.** Characters must **never** stand static and deliver monologues straight into camera; every scene needs active physical staging and character interaction. Short holds are written as micro-movements or environment reactions, never extra compressed events.
- **Dialogue formatting.** Use stable speaker IDs such as `(S1)` / `(S2)`, derived from character IDs, and wrap spoken lines as `(S1) says: <d>[English] I didn't think it would arrive today.</d>`. Speaker IDs persist across shots. Dialogue, singing, and diegetic music belong **here**, along the timeline — not in `overall_soundscape`.

**`overall_soundscape:`** — **1–4 sentences** summarizing ambient environment, physical action sounds, and non-verbal human sounds across the whole prompt. Do **not** repeat dialogue, singing, or diegetic music here.

**`non_diegetic_music:`** — **1–3 sentences** describing score the characters cannot hear: instruments, tempo, rhythm, dynamics. If there is no score, write the literal **`N/A`** (never leave the field blank).

### 6.5 Mapping pipeline artifacts to prompt fields

| Prompt element | Source |
|---|---|
| `<Subject n>` identity | `parse-story.json` `characters[].description` (visible identity only; reference assets assigned as `character_identity` inputs) |
| Wardrobe in `subject_definitions` / `[Shot 1]` | render unit `character_wardrobe_refs[].wardrobe_description` (start state from covering beats' `character_wardrobe`), grounded by `rag_grounding` outfit layers |
| Setting / style / lighting | `locations[].description` + scene `location_overrides` + `continuity.visual_style` (for I2VA anchored to `Picture 1`) |
| Action timeline | beat `description` / `action_tags` / `action_phase` + RAG-grounded step order and delivery-mode handling |
| Dialogue | beat `dialogue` + `speaker` → `(S#) says: <d>[English] ...</d>` inside the timeline |
| Camera setup / framing | `coverage-segments.json` shot `camera.setup` / `angle` / `lens` |
| Camera motion | shot `camera.movement`, expressed with official type + amplitude + speed vocabulary |
| Soundscape / music | scene `location_overrides` + action sounds from beats/RAG; score per continuity style (or `N/A`) |
| Duration | render unit `duration` (integer 4–15 s) and `effective_duration_seconds` for timestamp planning |

Reference inputs keep their clear jobs (`character_identity`, `wardrobe`, `location`, `motion`, `camera`, `style`, `audio`) and map into the prompt only as the H3 format allows (section 6.6).

### 6.6 Mode and duration rules

| Render-unit `mode` | Prompt format in V3 | First frame (`Picture 1`) | Notes |
|---|---|---|---|
| `image` | Full I2VA template (alignment line + 4 fields) | The unit's first-frame image (generated from `anchor_prompt`) | `ratio: "adaptive"`; style derived from image |
| `continue_from_previous` | Full I2VA template | Previous unit's final frame (`continuity_anchor`: `last_frame`, 22 context frames) | Previous `final_state` must equal the first frame state; delivered duration = target + ~0.92 s overhead (section 5) |
| `text` | `subject_definitions:` + the three core fields (`integrated_multimodal_description`, `overall_soundscape`, `non_diegetic_music`); **no** alignment line, **no** `<Picture 1>`, no "0.00-second frame" anchoring | None | **Derived by V3** (T2VA template not researched); current render-plan default |
| `reference` | **Unsupported in V3** | — | First-frame conditioning (I2VA) and multi-reference conditioning are mutually exclusive in one request; reference-mode prompt format not documented in `H3-RESEARCH.md` |

**Anchor prompt (I2VA).** For `image` / `continue_from_previous` units, `h3-prompts` also emits `anchor_prompt` — a static description of the 0.00 s frame: identity, wardrobe state at unit start, location, framing, lighting, key objects (same colors/materials as the prompt). For `text` units `anchor_prompt` is empty. The actual first-frame image generation is a separate prerequisite step (not part of `h3-prompts`).

**Delivery mode ≠ render-unit `mode`.** Render-unit `mode` selects the H3 input format (table above). Delivery mode (`normal`, `weary`, `teasing`, `sensual`, ...) selects which RAG mode block grounds the action's movement and delivery; it is chosen per render unit inside `h3-prompts` before the hybrid search (6.2).

**One render unit = one `[Shot 1]`.** The rule-based planner already turns every camera cut into a separate shot spec → separate render unit (section 1: camera-angle change or cut = new Shot Spec). `h3-prompts` therefore writes a single `[Shot 1]` block per prompt and does **not** insert `[Shot 2]` cut lines. The `[Shot 2] At MM:SS.mmm` syntax in 6.3 stays reserved for any future multi-setup render unit; if ever used, cut times must be strictly increasing and inside the duration, never on `[Shot 1]`, and each cut must add new information.

**Rules for duration D** (D = render unit integer duration, already decided — the generator must not estimate duration):
- `segments[]` covers **0 to D** with no gaps; timestamps align with `effective_duration_seconds` planning.
- 10 s unit → roughly **4–5 temporal phases**.
- One clear action node per phase; the prompt text describes them in playback order inside `[Shot 1]`.
- Fill the whole duration with speech and physical movement; no trailing dead air.
- State `final_state` explicitly (wardrobe, coverage, position, expression) for continuation anchoring and edit seam verification.
- H3 API receives the explicit integer `duration` (4–15 s); `[Shot 1]` carries no timestamp.

### 6.7 Camera rules

- Framing/setup/angle/lens come from `coverage-segments.json` `shot.camera`; never invent a different framing.
- Motion is described with official H3 vocabulary and always includes type + amplitude + speed (e.g. *"The camera holds a static shot."* / *"The camera pushes in with small amplitude at slow speed."*).
- No stacked camera tags and no clause-bridging colons in the visual description.
- **No 3-step camera sandwich:** V3 does not use "wide shot camera → any shot camera → wide shot camera". (It appears in neither V1/V2, the code, `H3-RESEARCH.md`, nor the `riscor-minimax-prompt` skill.)
- Cuts only for new information; with one render unit = one shot, cuts belong to the edit between render units.

### 6.8 Prompt template and validation gates (`prompts/h3-prompts.md`, implemented)

The `h3-prompts` LLM call uses a RISCOREG prompt template (`prompts/h3-prompts.md`, reasoning off) that emits the schema-3.6 entry. Gates (all mandatory before writing `h3-prompts.json`):

| Gate | Pass condition |
|---|---|
| G1 Format | I2VA units: alignment line literal and first, then blank line, then fields in fixed order (`subject_definitions:` → `integrated_multimodal_description:` → `overall_soundscape:` → `non_diegetic_music:`); headers plain text with colons; field text on the next line. `text` units: `subject_definitions:` + the three core fields in the same order, with no alignment line and no `<Picture 1>`. `non_diegetic_music` is `N/A` when no score. |
| G2 Duration | `segments[]` covers 0..D with no gaps; no trailing dead air; no `[Shot 1]` timestamp; any `[Shot n>1]` cut time strictly increasing and inside D. |
| G3 Continuity | Identity, wardrobe (start state), location, colors, materials, key objects match the render unit + covering beats; named facts identical across `anchor_prompt`, `subject_definitions`, and `integrated_multimodal_description`; `final_state` states the end state. |
| G4 Camera | Framing matches `shot.camera`; motion uses official vocabulary with type + amplitude + speed; no stacked tags; no 3-step sandwich; cuts only for new information. |
| G5 Audio placement | Dialogue/singing/diegetic music only in `integrated_multimodal_description`; `overall_soundscape` 1–4 sentences without them; `non_diegetic_music` 1–3 sentences or `N/A`. |
| G6 Grounding | Movement order, delivery-mode wording, and clothing coverage trace to `rag_grounding` hits + parent docs; no invented physical facts; `rag_grounding` recorded with the chosen delivery mode on every query result (validated in the unit's rating branch) and `error` per failed query. |
| G7 Register & rating | Observation-only physical facts (can the camera film the result?); positive phrasing, no negative prompts and no vague negations (write "closed lips, identical face, clothing unchanged"); one main action matched to duration; lively physical staging (no static monologue); adults only; content rating not exceeded; English only. |
| G8 Reference | `prompt_ref` equals the render-plan unit's `prompt_ref` (`h3-prompts.json#<render_unit_id>`); every render unit has exactly one prompt entry (or an explicit error entry). |

**Implementation of the gates.** The LLM returns the field bodies as `H3PromptDraft` (`subject_definitions`, `integrated_multimodal_description`, `overall_soundscape`, `non_diegetic_music`, `anchor_prompt`, `segments`, `final_state`). `steps/h3_prompts.py` compiles `prompt` deterministically from those fields using the canonical template (alignment line for I2VA modes, fixed header order, blank line between blocks), sets `render_unit_id` / `duration` / `mode` / `prompt_ref` from the render unit, strips `anchor_prompt` for `text` units, attaches `rag_grounding`, and runs the G1–G8 validators before writing. Any gate failure raises before `h3-prompts.json` is written. Render units with `mode: "reference"` are rejected up front (unsupported in V3).

### 6.9 H3-RESEARCH.md review outcomes

- **Coverage:** `H3-RESEARCH.md` documents **I2VA only** (alignment line + four fields + production rules + filled example). T2VA and reference-mode templates are not documented; L2VA appears only as a header warning. V3 therefore adopts the I2VA template for `image` / `continue_from_previous`, derives the `text` (T2VA) variant as the three core fields without I2VA-only parts, and blocks `reference`.
- **Discrepancy with the `riscor-minimax-prompt` skill worked example:** the skill's `prompt.txt` omits `subject_definitions:` and writes cut lines without the `[Shot n]` label (`At 00:05.000, ...`), while `H3-RESEARCH.md` shows both `<Subject n>` definitions and `[Shot 2] At 00:0X.XXX, ...`. V3 follows `H3-RESEARCH.md` as canonical; the skill example is treated as a legacy variant.
- **Confirmation:** no camera 3-step rule, no negative-prompt usage (positive phrasing only), and no mixing of I2VA with reference conditioning in one request — all consistent with V2 and the skill.
- **Gaps to research before implementing `image`/`continue_from_previous` at scale:** exact T2VA prompt template, L2VA template (if end-frame conditioning is ever used), reference-mode format, whether `subject_definitions` is strictly optional in the API, and the anchor image generation step.

### 6.10 Worked example (illustrative, I2VA unit)

Render unit `ru-shot-01-01`: `duration: 8`, `mode: "image"`, one character (Ananya, visible in `Picture 1`: shoulder-length dark hair, indigo cotton sari with rust border), location rice-field terrace at dawn, camera = medium shot with a slow, small-amplitude push-in, action = she wrings water from her sari pallu and looks toward the path. Segments: 0–2 s wringing, 2–5 s wringing harder and turning, 5–8 s she looks down the path; soundscape = water trickling, cloth dripping, distant birds; no score → `N/A`.

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

subject_definitions:
<Subject 1> is the young woman in Picture 1: shoulder-length dark hair, indigo cotton sari with a rust border, worn draped over her left shoulder.

integrated_multimodal_description:
[Shot 1] Live-action, soft dawn light, flooded rice-field terrace. <Picture 1> is the 0.00-second frame: <Subject 1> stands at the terrace edge facing camera-left, holding the wet end of her sari pallu in both hands. From this frame, she twists the cloth tightly with both hands; water runs over her fingers and drips into the paddy below. She shifts her weight, wrings the cloth a second time, then lets the pallu fall and turns her head toward the path behind her, her eyes tracking along it. The camera pushes in with small amplitude at slow speed.

overall_soundscape:
A steady trickle of water into the paddy, the soft drip of wet cloth, and distant morning birdsong.

non_diegetic_music:
N/A
```

For `mode: "text"` the same fields are emitted starting at `subject_definitions:` (omit the alignment line and all `<Picture 1>` references; describe the setting directly). For `mode: "continue_from_previous"`, `<Picture 1>` is the previous unit's final frame and the `final_state` of that unit must match this unit's 0.00 s state. The JSON entry for this unit carries `render_unit_id`, `mode`, `prompt_ref`, `prompt` (the full text above), the individual field strings, `anchor_prompt`, `segments`, `final_state`, and `rag_grounding`.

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
| 8 | `h3-prompts` | Yes (1 call per render unit; plus hybrid RAG search and deterministic delivery-mode selection) | `prompts/h3-prompts.md` | Implemented |
| 9 | `clips` | External MiniMax H3 generation (consumes prompts) | none (uses `h3-prompts.json`) | **Not implemented** |
| 10 | `edit-plan` | No — deterministic timeline | none | **Not implemented** |
| 11 | `final.mp4` assembly | No — deterministic render/mux | none | **Not implemented** |

Notes:

- `coverage-segments` has no prompt because SPEC section 4 defines every decision as a comparison, lookup, split, or merge ("No LLM call for boundaries or duration"). Its input model's `model`/`base_url`/`api_key` fields are unused.
- `h3-render-plan` likewise accepts unused LLM fields and takes no RAG arguments: `--top-k`, `--docs-dir`, `--chroma-dir`, `--mode` (alias `--delivery-mode`) belong to `h3-prompts` (and `run`). `--rating` (alias `--content-rating`) is accepted by every subcommand via the common arguments; deterministic steps ignore it.
- `h3-prompts` is the only step that reads the shared RAG store. Its delivery-mode selection is deterministic (part of the RAG-grounding phase, before the LLM call); the LLM call itself is one prompt per render unit.
- `rag-prep` and `h3-render-plan` are the deterministic bridge around the LLM authoring step.

### 9.1 Pipeline parameters: `rating` and `mode`

Two first-class pipeline parameters mirror the RAG search filters (`rating`, `mode`):

| Parameter | CLI | Programmatic | Default | Commands | Semantics |
|---|---|---|---|---|---|
| `rating` | `--rating {sfw,nsfw}` (alias `--content-rating`) | `PipelineContext.rating` (alias property `content_rating`); `StoryVideoPipeline.run(rating=...)`; `run_h3_prompts(rating=...)` | `nsfw` (`DEFAULT_CONTENT_RATING`) | Every subcommand (common argument); consumed by `parse-story`, `scenes`, `scene-beats`, `rag-prep`, `h3-prompts` | Story content rating. Sets the requested content rating in LLM prompt contexts and the `rating` column written by `rag-prep`. In `h3-prompts` it is the **fallback unit rating**: a render unit with linked CSV row(s) uses the row's `rating`; a unit with no linked row uses this value. Also bounds SFW prompt content (gate G7). Deterministic steps (`coverage-segments`, `h3-render-plan`, `rag-ingest`) accept it for CLI parity but do not use it. |
| `mode` | `--mode <delivery-mode>` (alias `--delivery-mode`) | `PipelineContext.mode` (alias property `delivery_mode`); `StoryVideoPipeline.run(mode=...)`; `run_h3_prompts(mode=...)` | unset - auto-classify per render unit from covered beats, defaulting to `normal` | `h3-prompts`, `run` only | Explicit **delivery-mode override** applied to every render unit. Must be one of the 20 taxonomy tags in the rating branch of each unit's effective unit rating. An invalid value for any unit aborts before any LLM call and lists the allowed modes. The effective mode (override or classified) rewrites the CSV query tail, filters `hybrid_search(..., rating=<unit rating>, mode=<effective mode>)`, and is recorded on every `rag_grounding[].mode`. Not the render-unit `mode` (`text` / `image` / `continue_from_previous` from `render-plan.json`). |

Notes:

- `--content-rating` and `--delivery-mode` remain accepted as aliases for backward compatibility; the canonical names are `--rating` and `--mode`.
- Command line precedence: the `h3-prompts` / `run` flags set the pipeline context once; a per-unit linked CSV row's `rating` still takes precedence for that unit's search, while an explicit `--mode` overrides the per-unit classifier for every unit.
- `run --rating ... --mode ...` applies the rating to every step and the mode override to the `h3-prompts` step.
- Render-unit `mode` is never set from the CLI; it comes from `render-plan.json` (`text` today; `image` / `continue_from_previous` supported by prompt generation; `reference` rejected).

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
│   └── h3-prompts.json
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

### Implemented (8 steps, CLI + `run --up-to`, `--rating` / `--mode` parameters)

`parse-story` → `scenes` → `scene-beats` → `coverage-segments` → `rag-prep` → `rag-ingest` → `h3-render-plan` → `h3-prompts`

Current artifacts for `rice-fields`: `parse-story.json`, `scenes.json`, `scene-beats.json`, `coverage-segments.json` (3 segments / 5 shots), `render-plan.json` (5 render units), `rag_docs/to_be_ingested.txt` (5 rows), 5 authored docs, shared store 105 chunks / 105 BM25 entries, `h3-prompts.json` (5 prompt entries, one per render unit).

### Yet to implement

1. **`clips`** — MiniMax H3 generation, one clip per render unit into `<story>/clips/` (I2VA first-frame image prerequisite for `image` / `continue_from_previous` units).
2. **`edit-plan`** — deterministic EDL (schema 3.7).
3. **`final.mp4`** — assembly/mux.

### V3 spec + h3-prompts changes landed

- Section 6 rewritten around `H3-RESEARCH.md`: canonical I2VA template, field order, mandatory alignment line, three core fields, subject/wardrobe mapping, mode mapping, anchor prompt, camera vocabulary, RAG grounding moved unchanged.
- **Delivery-mode decision (accepted):** decided per render unit inside `h3-prompts` before hybrid search - deterministic lexical classification from covered beats' action/dialogue + unit rating into the allowed SFW/NSFW taxonomy, default `normal` when ambiguous, optional `--mode` (alias `--delivery-mode`) override, recorded on `rag_grounding[].mode` (sections 6.2 and 9.1).
- **Pipeline `rating` / `mode` parameters:** canonical CLI `--rating {sfw,nsfw}` (alias `--content-rating`; all commands, default `nsfw`) and `--mode <delivery-mode>` (alias `--delivery-mode`; `h3-prompts` and `run`), backed by `PipelineContext.rating` / `.mode` properties and `StoryVideoPipeline.run(rating=..., mode=...)` / `run_h3_prompts(...)`; documented in section 9.1 and covered by `test_cli_and_pipeline_accept_rating_and_mode_parameters`.
- Schema 3.6 extended with `mode`, `prompt_ref`, `subject_definitions`, `integrated_multimodal_description`, `overall_soundscape`, `non_diegetic_music`, `anchor_prompt` alongside `prompt`, `segments`, `final_state`, `rag_grounding`; implemented in `schemas/h3_prompts.py` (`H3PromptEntry`, `H3PromptDraft`, `PromptSegment`, `RagQueryResult`, `RagMatch`).
- `prompts/h3-prompts.md` (RISCOREG), `steps/h3_prompts.py` (grounding + delivery mode + LLM call + G1–G8 gates), CLI `h3-prompts` (`--top-k`, `--mode` / alias `--delivery-mode`, `--docs-dir`, `--chroma-dir`), `PIPELINE_ORDER` + `run --up-to h3-prompts`, and smoke tests added.
- Sections 0, 1, 2, 3.5, 4 (unchanged), 11, 12, 13 reconciled with V3 (I2VA terminology, T2VA derived for `text` mode, `reference` unsupported).

### V2 conformance landed in code

- `steps/h3_render_plan.py` is deterministic and RAG-free: reads only `scene-beats.json` + `coverage-segments.json`, emits structural render units (schema 3.5), drops the shared-store access, CSV/queue derivation fallback, `rag_grounding`, `DEFAULT_TOP_K`, and the `entries_path` result field.
- `schemas/render_plan.py` is trimmed to schema 3.5; `RagQueryResult` / `RagMatch` moved to `schemas/h3_prompts.py`, with `mode` added to the query result so the delivery-mode filter is recorded.
- `pipeline.py` / `cli.py`: `h3-render-plan` takes no RAG arguments; `--top-k` was removed from `h3-render-plan` and now lives on `h3-prompts` (and `run`) alongside `--mode` (alias `--delivery-mode`); `--docs-dir` / `--chroma-dir` remain on `rag-prep`, `rag-ingest`, `h3-prompts`, `run`. `--rating` (alias `--content-rating`) is the canonical rating flag on all commands (section 9.1).
- Smoke tests and README updated accordingly.

---

## 12. Open options and research gaps (not adopted in V2/V3)

- **3-step camera pattern ("wide shot camera → any shot camera → wide shot camera"):** not in V1 or current code. If adopted later, it belongs in `h3-prompts` (section 6) as an explicit rule that opens/closes each coverage segment with the wide camera while middle shots use their planned `camera`. Not a V2/V3 requirement.
- **Fixed 10 s duration mode** (section 5) remains optional; the discrete menu is the default.
- **T2VA prompt template:** V3 derives the `text`-mode format (three core fields, no alignment line / `<Picture 1>`) because `H3-RESEARCH.md` covers I2VA only. Research the official T2VA format before relying on `text` mode at scale.
- **Reference-mode prompt format:** undocumented in `H3-RESEARCH.md`; V3 rejects `mode: "reference"` until researched.
- **L2VA (last-frame) template:** only the differing header is known; not needed unless end-frame conditioning is adopted.
- **First-frame image generation:** I2VA needs the actual 0.00 s image (`Picture 1`). How `anchor_prompt` becomes that image (model/provider) is a separate planned step. This also governs whether `image` / `continue_from_previous` render units are viable.
- **`subject_definitions` optionality:** described as optional but recommended in `H3-RESEARCH.md`; V3 requires it because characters are first-class.
- **`mode` selection policy in `render-plan`:** current render plan always emits `text`; choosing `image` / `continue_from_previous` (and splitting into continuation units) is deferred.
- **Delivery-mode classifier depth:** V3 classifies delivery mode with a deterministic per-mode keyword lexicon over the covered beats' action/dialogue + unit rating (default `normal`). Replacing it with a semantic/LLM classifier is a future option; `--mode` (alias `--delivery-mode`) remains the explicit override in the meantime.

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
→ Per-render-unit delivery-mode selection (covered beats action/dialogue + unit rating from linked CSV row / --rating fallback; default normal; optional --mode [alias --delivery-mode] override)  [deterministic]
→ RAG search per render unit (rating + delivery-mode filters, hybrid + parent expansion)
→ H3 Prompt per Render Unit in the H3 template (I2VA: alignment line + subject_definitions + integrated_multimodal_description + overall_soundscape + non_diegetic_music + anchor_prompt; T2VA-style text mode without alignment line; rag_grounding)  [LLM: h3-prompts.md]
→ First-frame image from anchor_prompt (I2VA units only)              [PLANNED, prerequisite]
→ One Clip per Render Unit (I2VA image+text or T2VA text)             [PLANNED]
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
- **H3 receives** an explicit integer duration and, per `H3-RESEARCH.md`, a prompt in the fixed field order (I2VA alignment line first when a first-frame image is used) containing the subject's visible identity + wardrobe, location reference, the shot's own camera motion, audio fields, and timecoded segments filling the whole duration.
- **`h3-prompts` is where the H3 prompt format lives** (section 6) and where delivery mode is chosen per render unit before the rating-filtered hybrid search; `h3-render-plan` stays structural and RAG-free.
- **Clip candidates and selection removed.** Each render unit produces one clip for the edit.
