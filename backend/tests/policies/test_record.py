"""The script that records the vectors of the measure, run with a fake model."""

import base64
import importlib.util
import json
import struct
from pathlib import Path
from types import ModuleType

import pytest
from sqlmodel import Session, select

from app import policies
from app.core.config import settings
from app.models import PolicyPassage
from tests.policies.conftest import vector

ROOT = Path(__file__).parents[3]
SCRIPT = ROOT / "backend" / "scripts" / "record_policy_vectors.py"
QUESTIONS = ROOT / "data" / "policy_questions.json"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("record_policy_vectors", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_text_that_the_search_would_embed_is_recorded(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = load_script()
    path = tmp_path / "recordings" / "vectors.json"
    monkeypatch.setattr(script, "VECTORS", path)
    monkeypatch.setattr(policies, "embed_with_model", lambda _: vector(0.5, -0.25))

    script.main()

    asked = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    prompts = {
        policies.query_prompt(entry["question"])
        for entry in asked["questions"] + asked["calibration"]
    }
    prompts |= {
        policies.passage_prompt(passage.text)
        for passage in session.exec(select(PolicyPassage)).all()
    }
    written = path.read_bytes()
    recorded = json.loads(written)
    assert recorded["model"] == settings.EMBEDDING_MODEL
    assert set(recorded["vectors"]) == prompts
    for encoded in recorded["vectors"].values():
        values = struct.unpack("<768e", base64.b64decode(encoded))
        assert list(values) == vector(0.5, -0.25)
    # One entry on each line, between the first and the last
    assert written.count(b"\n") == len(prompts) + 2
    assert written.endswith(b"}}\n")
    assert b"\r" not in written
