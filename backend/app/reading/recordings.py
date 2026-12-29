"""Answers of the model kept in files, one per question, as LangChain's cache."""

import hashlib
import json
from pathlib import Path
from typing import Any, cast

from langchain_core.caches import RETURN_VAL_TYPE, BaseCache
from langchain_core.load import dumps, loads

DIRECTORY = Path(__file__).parents[3] / "data" / "recordings"
recording = False  # only the measuring command turns this on


class RecordingMissing(Exception):
    pass


class FileCache(BaseCache):
    """Reads the recorded answers, or with `record` writes them anew."""

    def __init__(self, model: str, *, record: bool) -> None:
        self._model = model  # LangChain's key has neither the model nor its options
        self._record = record

    def _file(self, prompt: str, llm_string: str) -> Path:
        key = json.dumps([prompt, llm_string, self._model])
        return DIRECTORY / f"{hashlib.sha256(key.encode()).hexdigest()}.json"

    def lookup(self, prompt: str, llm_string: str) -> RETURN_VAL_TYPE | None:
        if self._record:
            return None
        path = self._file(prompt, llm_string)
        if not path.is_file():
            raise RecordingMissing(path.name)  # None would send it to a model
        text = path.read_text(encoding="utf-8")
        return cast(RETURN_VAL_TYPE, loads(text, allowed_objects="core"))

    def update(self, prompt: str, llm_string: str, return_val: RETURN_VAL_TYPE) -> None:
        if not self._record:
            return
        text = dumps(list(return_val), pretty=True, ensure_ascii=False)
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        self._file(prompt, llm_string).write_bytes(f"{text}\n".encode())

    def clear(self, **kwargs: Any) -> None:
        raise NotImplementedError("recordings are committed files")
