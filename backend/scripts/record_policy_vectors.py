"""Records the vectors that the measure of the policy search reads.

Needs the real model and no database. From backend/:
python scripts/record_policy_vectors.py
"""

import base64
import json
import struct
from pathlib import Path

from app import policies
from app.core.config import settings
from app.initial_data import PASSAGE, POLICIES_DIR

ROOT = Path(__file__).parents[2]
QUESTIONS = ROOT / "data" / "policy_questions.json"
VECTORS = ROOT / "data" / "recordings" / "policies" / "vectors.json"


def prompts() -> list[str]:
    """The texts, with their prompts, that the search would give to the model."""
    passages = [
        policies.passage_prompt(passage[2])
        for path in sorted(POLICIES_DIR.glob("POL-*.md"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if (passage := PASSAGE.fullmatch(line.strip()))
    ]
    asked = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    questions = [
        policies.query_prompt(entry["question"])
        for entry in asked["questions"] + asked["calibration"]
    ]
    return list(dict.fromkeys(passages + questions))


def encode(vector: list[float]) -> str:
    packed = struct.pack(f"<{policies.DIMENSIONS}e", *vector)
    return base64.b64encode(packed).decode()


def main() -> None:
    entries = [
        f"{json.dumps(prompt, ensure_ascii=False)}: "
        f"{json.dumps(encode(policies.embed_with_model(prompt)))}"
        for prompt in prompts()
    ]
    VECTORS.parent.mkdir(parents=True, exist_ok=True)
    head = f'{{"model": {json.dumps(settings.EMBEDDING_MODEL)}, "vectors": {{\n'
    VECTORS.write_text(
        head + ",\n".join(entries) + "\n}}\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
