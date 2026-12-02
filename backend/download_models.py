"""Download and verify NLP assets during the Docker build, before serving traffic."""
import spacy
from sentence_transformers import SentenceTransformer

from backend.core.config import SENTENCE_TRANSFORMER_MODEL, SPACY_MODEL_PRIMARY


def main() -> None:
    spacy.load(SPACY_MODEL_PRIMARY)
    embedder = SentenceTransformer(SENTENCE_TRANSFORMER_MODEL, device='cpu')
    embedder.encode(['Model cache verification.'])
    print('NLP models downloaded and verified.')


if __name__ == '__main__':
    main()
