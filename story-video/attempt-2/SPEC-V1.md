> **OBSOLETE — DO NOT USE.**
> This is **SPEC-V1**, superseded by [SPEC-V3.md](SPEC-V3.md) (via SPEC-V2.md).
> V2 consolidates the research changes: deterministic steps have no prompts
> (`coverage-segments` is rule-based, no `prompts/coverage-segments.md`),
> RAG search moves from `h3-render-plan` to `h3-prompts`, no 3-step camera
> pattern exists, and implementation status/roadmap is recorded.
> Kept for historical reference only.

# Consolidated Research (Updated): AI Story-to-Video Pipeline with MiniMax H3

Local-only pipeline. No cost analysis. No clip candidates or seed-selection stage. One render unit produces one clip.

**Changes in this revision:**

- **Characters and locations are first-class entities identified during story parsing.**
- **Character wardrobe is decided per beat.**
- Shot planner now treats wardrobe change as a cut point.
- Shot spec validity check: a shot must not cover beats where a present character changes wardrobe.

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
| **Render Unit** | One MiniMax H3 generation unit. Integer duration **4–15 s**. Derived from a shot spec. | Render plan |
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

---

## 2. Pipeline artifact chain

```text
story.txt
  → parsed-story.json            # characters + locations + continuity
  → scenes.json                  # scenes reference character_id + location_id
  → scene-beats.json             # beats carry character_wardrobe[] per character present
  → coverage-segments.json       # shot_specs[] reference beats (inherit wardrobe via covered_beats)
  → render-plan.json             # H3-legal render_units[], each ≤15s
  → h3-prompts.json              # one prompt per render unit; includes wardrobe for present characters
  → clips/                       # one generated clip per render unit
  → edit-plan.json
  → final.mp4
```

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

Shot specs cover beats. Wardrobe is inherited through `covered_beats`. A shot spec must not span a wardrobe change for the same character.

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

Reference inputs include both identity refs and wardrobe refs, drawn from the shot spec's covered beats.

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
      "prompt_ref": { "type": "string" }
    }
  }
}
```

### 3.6 `h3-prompts.json`

The prompt must include wardrobe descriptions for present characters and location references.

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
      "final_state": { "type": "string" }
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

---

## 4. Rule-based shot planner algorithm

Runs in milliseconds. Every step is a comparison, lookup, split, or merge. No LLM call for boundaries or duration.

### Step 1 — Mark candidate cut points

Walk beats in order. Between beat N and N+1, mark a candidate cut if any is true, in priority order:

1. Speaker changed.
2. Character entered or exited the characters-present set.
3. **Wardrobe changed for a character present in both beats.** *(New. If a character is present in both beats but their `character_wardrobe` entry differs, cut here. A single shot cannot span a wardrobe change.)*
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

## 6. MiniMax H3 prompt generation

One prompt per render unit, generated from shot spec + chosen duration + wardrobe resolved from covered beats.

### Formula

**Subject (+ wardrobe) + Action + Environment (location) + Camera + Lighting/Style + Constraints**

### Prompt content rules

- **Subject:** include character identity description **and** wardrobe_description from the covering beat's `character_wardrobe` entry. Wardrobe is part of the visible subject.
- **Environment:** use the `location_id` reference (description + overrides from scene). Do not re-describe the location from scratch; reference the location asset.
- **Camera:** natural action with direction, amplitude, endpoint. Example: *“The camera pans left with large amplitude at slow speed, revealing the window behind her.”* Avoid stacked camera tags.
- **Constraints:** fill the entire duration; final state anchor for continuation anchoring.

### Rules for duration D

- Timecoded segments covering **0 to D**, no gaps.
- 10 s unit → roughly **4–5 temporal segments**.
- One clear action node per segment.
- Fill whole duration with speech and physical movement; no trailing dead air.
- State the final state for continuation anchoring.
- Reference inputs: assign each a clear job (character_identity, wardrobe, location, motion, camera, style, audio).

The prompt generator receives the already-decided duration. It must not estimate duration.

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
- prompt reference
- effective duration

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

## 9. Canonical consolidated chain

```text
Story
→ Parse story (characters + locations identified here)
→ Scenes (reference character_id + location_id)
→ Beats (wardrobe decided per character per beat)
→ Coverage Segments
→ Shot Specs (camera plan + discrete duration band; inherit wardrobe via covered_beats)
→ Conform pass (split >15s, merge <4s, split across wardrobe changes)
→ Render Units (H3-legal, integer 4–15s; carry resolved character_wardrobe_refs)
→ H3 Prompt per Render Unit (includes wardrobe + location references)
→ One Clip per Render Unit
→ Edit/EDL
→ Final Video
```

### Bottom line

- **Characters and locations** are identified once, during story parsing, and referenced by ID everywhere downstream.
- **Wardrobe** is decided per beat, for each character present. It is not a character property.
- **Wardrobe change is a cut point.** A shot spec cannot span a wardrobe change for the same character; the conform pass splits such shots.
- **Shots** are identified by boundary rules (speaker change, entry/exit, wardrobe change, beat type boundary, action phase, location change), not by duration.
- **Duration** is a lookup from a discrete menu tied to shot type, then conformed to H3's 4–15 s limit.
- **Shots >15 s** split at action boundaries; **shots <4 s** merged or treated as inserts trimmed in edit.
- **H3 receives** an explicit integer duration and a prompt whose timecoded segments fill it and include wardrobe for present characters plus location reference.
- **Clip candidates and selection removed.** Each render unit produces one clip for the edit.
