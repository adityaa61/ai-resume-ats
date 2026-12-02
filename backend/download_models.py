"""Download and verify NLP assets during the Docker build, before serving traffic."""
from backend.core.config import (
    SENTENCE_TRANSFORMER_MODEL, SPACY_MODEL_PRIMARY, MODEL_CACHE_DIR,
    EMBEDDING_MODEL_FILE, EMBEDDING_MODEL_REVISION,
)


def main() -> None:
    from huggingface_hub import hf_hub_download

    repo_id = SENTENCE_TRANSFORMER_MODEL
    if '/' not in repo_id:
        repo_id = 'sentence-transformers/' + repo_id
    for filename in ('tokenizer.json', EMBEDDING_MODEL_FILE):
        hf_hub_download(
            repo_id=repo_id, filename=filename, revision=EMBEDDING_MODEL_REVISION,
            local_dir=MODEL_CACHE_DIR, token=False,
        )

    import spacy
    from backend.services.embeddings import OnnxSentenceEmbedder

    spacy.load(SPACY_MODEL_PRIMARY, exclude=['lemmatizer'])
    embedder = OnnxSentenceEmbedder(MODEL_CACHE_DIR)
    embedder.encode(['Model cache verification.'])
    print('Small spaCy model and quantized ONNX embeddings downloaded and verified.')


if __name__ == '__main__':
    main()
