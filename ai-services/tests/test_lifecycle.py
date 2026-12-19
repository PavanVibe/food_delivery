from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.rag.recommender import Recommender
from app.rag.vector_store import MenuIndex
from tests.conftest import FakeMenu, KeywordEmbeddings


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class CountingMenu(FakeMenu):
    def __init__(self, fail_first=0):
        super().__init__()
        self.calls = 0
        self.fail_first = fail_first

    def all_foods(self):
        self.calls += 1
        if self.calls <= self.fail_first:
            raise ConnectionError("database unreachable")
        return super().all_foods()


def make(menu, tmp_path, clock=None):
    index = MenuIndex(KeywordEmbeddings(), str(tmp_path / "index"))
    return Recommender(menu, index, None, k=5, check_seconds=60, clock=clock or Clock())


def test_failed_cold_build_retries_next_request(tmp_path):
    menu = CountingMenu(fail_first=2)
    app = create_app(lambda: make(menu, tmp_path), Settings(_env_file=None))
    with TestClient(app, headers={"X-Internal-Key": "dev-internal-key"}) as client:
        assert client.post("/recommend", json={"query": "spicy chicken"}).status_code == 503
        assert client.post("/recommend", json={"query": "spicy chicken"}).status_code == 200


def test_stale_index_rebuilds_after_interval(tmp_path):
    clock = Clock()
    menu = CountingMenu()
    recommender = make(menu, tmp_path, clock)
    recommender.ensure_fresh()
    del menu.foods[3]

    clock.now += 30
    recommender.ensure_fresh()
    assert recommender.documents == 7

    clock.now += 31
    recommender.ensure_fresh()
    assert recommender.documents == 6


def test_no_db_query_within_interval(tmp_path):
    menu = CountingMenu()
    recommender = make(menu, tmp_path)
    for _ in range(5):
        recommender.recommend("spicy chicken")
    assert menu.calls == 1
