#!/usr/bin/env python3
"""
comfy-h3-prompts.py

Reads:
    data/stories/<story-short-name>/jsons/h3-prompts.json
Writes:
    data/stories/<story-short-name>/jsons/comfy-h3-prompts.json

Output structure:
{
  "shots": [
    {
      "duration": <seconds>,
      "h3_prompt": "<I2VA prompt>"
    },
    ...
  ]
}

The `h3_prompt` is assembled for I2VA (Image-to-Video with Audio):
  - subject_definitions
  - integrated_multimodal_description
  - overall_soundscape
  - non_diegetic_music

Usage:
    .\\.venv\\Scripts\\python.exe comfy-h3-prompts.py --story-short-name rice-fields
"""

import argparse
import json
from pathlib import Path


def build_h3_prompt_i2va(unit: dict) -> str:
    """Assemble the I2VA H3 prompt string from a render unit."""
    sections = []

    subject = (unit.get("subject_definitions") or "").strip()
    if subject:
        sections.append(f"subject_definitions:\n{subject}")

    imd = (unit.get("integrated_multimodal_description") or "").strip()
    if imd:
        sections.append(f"integrated_multimodal_description:\n{imd}")

    soundscape = (unit.get("overall_soundscape") or "").strip()
    if soundscape:
        sections.append(f"overall_soundscape:\n{soundscape}")

    music = (unit.get("non_diegetic_music") or "").strip()
    if music:
        sections.append(f"non_diegetic_music:\n{music}")

    return "\n\n".join(sections)


def transform(data: list) -> dict:
    """Convert the h3-prompts.json list into the shots structure."""
    shots = []
    for unit in data:
        shots.append({
            "duration": unit["duration"],
            "h3_prompt": build_h3_prompt_i2va(unit),
        })
    return {"shots": shots}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert h3-prompts.json into comfy-h3-prompts.json (I2VA shots)."
    )
    parser.add_argument(
        "--story-short-name",
        required=True,
        help="Story short name, e.g. 'rice-fields'. Used to build input/output paths.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    base_dir = Path("data") / "stories" / args.story_short_name / "jsons"
    input_path = base_dir / "h3-prompts.json"
    output_path = base_dir / "comfy-h3-prompts.json"

    if not input_path.is_file():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    with input_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    result = transform(data)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"Input : {input_path}")
    print(f"Output: {output_path}")
    print(f"Wrote {len(result['shots'])} shot(s).")


if __name__ == "__main__":
    main()