import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_ollama import ChatOllama

from app.core.config import settings
from app.reading import recordings

ROOT = Path(__file__).parents[3]


@dataclass
class Server:
    """Stands where the model server would be."""

    loaded: list[dict[str, str]] = field(default_factory=list)
    lost_at: int = 0  # the question, counted from 1, that finds the connection lost
    asked: int = 0


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Server:
    fake = Server()

    def get(url: str, **_: Any) -> httpx.Response:
        request = httpx.Request("GET", url)
        return httpx.Response(200, json={"models": fake.loaded}, request=request)

    async def generate(
        _llm: ChatOllama, messages: list[BaseMessage], *_args: Any, **_kwargs: Any
    ) -> ChatResult:
        fake.asked += 1
        if fake.asked == fake.lost_at:
            raise ConnectionError
        tokens = sum(len(str(m.content)) for m in messages) // 3
        message = AIMessage(
            content=json.dumps({}),
            response_metadata={"done_reason": "stop"},
            usage_metadata={
                "input_tokens": tokens,
                "output_tokens": 1,
                "total_tokens": tokens + 1,
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(ChatOllama, "_agenerate", generate)
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    return fake


@pytest.fixture
def real(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The recordings folder, with an answer of before."""
    folder = tmp_path / "real"
    folder.mkdir()
    (folder / "kept.json").write_bytes(b"[]\n")
    monkeypatch.setattr(recordings, "DIRECTORY", folder)
    return folder


@pytest.fixture
def record(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The command, with a few documents of each kind."""
    monkeypatch.syspath_prepend(str(ROOT / "evals"))
    path = ROOT / "evals" / "record.py"
    spec = importlib.util.spec_from_file_location("record", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.evaluate, "invoices", lambda: ["inv-01", "inv-02"])
    monkeypatch.setattr(module.evaluate, "contracts", lambda: ["ct-01"])
    monkeypatch.setattr(module.evaluate, "sheets", lambda: ["ent-01"])
    return module


def files(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_a_server_with_a_loaded_model_is_left_alone(
    record: ModuleType, server: Server, real: Path, tmp_path: Path
) -> None:
    server.loaded = [{"name": "another"}]
    before = files(real)

    code = record.main(["--out", str(tmp_path / "out")])

    assert code == 2
    assert server.asked == 0
    assert files(real) == before


def test_a_lost_connection_is_counted_and_keeps_no_answer(
    record: ModuleType,
    server: Server,
    real: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server.lost_at = 2
    before = files(real)

    code = record.main(["--out", str(tmp_path / "out")])

    assert code == 1
    printed = capsys.readouterr().out
    assert "invoices/inv-02: the model does not answer, " in printed
    assert "4 documents, 4 calls asked, 1 with no saved answer\n" in printed
    assert files(real) == before
    assert recordings.DIRECTORY == real
    assert recordings.recording is False


def test_a_pass_started_again_carries_no_answer_of_the_stopped_one(
    record: ModuleType, server: Server, real: Path, tmp_path: Path
) -> None:
    staging = tmp_path / "out" / "recordings"
    staging.mkdir(parents=True)
    (staging / "stopped.json").write_bytes(b"[]\n")

    code = record.main(["--out", str(tmp_path / "out")])

    assert code == 0
    assert server.asked == 4
    saved = files(real)
    assert "stopped.json" not in saved
    assert saved["kept.json"] == b"[]\n"
    assert len(saved) == 5
