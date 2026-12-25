import httpx2 as httpx
import pytest

from relnotes.atlassian import Atlassian
from relnotes.collect import collect
from relnotes.demo import CONFIG, VERSION, FakeSite


@pytest.fixture
def site():
    return FakeSite()


@pytest.fixture
def client(site):
    with Atlassian(CONFIG.site, "a@b.example", "token", httpx.MockTransport(site)) as c:
        yield c


@pytest.fixture
def gather(client):
    def run(**extra):
        return collect(client, project="SHELF", product="Shelfmark", version=VERSION, **extra)

    return run
