from app.rag.documents import describe, fingerprint, to_document
from tests.conftest import MENU


def test_numeric_attributes_become_searchable_words():
    text = describe(MENU[6])
    assert "high protein" in text.lower()
    assert "Non-vegetarian" in text


def test_light_and_budget_traits():
    assert "light, low calorie" in describe(MENU[3]).lower()
    assert "budget friendly" in describe(MENU[5]).lower()


def test_document_metadata_supports_filtering():
    doc = to_document(MENU[1])
    assert doc.metadata == {"food_id": 2, "price": 289.0, "is_veg": True, "restaurant_id": 1}


def test_fingerprint_changes_when_menu_changes():
    changed = [dict(MENU[0], price=999)] + MENU[1:]
    assert fingerprint(MENU) == fingerprint(list(reversed(MENU)))
    assert fingerprint(MENU) != fingerprint(changed)


def test_fingerprint_changes_with_embedding_id():
    assert fingerprint(MENU, "gemini:gemini-embedding-2") != fingerprint(MENU, "huggingface:all-MiniLM-L6-v2")


def test_index_with_other_embedding_model_is_not_loaded(tmp_path):
    from app.rag.vector_store import MenuIndex
    from tests.conftest import KeywordEmbeddings

    MenuIndex(KeywordEmbeddings(), str(tmp_path), "huggingface:a").build(MENU)
    other = MenuIndex(KeywordEmbeddings(), str(tmp_path), "gemini:b")
    assert other.load(other.fingerprint(MENU)) is False


def test_saved_index_has_no_pickle_and_reloads(tmp_path):
    from app.rag.vector_store import MenuIndex
    from tests.conftest import KeywordEmbeddings

    built = MenuIndex(KeywordEmbeddings(), str(tmp_path), "huggingface:a")
    built.build(MENU)
    assert not list(tmp_path.glob("*.pkl"))

    reloaded = MenuIndex(KeywordEmbeddings(), str(tmp_path), "huggingface:a")
    assert reloaded.load(reloaded.fingerprint(MENU)) is True
    assert reloaded.size == len(MENU)
    assert reloaded.search("spicy chicken", 2).hits[0][0] in {1, 3}
