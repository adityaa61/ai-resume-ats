"""Numerical and privacy checks for the small embedding runtime."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from backend.services.embeddings import CachedSentenceEmbedder, OnnxSentenceEmbedder


class OnnxPoolingTests(unittest.TestCase):
    def make_embedder(self):
        model = OnnxSentenceEmbedder.__new__(OnnxSentenceEmbedder)
        model._lock = Lock()
        model._tokenizer = Mock()
        model._tokenizer.encode.return_value = SimpleNamespace(
            ids=[101, 200, 0], attention_mask=[1, 1, 0], type_ids=[0, 0, 0],
        )
        model._input_names = {'input_ids', 'attention_mask', 'token_type_ids'}
        model._output_name = 'last_hidden_state'
        hidden = np.zeros((1, 3, 384), dtype=np.float32)
        hidden[0, 0, 0] = 1
        hidden[0, 1, 1] = 1
        hidden[0, 2, :] = 999  # Padding must not affect the sentence vector.
        model._session = Mock()
        model._session.run.return_value = [hidden]
        return model

    def test_attention_mask_pooling_matches_normalized_mean(self):
        vector = self.make_embedder().encode('Synthetic text')
        expected = np.zeros(384, dtype=np.float32)
        expected[:2] = 1 / np.sqrt(2)
        np.testing.assert_allclose(vector, expected, atol=1e-6)
        self.assertEqual(vector.dtype, np.float32)

    def test_batch_requests_are_inferred_one_sentence_at_a_time(self):
        model = self.make_embedder()
        vectors = model.encode(['first', 'second', 'third'])
        self.assertEqual(vectors.shape, (3, 384))
        self.assertEqual(model._session.run.call_count, 3)
        for call in model._session.run.call_args_list:
            self.assertEqual(call.args[1]['input_ids'].shape[0], 1)

    def test_empty_batch_has_a_stable_embedding_shape(self):
        self.assertEqual(self.make_embedder().encode([]).shape, (0, 384))

    def test_tensor_requests_and_non_text_input_fail_explicitly(self):
        model = self.make_embedder()
        with self.assertRaises(ValueError):
            model.encode('text', convert_to_tensor=True)
        with self.assertRaises(TypeError):
            model.encode([None])

    def test_missing_assets_do_not_trigger_a_runtime_network_download(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, 'download_models'):
                OnnxSentenceEmbedder(Path(directory))


class RequestCacheTests(unittest.TestCase):
    def make_base(self):
        base = Mock()
        base.encode.side_effect = lambda text, **kwargs: np.ones(384, dtype=np.float32)
        return base

    def test_repeated_project_text_is_encoded_once_per_analysis(self):
        base = self.make_base()
        first_request = CachedSentenceEmbedder(base)
        first_request.encode('Private project text')
        first_request.encode('Private project text')
        self.assertEqual(base.encode.call_count, 1)
        second_request = CachedSentenceEmbedder(base)
        second_request.encode('Private project text')
        self.assertEqual(base.encode.call_count, 2)

    def test_cache_evicts_old_entries_instead_of_growing_without_limit(self):
        base = self.make_base()
        model = CachedSentenceEmbedder(base, max_entries=2)
        for text in ('one', 'two', 'one', 'three', 'two'):
            model.encode(text)
        self.assertEqual(base.encode.call_count, 4)
        self.assertEqual(len(model._cache), 2)


if __name__ == '__main__':
    unittest.main()
