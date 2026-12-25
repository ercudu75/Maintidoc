"""Explicitly provisioned, revision-pinned CPU embeddings for the two vector spaces."""
from __future__ import annotations

import gc
import json
import threading
from functools import wraps
from pathlib import Path
from typing import Literal

MODELS = {
    "text": {"name": "BAAI/bge-m3", "dimensions": 1024, "normalized": True},
    "image": {"name": "sentence-transformers/clip-ViT-B-32", "dimensions": 512, "normalized": True},
}
DEFAULT_LOCK = Path(__file__).resolve().parents[2] / "config" / "model-lock.json"
MODEL_FILES = ["*.json", "*.txt", "*.model", "*.safetensors", "*.bin"]
IGNORED_FILES = ["onnx/*", "openvino/*", "pytorch_model.bin.index.json"]
# Same pinned files as the containers; used when the user cache lacks them.
PROJECT_CACHE = Path(__file__).resolve().parents[2] / "data" / "container-model-cache"


class MissingModelError(RuntimeError):
    """A pinned search model is absent from every local cache."""


def local_snapshot(name: str, revision: str, *, allow_patterns, ignore_patterns) -> str:
    """Find pinned files in the Hugging Face cache, then the project's; never download."""
    from huggingface_hub import snapshot_download

    options = dict(revision=revision, local_files_only=True,
                   allow_patterns=allow_patterns, ignore_patterns=ignore_patterns)
    try:
        return snapshot_download(name, **options)
    except FileNotFoundError as missing:
        try:
            if PROJECT_CACHE.is_dir():
                return snapshot_download(name, cache_dir=PROJECT_CACHE, **options)
        except FileNotFoundError:
            pass
        raise MissingModelError(f"Search model {name} is not available locally. "
                                "Run `uv run maintidoc provision --phase2`.") from missing


def provision(model_lock: Path = DEFAULT_LOCK) -> dict:
    """Download approved encoder files explicitly and atomically pin their commits.

    Existing locked revisions are reused. Delete/change the lock deliberately to
    upgrade a model; startup and query operations never resolve the moving main branch.
    """
    from huggingface_hub import HfApi, snapshot_download

    model_lock = Path(model_lock)
    existing = json.loads(model_lock.read_text()) if model_lock.exists() else {}
    records = {}
    for modality, descriptor in MODELS.items():
        previous = existing.get(modality)
        revision = previous["revision"] if previous else HfApi().model_info(descriptor["name"]).sha
        if previous and previous["name"] != descriptor["name"]:
            raise ValueError(f"Unexpected {modality} model in {model_lock}; review the model lock before provisioning.")
        snapshot_download(
            descriptor["name"], revision=revision,
            allow_patterns=MODEL_FILES,
            ignore_patterns=IGNORED_FILES,
        )
        records[modality] = {**descriptor, "revision": revision}
    model_lock.parent.mkdir(parents=True, exist_ok=True)
    temporary = model_lock.with_suffix(".tmp")
    temporary.write_text(json.dumps(records, indent=2) + "\n")
    temporary.replace(model_lock)
    return records


def _synchronized(method):
    """Keep a cached encoder safe when concurrent Streamlit sessions share it."""
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapped


class LocalEncoders:
    """Load one pinned encoder at a time; fail clearly when provisioning is missing."""

    def __init__(self, model_lock: Path = DEFAULT_LOCK):
        self.model_lock = Path(model_lock)
        self._lock = threading.RLock()
        self._model = None
        self._modality = None

    @_synchronized
    def descriptors(self) -> dict:
        if not self.model_lock.exists():
            raise RuntimeError("Embedding models are not provisioned. Run `uv run maintidoc provision` first.")
        result = json.loads(self.model_lock.read_text())
        for modality, expected in MODELS.items():
            descriptor = result.get(modality, {})
            if any(descriptor.get(key) != value for key, value in expected.items()) or not descriptor.get("revision"):
                raise ValueError(f"Invalid {modality} descriptor in {self.model_lock}; reprovision the expected models.")
        return result

    @_synchronized
    def _load(self, modality: Literal["text", "image"]):
        if modality not in MODELS:
            raise ValueError("Modality must be 'text' or 'image'.")
        if self._modality == modality and self._model is not None:
            return self._model
        self.release()
        from sentence_transformers import SentenceTransformer

        descriptor = self.descriptors()[modality]
        try:
            snapshot = local_snapshot(descriptor["name"], descriptor["revision"],
                                      allow_patterns=MODEL_FILES, ignore_patterns=IGNORED_FILES)
            self._model = SentenceTransformer(snapshot, device="cpu", local_files_only=True, trust_remote_code=False)
        except MissingModelError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Cannot load pinned {modality} encoder locally. Run `uv run maintidoc provision`: {exc}") from exc
        actual = self._model.get_sentence_embedding_dimension()
        if actual != descriptor["dimensions"]:
            self.release()
            raise ValueError(f"Encoder dimension mismatch: expected {descriptor['dimensions']}, got {actual}.")
        self._modality = modality
        return self._model

    @_synchronized
    def release(self) -> None:
        """Release the previous encoder before switching model/vector spaces."""
        self._model = None
        self._modality = None
        gc.collect()

    @_synchronized
    def encode_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load("text")
        lengths = [len(model.tokenizer.encode(text, add_special_tokens=True)) for text in texts]
        if any(length > model.max_seq_length for length in lengths):
            raise ValueError("Text exceeds encoder token limit; split the oversized source element before indexing.")
        return model.encode(texts, batch_size=2, normalize_embeddings=True, show_progress_bar=False).tolist()

    @_synchronized
    def encode_images(self, paths: list[Path]) -> list[list[float]]:
        if not paths:
            return []
        from PIL import Image
        model = self._load("image")
        result = []
        for path in paths:
            with Image.open(path) as source:
                rgb = source.convert("RGB")
                try:
                    result.extend(model.encode([rgb], batch_size=1, normalize_embeddings=True, show_progress_bar=False).tolist())
                finally:
                    rgb.close()
        return result

    @_synchronized
    def query(self, text: str, modality: Literal["text", "image"] = "text") -> list[float]:
        if not text.strip():
            raise ValueError("Search query cannot be empty.")
        if modality == "text":
            return self.encode_texts([text])[0]
        model = self._load(modality)
        # CLIP has a short text context; report long input instead of truncating silently.
        tokenizer = model[0].processor.tokenizer
        if len(tokenizer.encode(text)) > tokenizer.model_max_length:
            raise ValueError("Visual search query exceeds CLIP's token limit; use a shorter visual description.")
        return model.encode([text], normalize_embeddings=True, show_progress_bar=False)[0].tolist()

    @_synchronized
    def encode_photo(self, image) -> list[float]:
        """Embed an already-validated in-memory request image without indexing it."""
        model = self._load('image')
        return model.encode([image.convert('RGB')], normalize_embeddings=True, show_progress_bar=False)[0].tolist()
