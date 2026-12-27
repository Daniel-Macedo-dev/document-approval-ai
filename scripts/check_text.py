"""Text checks over the files whose NUL separated paths arrive on standard input."""

import sys
import tomllib
from pathlib import Path

import yaml

SKIP_PREFIXES = (
    ".agents/skills/",
    "frontend/src/client/",
    "frontend/src/components/ui/",
)
SKIP_NAMES = {"actions.lock", "bun.lock", "uv.lock"}
MAX_BYTES = 500 * 1024
CONFLICT_STARTS = (b"<<<<<<< ", b"||||||| ", b">>>>>>> ")


def check(path: str) -> list[str]:
    data = Path(path).read_bytes()
    if b"\0" in data:  # binary file
        return []

    problems = []
    if len(data) > MAX_BYTES:
        problems.append("larger than 500 KB")

    text = data.replace(b"\r\n", b"\n")
    for number, line in enumerate(text.split(b"\n"), start=1):
        if line != line.rstrip():
            problems.append(f"line {number}: trailing whitespace")
        if line.startswith(CONFLICT_STARTS) or line == b"=======":
            problems.append(f"line {number}: merge conflict marker")
    if text and not text.endswith(b"\n"):
        problems.append("no newline at the end")
    if text.endswith(b"\n\n"):
        problems.append("extra newline at the end")

    try:
        if path.endswith(".toml"):
            tomllib.loads(text.decode())
        elif path.endswith((".yml", ".yaml")):
            # Compose only: parses the structure without building custom tags
            list(yaml.compose_all(text.decode(), Loader=yaml.SafeLoader))
    except (tomllib.TOMLDecodeError, yaml.YAMLError, UnicodeDecodeError) as error:
        problems.append(f"does not parse: {error}")
    return problems


def main() -> int:
    paths = [
        path
        for path in sys.stdin.buffer.read().decode().split("\0")
        if path
        and not path.startswith(SKIP_PREFIXES)
        and Path(path).name not in SKIP_NAMES
    ]
    if not paths:  # an empty list means the caller failed, not that all is well
        sys.stdout.write("no files to check\n")
        return 1
    problems = [f"{path}: {problem}" for path in paths for problem in check(path)]
    sys.stdout.write("".join(f"{line}\n" for line in problems))
    sys.stdout.write(f"text checks: {len(paths)} files, {len(problems)} problems\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
