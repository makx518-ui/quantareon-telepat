

import pytest as _pytest


@_pytest.fixture(autouse=True)
def _fresh_owner_key_counters():
    """21.11: wrong-key counters of the owner check live per process - every test starts clean."""
    from telepat.core import avatar_brain
    avatar_brain._wrong.clear()
    yield
    avatar_brain._wrong.clear()


@_pytest.fixture
def as_owner(monkeypatch):
    """The server's inside pages open only for the owner key."""
    from telepat.core import avatar_brain

    async def yes(key, ip):
        return True
    monkeypatch.setattr(avatar_brain, "owner_check", yes)
