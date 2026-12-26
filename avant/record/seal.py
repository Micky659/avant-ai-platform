"""Canonical text, hashes, the seal and the reader's random draw.

The browser page repeats this file in JavaScript (web/reader/src/seal.js), so everything here uses
only operations with one possible result in both languages: sorted keys, no spaces, UTF-8, and no
floating-point numbers inside a record.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

FORMAT = "claim-record/0.1"
UNSEALED = ("seal", "samples")     # added after sealing, so not part of the sealed content


class SealError(ValueError):
    pass


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def text_digest(text: str) -> str:
    """Hash of a sentence, ignoring only differences in white space."""
    return sha256_hex(re.sub(r"\s+", " ", text).strip())


def _plain(value: Any, path: str = "record") -> None:
    if isinstance(value, float):
        raise SealError(f"{path}: decimal numbers are not allowed in a record; write them as text.")
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise SealError(f"{path}: every key must be text.")
            _plain(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _plain(v, f"{path}[{i}]")
    elif not (value is None or isinstance(value, (str, int, bool))):
        raise SealError(f"{path}: {type(value).__name__} cannot be stored.")
    elif isinstance(value, int) and not isinstance(value, bool) and abs(value) > 2**53 - 1:
        raise SealError(f"{path}: the number is too large.")


def canonical(value: Any) -> str:
    _plain(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_seal(record: dict[str, Any]) -> str:
    return sha256_hex(canonical({k: v for k, v in record.items() if k not in UNSEALED}))


def sealed(record: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in record.items() if k not in UNSEALED}
    return {**body, "seal": compute_seal(body)}


def seal_ok(record: dict[str, Any]) -> bool:
    return bool(record.get("seal")) and compute_seal(record) == record["seal"]


def draw_order(seal: str, reader_random: str, claim_ids: list[str]) -> list[str]:
    """The reader's order of claims. Nobody can choose it: the seal is fixed before the reader's number exists."""
    seed = sha256_hex(f"{seal}|{reader_random}")
    return sorted(claim_ids, key=lambda cid: (sha256_hex(f"{seed}|{cid}"), cid))
