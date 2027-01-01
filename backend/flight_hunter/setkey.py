"""Save one setting in .env without showing it: uv run python -m flight_hunter.setkey SERPAPI_API_KEY"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from getpass import getpass
from pathlib import Path

from .config import Settings

NAMES = sorted(name.upper() for name in Settings.model_fields)


def save(env: Path, name: str, value: str) -> None:
    if not re.fullmatch(r"[^\s'\"#\\$]+", value):
        raise ValueError("The value is empty or has spaces, quotes, $, # or \\. Nothing was changed.")
    example = env.with_name(".env.example")
    source = env if env.exists() else example
    lines = source.read_text().splitlines() if source.exists() else []
    place = next((i for i, line in enumerate(lines) if line.startswith(f"{name}=")), None)
    if place is None:
        lines.append(f"{name}={value}")
    else:
        lines[place] = f"{name}={value}"
    # mkstemp files are private to the user from the start.
    handle, temporary = tempfile.mkstemp(dir=env.parent, prefix=".env.")
    with os.fdopen(handle, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(temporary, env)


def main() -> None:
    name = sys.argv[1].upper() if len(sys.argv) == 2 else ""
    if name not in NAMES:
        sys.exit("Usage: python -m flight_hunter.setkey NAME, where NAME is one of " + ", ".join(NAMES))
    value = getpass(f"Paste {name} and press Enter (it is not shown): ")
    # Google shows app passwords in groups of four, with spaces that are not part of them.
    value = re.sub(r"\s", "", value)
    try:
        save(Path(".env"), name, value)
    except ValueError as e:
        sys.exit(str(e))
    print(f"{name} saved. Restart the backend to use it.")


if __name__ == "__main__":
    main()
