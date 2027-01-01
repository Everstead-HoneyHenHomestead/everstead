"""Home search's plain-language matching (0.6.26).

A small sentence model on this PC turns a question into numbers and compares
them with Everstead's own example phrases. It returns the id of the closest
answer, never text, and nothing it says is ever run: the answer, its buttons
and its approval cards are built by the usual code. It comes after the exact
rules (task words, word-for-word phrases, "send a file", "download <app>") and
instead of the older word-overlap matching, which stays as the fallback when
the model can't load.

Three outcomes: sure (show that answer), close (a "Closest matches" row) or
not sure (as before: Search the web, the local AI if it's on).

Everything stays on this PC. The model and its lines are described in
closest_model.json, so a different model can replace it without code changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

MANIFEST_FILE = Path(__file__).with_name("closest_model.json")
EXAMPLES_FILE = Path(__file__).with_name("closest_examples.json")
APP_ROOT = Path(__file__).resolve().parents[2]          # /opt/everstead, or the source folder

SURE, CLOSE, NOT_SURE = "sure", "close", "not_sure"
MAX_CHOICES = 3


@dataclass(frozen=True)
class Decision:
    kind: str                       # SURE, CLOSE or NOT_SURE
    ids: tuple[str, ...] = ()       # the answer (SURE) or the closest ones (CLOSE)
    score: float = 0.0


def decide(ranked: Sequence[tuple[str, float]], not_sure_below: float, sure_lead: float) -> Decision:
    """Ranked (answer id, score), best first -> sure, close or not sure."""
    if not ranked or ranked[0][1] < not_sure_below:
        return Decision(NOT_SURE, (), float(ranked[0][1]) if ranked else 0.0)
    best_id, best = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else -1.0
    if best - runner_up >= sure_lead:
        return Decision(SURE, (best_id,), float(best))
    close = tuple(i for i, s in ranked[:MAX_CHOICES] if s >= not_sure_below)
    return Decision(CLOSE, close, float(best))


def load_manifest(path: Path = MANIFEST_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_examples(path: Path = EXAMPLES_FILE) -> dict[str, list[str]]:
    """Extra example phrases for the model only ({"intent:pc_slow": [...]})."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    examples = data.get("examples", {}) if isinstance(data, dict) else {}
    return {str(k): [str(p) for p in v] for k, v in examples.items() if isinstance(v, list)}


