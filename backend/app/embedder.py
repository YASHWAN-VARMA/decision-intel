"""Local sentence embeddings over ONNX Runtime (multilingual-e5-small).

Deterministic and offline once the model files exist. Optional: if the runtime or the model
files are missing, `available` is False, retrieval runs on its other two channels and says so
in the score breakdown rather than pretending.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np

DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / ".models" / "e5-small"


class Embedder:
    _instance: "Embedder | None" = None
    _lock = threading.Lock()

    @classmethod
    def get(cls) -> "Embedder":
        with cls._lock:
            if cls._instance is None:
                cls._instance = Embedder()
            return cls._instance

    def __init__(self, model_dir: str | Path | None = None) -> None:
        self.dir = Path(model_dir or os.getenv("EMBEDDING_MODEL_DIR", DEFAULT_MODEL_DIR))
        self.available = False
        self.note = ""
        self._session = None
        self._tokenizer = None
        self._inputs: list[str] = []
        self._cache: dict[str, np.ndarray] = {}
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer

            model_file = self.dir / "model.onnx"
            tokenizer_file = self.dir / "tokenizer.json"
            if not model_file.exists() or not tokenizer_file.exists():
                raise FileNotFoundError(f"no model at {self.dir}")
            self._session = ort.InferenceSession(str(model_file), providers=["CPUExecutionProvider"])
            self._tokenizer = Tokenizer.from_file(str(tokenizer_file))
            self._tokenizer.enable_truncation(max_length=256)
            self._tokenizer.enable_padding()
            self._inputs = [i.name for i in self._session.get_inputs()]
            self.available = True
        except Exception as exc:  # optional channel: never fatal
            self.note = f"embeddings unavailable: {str(exc)[:160]}"

    def encode(self, texts: list[str], *, query: bool = False) -> np.ndarray | None:
        if not self.available or not texts:
            return None
        prefix = "query: " if query else "passage: "
        cached = [self._cache.get(prefix + t) for t in texts]
        if all(v is not None for v in cached):
            return np.vstack(cached)
        encodings = self._tokenizer.encode_batch([prefix + t for t in texts])
        ids = np.array([e.ids for e in encodings], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        feed = {k: v for k, v in feed.items() if k in self._inputs}
        hidden = self._session.run(None, feed)[0]
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-6, None)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        out = pooled / np.clip(norms, 1e-6, None)
        for text, vector in zip(texts, out):
            self._cache[prefix + text] = vector
        return out
