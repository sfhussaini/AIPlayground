Here is the consolidated, English-language guide to **I2VA (Image-to-Video-Audio)** on MiniMax H3, bringing together the official API structure, the mandatory alignment instruction, the three core prompt fields, and the production rules into one complete reference.

---

## What I2VA Is

I2VA is one of H3's four **frame-conditioned base modes**, defined as **T2VA plus a first-frame instruction, developing forward from that frame**. The API implements it as "Mode 2: image-to-video using a first-frame image and text".

The first image is not a mood reference — it is the **literal 0.00-second frame**, and the prompt's job is to describe what happens *next*, not to re-describe the image as a new scene. `Picture 1` owns the static frame; the prompt explains what moves from there. The image supplies identity, product shape, composition, and styling; the text drives motion, camera, and sound.

---

## The Complete I2VA Prompt Template

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

subject_definitions:
<Subject 1> is [the person/object in Picture 1]: [visible appearance — hair, clothing, build, distinguishing marks].
[Add <Subject 2> only if another reusable entity must be named. Visible appearance only; no personality or backstory.]

integrated_multimodal_description:
[Shot 1] [Derived style], [lighting], [setting anchored to Picture 1]. <Picture 1> is the 0.00-second frame: establish composition, subject identity, clothing, colors, key objects, and spatial relationships that must remain consistent. [Describe the first action that begins from this frame, then the forward development: one main action → visible change → camera movement].
[Shot 2] At 00:0X.XXX, [next shot continuing the forward path].

overall_soundscape:
[1–4 sentences: ambient environment, physical action sounds, non-verbal human sounds. Do not repeat dialogue, singing, or diegetic music.]

non_diegetic_music:
[1–3 sentences: instruments, tempo, rhythm, dynamics; or N/A.]
```

**Field order is fixed:** alignment instruction → blank line → `subject_definitions:` → `integrated_multimodal_description:` → `overall_soundscape:` → `non_diegetic_music:`. Section headers must be plain text with colons; without them, the model tends to invent a narrator.

---

## Part One: The Mandatory Alignment Instruction

I2VA **must** open with this exact line, followed by one blank line:

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.
```

This is a **first-line contract**, not a suggestion. The wording is fixed; `Picture 1` is the actual first frame at 0.00 seconds and belongs to `[Shot 1]`. Without this header, the model may treat the image as loose inspiration rather than a pixel-level anchor.

**Critical distinction:** I2VA's opening sentence is **different** from L2VA's. L2VA lands on the image at the video's end and uses a different header ("`<Picture 1> (from [Shot N]) aligns with the S.SS-second mark`"). Do not reuse one header for the other.

---

## Part Two: The Three Core Fields

### 1. `integrated_multimodal_description:`

This is the audiovisual timeline. It must contain, in playback order: **visuals, action, shot structure, speaker IDs, dialogue, singing, and diegetic sound**.

**Opening style.** `[Shot 1]` states the overall style and initial composition. For I2VA, **derive the style from the first-frame image** rather than inventing one. Named styles include Cinematic, live-action, 2D-animated, 3D CG, claymation, watercolor, and vintage film.

**Shot rules.** `[Shot 1]` takes **no timestamp**. Every later shot opens with a strictly increasing cut time inside the video duration:

```text
[Shot 2] At 00:03.500, the camera cuts to...
```

Cut phrasings are standard: "the camera cuts to," "the shot cuts to," "the shot transitions to," "the shot changes to," "the shot switches to." A cut must introduce **new information** about subject, space, state, viewpoint, or time — if only distance or a slight angle changes, use camera motion instead.

**Camera motion.** Always specify **type + amplitude + speed**; never leave the camera unspecified. Valid types include Zoom In/Out, Push In/Pull Out, Pan Left/Right, Truck Left/Right, Tilt Up/Down, Pedestal Up/Down, Arc Shot, Tracking Shot, Static Shot, Shake Slightly/Strongly, POV, and Roll Clockwise/Counterclockwise.

