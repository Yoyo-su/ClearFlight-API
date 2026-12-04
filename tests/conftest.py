from unittest import mock

import pytest

from app.core.config import settings
from app.services import positions_service

"""
Shared test setup. The suite must never depend on the developer's .env
(SHRIKE S31): a real ADSBLOL_API_KEY there would change provider access,
recorded fixtures and cooldown keys. Every test starts keyless with no
cached providers; tests that need a key patch one in explicitly.
"""


@pytest.fixture(autouse=True)
def no_local_adsblol_key():
    positions_service._providers.clear()
    with mock.patch.object(settings, "ADSBLOL_API_KEY", None):
        yield
    positions_service._providers.clear()
