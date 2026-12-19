import sys
import types

import pytest

from app.config import Settings
from app.rag import models


class StubGeminiEmbeddings:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def embed_documents(self, texts):
        return [[3.0, 4.0] for _ in texts]

    def embed_query(self, text):
        return [0.0, 2.0]


@pytest.fixture
def stub_gemini(monkeypatch):
    module = types.ModuleType("langchain_google_genai")
    module.GoogleGenerativeAIEmbeddings = StubGeminiEmbeddings
    monkeypatch.setitem(sys.modules, "langchain_google_genai", module)


def test_gemini_provider_builds_normalised_embeddings(stub_gemini):
    settings = Settings(_env_file=None, embedding_provider="gemini", embedding_model="gemini-embedding-2", gemini_api_key="k")
    embeddings = models.build_embeddings(settings)
    assert embeddings.embed_documents(["x"]) == [[0.6, 0.8]]
    assert embeddings.embed_query("x") == [0.0, 1.0]


def test_gemini_provider_requires_key(stub_gemini):
    settings = Settings(_env_file=None, embedding_provider="gemini", gemini_api_key=None)
    with pytest.raises(ValueError):
        models.build_embeddings(settings)


def test_embedding_id_names_provider_and_model():
    settings = Settings(_env_file=None, embedding_provider="gemini", embedding_model="gemini-embedding-2")
    assert settings.embedding_id == "gemini:gemini-embedding-2"
