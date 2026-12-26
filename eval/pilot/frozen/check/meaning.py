"""Layer 4: a small entailment model that scores whether a passage supports a sentence.

The model runs on the user's own computer through ONNX, so an offline check sends nothing anywhere.
It is optional: `pip install "avant[meaning]"`, then `avant model install` downloads it once from a
pinned revision and compares every file with the hashes below. Nothing is ever downloaded silently.

Chosen on the practice items only (eval/README.md lists the candidates and why they lost). The 8-bit
build of the same model is a third of the size but blurred the scores so much that it was dropped.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Callable
from pathlib import Path

REPO = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
REVISION = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
FILES = {
    "model.onnx": ("onnx/model.onnx", "e9238a33e07411eae1d1cef1d5f22e5f556717ce586c827581bb59598a45fe37", 1_116_115_065),
    "tokenizer.json": ("tokenizer.json", "e23095eb61ba944c7be3a5d3e8ec19e37ce7ced0daa03550bde03e83c21b3f8a", 16_316_151),
}
LABEL = f"mDeBERTa-v3 multilingual NLI ({REVISION[:7]}, full precision)"
MAX_TOKENS = 512
Score = tuple[float, float, float]  # entailment, neutral, contradiction


def home() -> Path:
    return Path(os.getenv("AVANT_MODEL_DIR", Path.home() / ".cache" / "avant" / "meaning"))


def installed(folder: Path | None = None) -> bool:
    folder = folder or home()
    return all((folder / f).is_file() and (folder / f).stat().st_size == size for f, (_, _, size) in FILES.items())


def available(folder: Path | None = None) -> bool:
    if not installed(folder):
        return False
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError:
        return False
    return True


def install(folder: Path | None = None, say: Callable[[str], None] = print) -> Path:
    """Download the model once. A file whose hash differs is deleted and refused."""
    import httpx

    folder = folder or home()
    folder.mkdir(parents=True, exist_ok=True)
    for name, (remote, digest, size) in FILES.items():
        target = folder / name
        if target.is_file() and target.stat().st_size == size and _sha(target) == digest:
            say(f"{name}: already here")
            continue
        say(f"{name}: downloading {size / 1e6:.0f} MB from huggingface.co/{REPO}")
        part = target.with_suffix(".part")
        h = hashlib.sha256()
        with httpx.stream("GET", f"https://huggingface.co/{REPO}/resolve/{REVISION}/{remote}", follow_redirects=True,
                          timeout=60) as r, open(part, "wb") as out:
            r.raise_for_status()
            for block in r.iter_bytes(1 << 20):
                h.update(block)
                out.write(block)
        if h.hexdigest() != digest:
            part.unlink()
            raise RuntimeError(f"{name}: the downloaded file does not match the expected hash and was deleted.")
        part.replace(target)
    return folder


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pair_key(premise: str, claim: str) -> str:
    return hashlib.sha256(f"{REVISION}\x1f{premise}\x1f{claim}".encode()).hexdigest()[:24]


class Meaning:
    """Scores (passage, sentence) pairs. Known pairs come from a cache file, so tests need no model."""

    label = LABEL

    def __init__(self, folder: Path | None = None, cache: Path | None = None, offline_only: bool = False):
        self.folder = folder or home()
        self.cache_path = cache
        self.cache: dict[str, Score] = {}
        if cache and cache.is_file():
            self.cache = {k: tuple(v) for k, v in json.loads(cache.read_text(encoding="utf-8")).items()}
        self.offline_only = offline_only
        self.missed = 0
        self._session = None
        self._lock = threading.Lock()

    def _load(self) -> None:
        if self._session is not None:
            return
        import onnxruntime as ort
        from tokenizers import Padding, Tokenizer, Truncation

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 2) // 2))
        self._session = ort.InferenceSession(str(self.folder / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}
        tok = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        tok.truncation = Truncation(max_length=MAX_TOKENS, strategy="only_first")
        tok.padding = Padding(pad_id=0, pad_token="[PAD]")
        self._tok = tok.compile()

    def score(self, pairs: list[tuple[str, str]], batch: int = 8,
              progress: Callable[[int, int], None] | None = None) -> list[Score]:
        keys = [pair_key(p, c) for p, c in pairs]
        todo = {k: pc for k, pc in zip(keys, pairs, strict=False) if k not in self.cache}
        if todo and self.offline_only:
            self.missed += len(todo)
            raise LookupError(f"{len(todo)} pairs are not in the score cache {self.cache_path}")
        if todo:
            import numpy as np

            with self._lock:
                self._load()
                order = sorted(todo, key=lambda k: len(todo[k][0]))
                for i in range(0, len(order), batch):
                    part = order[i:i + batch]
                    enc = self._tok.encode_batch([todo[k] for k in part])
                    feed = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                            "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                            "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64)}
                    logits = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
                    e = np.exp(logits - logits.max(axis=1, keepdims=True))
                    for k, row in zip(part, e / e.sum(axis=1, keepdims=True), strict=False):
                        self.cache[k] = tuple(round(float(x), 4) for x in row)
                    if progress:
                        progress(min(i + batch, len(order)), len(order))
        return [self.cache[k] for k in keys]

    def save(self) -> None:
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(dict(sorted(self.cache.items())), separators=(",", ":")),
                                       encoding="utf-8")
