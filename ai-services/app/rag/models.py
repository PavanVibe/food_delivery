import math

from langchain_core.embeddings import DeterministicFakeEmbedding, Embeddings
from langchain_core.language_models import BaseChatModel

from app.config import Settings


class NormalisedEmbeddings(Embeddings):
    """Unit-length vectors so FAISS L2 distance maps cleanly to cosine similarity."""

    def __init__(self, inner):
        self._inner = inner

    @staticmethod
    def _unit(vector: list[float]) -> list[float]:
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._unit(v) for v in self._inner.embed_documents(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self._unit(self._inner.embed_query(text))


def build_embeddings(settings: Settings) -> Embeddings:
    if settings.embedding_provider == "fake":
        return DeterministicFakeEmbedding(size=384)

    if settings.embedding_provider == "gemini":
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required for the gemini embedding provider")
        import langchain_google_genai

        return NormalisedEmbeddings(
            langchain_google_genai.GoogleGenerativeAIEmbeddings(
                model=settings.embedding_model,
                google_api_key=settings.gemini_api_key,
                output_dimensionality=settings.embedding_dimensions,
            )
        )

    from langchain_huggingface import HuggingFaceEmbeddings

    return HuggingFaceEmbeddings(model_name=settings.embedding_model, encode_kwargs={"normalize_embeddings": True})


def build_llm(settings: Settings) -> BaseChatModel | None:
    if settings.llm_provider == "none" or not settings.gemini_api_key:
        return None

    from langchain_google_genai import ChatGoogleGenerativeAI

    # No retries: on timeout the recommender falls back to retrieval-only ranking
    return ChatGoogleGenerativeAI(
        model=settings.llm_model,
        google_api_key=settings.gemini_api_key,
        thinking_level=settings.llm_thinking_level,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )
