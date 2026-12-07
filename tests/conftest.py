import os
import tempfile

import pytest

from naturans.config import GrowthConfig, Kinetics


def pytest_configure(config):
    # module-scoped fixtures run before function-scoped ones, so the whole session gets its
    # own cache directory first, and each test then gets a fresh one
    os.environ["NATURANS_CACHE_DIR"] = tempfile.mkdtemp(prefix="naturans-test-cache-")


def pytest_addoption(parser):
    parser.addoption(
        "--regenerate-references",
        action="store_true",
        help="rewrite the reference crystals and images in tests/reference",
    )


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path_factory, monkeypatch):
    """Keep every test's cached results out of the user's cache directory."""
    monkeypatch.setenv("NATURANS_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture
def small_config() -> GrowthConfig:
    """A small, fast-growing dendrite that runs in well under a second."""
    return GrowthConfig(
        name="small-dendrite",
        rho=0.64,
        kinetics=Kinetics(beta=1.6, alpha=0.21, theta=0.0205, kappa=0.07, mu=0.015, gamma=0.00005),
        domain_radius=60,
        stop_radius=40,
        max_steps=5000,
    )
