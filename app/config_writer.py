from __future__ import annotations

import json
import os
import re
import tomllib
from contextlib import suppress
from pathlib import Path
from typing import Any


def write_values(path: str | Path, updates: dict[tuple[str, str], Any]) -> None:
    config_path = Path(path)
    lines = config_path.read_text(encoding="utf-8-sig").splitlines()
    pending = dict(updates)
    current_section = ""
    output: list[str] = []

    for line in lines:
        match = re.match(r"^\s*\[([^\]]+)]\s*$", line)
        if match:
            current_section = match.group(1)
        key_match = re.match(r"^(\s*)([A-Za-z0-9_]+)(\s*)=(.*)$", line)
        if key_match:
            key = key_match.group(2)
            value = pending.pop((current_section, key), None)
            if value is not None:
                line = f"{key_match.group(1)}{key}{key_match.group(3)}= {_toml(value)}"
        output.append(line)

    for section, key in sorted(pending):
        marker = f"[{section}]"
        if marker not in output:
            if output and output[-1]:
                output.append("")
            output.append(marker)
        section_index = output.index(marker)
        insert_at = section_index + 1
        while insert_at < len(output) and not output[insert_at].startswith("["):
            insert_at += 1
        output.insert(insert_at, f"{key} = {_toml(pending[(section, key)])}")

    text = "\n".join(output) + "\n"
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        # A layout this simple editor does not follow, such as a list over many lines.
        raise OSError("The config file is laid out in a way that cannot be changed here") from exc

    # Swap in a finished file, so a crash cannot leave a half-written login.
    # Keep the owner: in Docker this may run as root on the user's file.
    owner = config_path.stat()
    temporary = config_path.with_suffix(".tmp")
    temporary.touch(mode=0o600)
    temporary.write_text(text, encoding="utf-8")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # Network shares and Windows folders have no owners to keep.
        with suppress(OSError):
            os.chown(temporary, owner.st_uid, owner.st_gid)
    os.replace(temporary, config_path)


def _toml(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml(v) for v in value) + "]"
    # JSON escapes a string the way TOML wants, line breaks included.
    return json.dumps(value, ensure_ascii=False)
