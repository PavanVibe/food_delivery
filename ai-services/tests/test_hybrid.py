import pytest

from app.rag.hybrid import rrf, tokenize
from app.rag.recommender import Recommender
from app.rag.vector_store import MenuIndex
from tests.conftest import MENU, FakeMenu, KeywordEmbeddings, food

ARRABBIATA = food(8, "Penne Arrabbiata", veg=True, spice=2, price=259, description="Tomato chilli pasta")


def ids(result):
    return [f["id"] for f in result["matched_foods"]]


@pytest.fixture
def hybrid(tmp_path):
    def factory(foods=None):
        index = MenuIndex(KeywordEmbeddings(), str(tmp_path / "index"))
        recommender = Recommender(FakeMenu(foods or MENU + [ARRABBIATA]), index, None, k=5)
        recommender.refresh_index()
        return recommender, index

    return factory


def test_tokenize_lowercases_and_strips_punctuation():
    assert tokenize("Chicken-65, SPICY!") == ["chicken", "65", "spicy"]


def test_rrf_fuses_and_normalises():
    fused = rrf([[1, 2, 3], [3, 1]])
    assert [food_id for food_id, _ in fused] == [1, 3, 2]
    assert all(0 < score < 1 for _, score in fused)
    assert rrf([[5], [5]]) == [(5, 1.0)]


def test_keyword_only_dish_is_retrieved(hybrid):
    recommender, _ = hybrid()
    result = recommender.recommend("arrabbiata", limit=3)
    assert ids(result)[0] == 8
    assert result["retrieval"] == "hybrid"


def test_filters_apply_to_bm25_side(hybrid):
    _, index = hybrid()
    result = index.search("chicken", 5, lambda meta: meta["is_veg"])
    assert result.hits
    assert not {food_id for food_id, _ in result.hits} & {1, 3, 7}


def test_embedding_failure_falls_back_to_bm25(hybrid, monkeypatch):
    recommender, _ = hybrid()

    def boom(_text):
        raise RuntimeError("embedding API down")

    monkeypatch.setattr(KeywordEmbeddings, "embed_query", lambda self, text: boom(text))
    result = recommender.recommend("biryani", limit=2)
    assert ids(result)[0] == 3
    assert result["retrieval"] == "bm25-only"


def test_zero_score_bm25_hits_are_ignored(hybrid):
    _, index = hybrid()
    assert index._keyword_ranking("quinoa", 50, None) == []


def test_punctuation_only_query(hybrid):
    recommender, _ = hybrid()
    result = recommender.recommend("!!", limit=2)
    assert result["retrieval"] == "dense-only"


def test_filters_excluding_everything(hybrid):
    recommender, _ = hybrid()
    result = recommender.recommend("spicy", veg_only=True, max_price=50)
    assert result["matched_foods"] == []
    assert "couldn't find" in result["recommendation"]
    assert result["retrieval"] == "hybrid"
