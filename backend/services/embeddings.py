"""MiniLM sentence embeddings without importing PyTorch or Transformers."""
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Protocol, Sequence

import numpy as np


class SentenceEmbedder(Protocol):
    def encode(self, sentences: str | Sequence[str], *,
               convert_to_tensor: bool = False) -> np.ndarray: ...


class OnnxSentenceEmbedder:
    """Run the quantized MiniLM encoder with bounded token and batch sizes."""

    dimension = 384
    max_tokens = 256  # The original all-MiniLM-L6-v2 sentence-transformer limit.

    def __init__(self, model_dir: Path):
        from backend.core.config import EMBEDDING_MODEL_FILE

        model_path = model_dir / EMBEDDING_MODEL_FILE
        tokenizer_path = model_dir / 'tokenizer.json'
        if not model_path.is_file() or not tokenizer_path.is_file():
            raise RuntimeError(
                'Embedding assets are missing. Run python -m backend.download_models first.'
            )

        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._tokenizer = Tokenizer.from_file(str(tokenizer_path))
        self._tokenizer.enable_truncation(max_length=self.max_tokens)
        self._tokenizer.no_padding()

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # Avoid retaining large temporary buffers after an inference request.
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        options.add_session_config_entry('session.intra_op.allow_spinning', '0')
        self._session = ort.InferenceSession(
            str(model_path), sess_options=options, providers=['CPUExecutionProvider'],
        )
        self._input_names = {item.name for item in self._session.get_inputs()}
        self._output_name = self._session.get_outputs()[0].name
        self._lock = Lock()

    def encode(self, sentences: str | Sequence[str], *,
               convert_to_tensor: bool = False) -> np.ndarray:
        if convert_to_tensor:
            raise ValueError('This embedding runtime returns NumPy arrays only.')
        single = isinstance(sentences, str)
        texts = [sentences] if single else sentences
        vectors = []
        # Process one sentence at a time, even if callers supply a large batch.
        with self._lock:
            for text in texts:
                if not isinstance(text, str):
                    raise TypeError('Embedding input must contain strings.')
                tokens = self._tokenizer.encode(text, add_special_tokens=True)
                candidates = {
                    'input_ids': np.asarray([tokens.ids], dtype=np.int64),
                    'attention_mask': np.asarray([tokens.attention_mask], dtype=np.int64),
                    'token_type_ids': np.asarray([tokens.type_ids], dtype=np.int64),
                }
                inputs = {name: candidates[name] for name in self._input_names}
                hidden = self._session.run([self._output_name], inputs)[0]
                # The ONNX export produces token embeddings. Match the original
                # mean-pooling and L2-normalization sentence-transformer modules.
                mask = candidates['attention_mask'][..., None].astype(np.float32)
                pooled = (hidden * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-9)
                vector = pooled[0].astype(np.float32)
                vector /= max(float(np.linalg.norm(vector)), 1e-12)
                vectors.append(vector)
        if single:
            return vectors[0]
        return np.stack(vectors) if vectors else np.empty((0, self.dimension), dtype=np.float32)


class CachedSentenceEmbedder:
    """Reuse repeated project/JD embeddings within one analysis, never across users."""

    def __init__(self, embedder: SentenceEmbedder, max_entries: int = 64):
        self._embedder = embedder
        self._max_entries = max_entries
        self._cache: OrderedDict[str, np.ndarray] = OrderedDict()

    def encode(self, sentences: str | Sequence[str], *,
               convert_to_tensor: bool = False) -> np.ndarray:
        if convert_to_tensor:
            raise ValueError('This embedding runtime returns NumPy arrays only.')
        if not isinstance(sentences, str):
            vectors = [self.encode(text) for text in sentences]
            return np.stack(vectors) if vectors else np.empty((0, 384), dtype=np.float32)
        if sentences not in self._cache:
            self._cache[sentences] = self._embedder.encode(sentences, convert_to_tensor=False)
            if len(self._cache) > self._max_entries:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(sentences)
        return self._cache[sentences]