def load_leave_out(path: Path = EXAMPLES_FILE) -> set[tuple[str, str]]:
    """Task words too general for the model ("computer" isn't only the file manager)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    leave = data.get("leave_out", {}) if isinstance(data, dict) else {}
    return {(str(k), str(p)) for k, v in leave.items() if isinstance(v, list) for p in v}


def answer_phrases(intents: Iterable, tasks: Iterable, examples: Optional[dict] = None,
                   leave_out: Optional[set] = None) -> list[tuple[str, str]]:
    """Every (answer id, example phrase) the model may pick from."""
    leave_out = load_leave_out() if leave_out is None else leave_out
    phrases = [("intent:" + i.id, p) for i in intents for p in i.phrases]
    phrases += [("task:" + t.key, w) for t in tasks for w in t.words if ("task:" + t.key, w) not in leave_out]
    known = {a for a, _ in phrases}
    for answer, more in (examples if examples is not None else load_examples()).items():
        if answer in known:
            phrases += [(answer, p) for p in more]
    return phrases


def model_folder(manifest: dict, environ=os.environ) -> Path:
    """Installed: /opt/everstead/models/<folder>. From source: build/models/<folder>."""
    override = environ.get("HORIZON_CLOSEST_MODEL_DIR", "")
    if override:
        return Path(override)
    installed = APP_ROOT / "models" / manifest["folder"]
    if installed.is_dir():
        return installed
    return APP_ROOT / "build" / "models" / manifest["folder"]


def _version_libraries() -> None:
    """The .deb keeps onnxruntime per Python version in lib/py3XY."""
    folder = APP_ROOT / "lib" / f"py{sys.version_info[0]}{sys.version_info[1]}"
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.append(str(folder))


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class OnnxMeanPool:
    """A sentence model in ONNX format: tokens -> vectors -> mean -> unit length."""

    def __init__(self, model_path: Path, tokenizer_path: Path, max_tokens: int = 128, threads: int = 2):
        _version_libraries()
        import numpy as np                      # noqa: F401  (from the system, python3-numpy)
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self._np = np
        self.tok = Tokenizer.from_file(str(tokenizer_path))
        self.tok.enable_truncation(max_tokens)
        self.tok.enable_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def encode(self, texts: Sequence[str], batch: int = 64):
        np = self._np
        rows = []
        for start in range(0, len(texts), batch):
            encs = self.tok.encode_batch(list(texts[start:start + batch]))
            ids = np.array([e.ids for e in encs], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self.session.run(None, feed)[0]
            weights = mask[..., None].astype(np.float32)
            pooled = (hidden * weights).sum(1) / np.maximum(weights.sum(1), 1e-9)
            rows.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9))
        return np.vstack(rows) if rows else np.zeros((0, 0), dtype=np.float32)


class ClosestAnswers:
    """Loads the model once (off the GUI thread) and ranks Everstead's answers.

    ``phrases`` gives the (answer id, phrase) list; it's read when the model
    loads. Until it has loaded, or if it can't, ``ready`` is False and Home
    uses the older matching."""

    def __init__(self, phrases: Callable[[], list[tuple[str, str]]],
                 manifest: Optional[dict] = None,
                 folder: Optional[Path] = None,
                 cache_dir: Optional[Path] = None,
                 encoder_factory: Optional[Callable[[dict, Path], object]] = None,
                 check_files: bool = True) -> None:
        self.manifest = manifest if manifest is not None else load_manifest()
        self._phrases = phrases
        self._folder = folder
        self._cache_dir = cache_dir if cache_dir is not None else Path(
            os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "everstead"
        self._factory = encoder_factory or self._onnx
        self._check_files = check_files
        self._lock = threading.Lock()
        self._loaded = False
        self._encoder = None
        self._vectors = None
        self._ids: list[str] = []
        self.problem = ""                       # plain language when it couldn't load

    @property
    def not_sure_below(self) -> float:
        return float(self.manifest.get("not_sure_below", 0.47))

    @property
    def sure_lead(self) -> float:
        return float(self.manifest.get("sure_lead", 0.05))

    @property
    def ready(self) -> bool:
        return self._loaded and self._encoder is not None

    def _onnx(self, manifest: dict, folder: Path):
        files = manifest["files"]
        return OnnxMeanPool(folder / files["model"]["name"], folder / files["tokenizer"]["name"],
                            int(manifest.get("max_tokens", 128)))

    def load(self) -> bool:
        """Load the model and the phrase index. Safe to call more than once,
        from any thread. Never raises; ``problem`` says why it didn't load."""
        with self._lock:
            if self._loaded:
                return self.ready
            self._loaded = True
            try:
                folder = self._folder or model_folder(self.manifest)
                if self._check_files:
                    for info in self.manifest["files"].values():
                        path = folder / info["name"]
                        if not path.is_file():
                            self.problem = "The plain-language search model isn't installed."
                            return False
                        if sha256_of(path) != info["sha256"]:
                            self.problem = "The plain-language search model is damaged. Reinstall Everstead."
                            return False
                encoder = self._factory(self.manifest, folder)
                pairs = list(self._phrases())
                self._vectors = self._index(encoder, pairs)
                self._ids = [a for a, _ in pairs]
                self._encoder = encoder
            except ImportError as error:
                if getattr(error, "name", "") == "numpy":
                    self.problem = ("Plain-language search needs the python3-numpy package. "
                                    "Reinstalling Everstead adds it.")
                else:
                    self.problem = (f"Plain-language search isn't available with Python "
                                    f"{sys.version_info[0]}.{sys.version_info[1]} yet.")
            except Exception as error:                          # a broken file, a library problem
                self.problem = f"Plain-language search couldn't start ({type(error).__name__})."
            return self.ready

    def _index(self, encoder, pairs):
        """The phrases' vectors, kept in ~/.cache/everstead so later starts are quick."""
        import numpy as np
        key = hashlib.sha256(json.dumps([self.manifest["files"]["model"]["sha256"], pairs]).encode()).hexdigest()[:16]
        cache = self._cache_dir / f"closest-{key}.npy"
        try:
            vectors = np.load(cache, allow_pickle=False)
            if vectors.shape[0] == len(pairs):
                return vectors
        except (OSError, ValueError):
            pass
        vectors = encoder.encode([p for _, p in pairs]).astype(np.float32)
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp.npy")
            np.save(tmp, vectors, allow_pickle=False)
            os.replace(tmp, cache)
            for old in self._cache_dir.glob("closest-*.npy"):
                if old != cache:
                    old.unlink(missing_ok=True)
        except OSError:
            pass                                    # works without the cache, just slower to start
        return vectors

    def rank(self, question: str) -> list[tuple[str, float]]:
        """Answers, best first, each with its best phrase's score. [] if not ready."""
        if not self.ready or not str(question or "").strip():
            return []
        vector = self._encoder.encode([str(question)[:300]])[0]
        scores = self._vectors @ vector
        best: dict[str, float] = {}
        for answer, score in zip(self._ids, scores):
            if score > best.get(answer, -2.0):
                best[answer] = float(score)
        return sorted(best.items(), key=lambda item: -item[1])

    def decide(self, question: str) -> Decision:
        if not self.ready:
            return Decision(NOT_SURE)
        return decide(self.rank(question), self.not_sure_below, self.sure_lead)
