import pytest

from india_stock_card import demo
from india_stock_card.store import Store


@pytest.fixture(scope="session")
def demo_folder(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    demo.write(d)
    return d


@pytest.fixture(scope="session")
def store(demo_folder):
    return Store(demo_folder)