**Subject consistency.** Character identity, clothing, colors, key objects, and spatial relationships inherited from `Picture 1` must remain consistent throughout. Lively physical staging is required — characters must **never** just stand static and deliver monologues straight into camera; every scene needs active physical staging and character interaction.

**Dialogue formatting.** Use stable speaker IDs such as `(S1)` and wrap spoken lines as:

```text
(S1) says: <d>[English] I didn't think it would arrive today.</d>
```

Speaker IDs persist across shots. Dialogue, singing, and diegetic music belong **here**, along the timeline — not in `overall_soundscape`.

### 2. `overall_soundscape:`

A **1–4 sentence** summary of ambient environment, physical action sounds, and non-verbal human sounds across the whole video. Do **not** repeat dialogue, singing, or diegetic music here — those are already in the multimodal description.

### 3. `non_diegetic_music:`

A **1–3 sentence** description of score the characters cannot hear, focusing on instruments, tempo, rhythm, and dynamics. If there is no score, write **`N/A`** explicitly rather than leaving the field blank.

---

## Part Three: `subject_definitions` (Optional but Recommended)

When identity matters, name the reusable entities visible in `Picture 1` so the description can refer to them consistently:

```text
subject_definitions:
<Subject 1> is the young woman in Picture 1: shoulder-length dark hair, grey linen shirt, thin silver necklace.
```

Write **visible appearance only** — hair, clothing, build, distinguishing marks, carried items. Do **not** write personality, backstory, or voice. If the first frame has only one clear subject and no reusable prop, this field can be minimal, but the three core fields must still appear.

---

## Filled I2VA Example

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

subject_definitions:
<Subject 1> is the young woman in Picture 1: shoulder-length dark hair, grey linen shirt, thin silver necklace.

integrated_multimodal_description:
[Shot 1] Live-action, natural window light, quiet apartment interior. <Picture 1> is the 0.00-second frame: <Subject 1> stands by a wooden table, facing camera-left, hands resting on the table edge. From this frame, she slowly lifts her right hand, picks up a folded letter from the table, and unfolds it. The camera holds a static shot. (S1) says: <d>[English] I didn't think it would arrive today.</d>
[Shot 2] At 00:04.800, the camera cuts to a close-up of <Subject 1>'s face. Her eyes move across the page, then stop. Her jaw tightens slightly. She does not speak. The camera pushes in with small amplitude at slow speed.

overall_soundscape:
Quiet room tone; soft paper rustle as the letter unfolds; a faint street hum through closed glass; the subtle creak of the wooden table.

non_diegetic_music:
Sparse solo piano, slow tempo, soft dynamics, with a single low sustained note entering in the final second.
```

---

## Key Rules and Common Failure Modes

| Rule | What it means in practice |
|---|---|
| **Alignment line first, then blank line** | Do not begin with `subject_definitions:` or the description. The exact I2VA sentence comes first. |
| **`Picture 1` is the 0.00s frame, not a mood board** | Describe what is actually visible as the starting state, then move forward. |
| **Develop forward, don't re-describe** | Anchor the frame, then describe the next action and continuous change — not a new scene. |
| **`[Shot 1]` has no timestamp** | Only `[Shot 2]` onward get `At 00:0X.XXX` cut times. |
| **Three core fields stay separate and ordered** | `integrated_multimodal_description` → `overall_soundscape` → `non_diegetic_music`. Never merge audio into the visual description. |
| **Write `N/A` for no score** | Do not leave `non_diegetic_music` blank. |
| **Positive phrasing for retention** | Write "fixed camera, closed lips, identical face, clothing unchanged" rather than vague negations. |
| **One main action, match action to duration** | A short clip should contain one clear event; only add shots when visual information genuinely changes. |
| **Do not mix I2VA with reference mode** | First-frame conditioning and multi-reference conditioning are mutually exclusive in one request. |

**Aspect ratio note:** In I2VA, the aspect ratio is **determined by the input image**, and the API `ratio` parameter is always `"adaptive"`. You do not specify a ratio for I2VA the way you do for T2VA.