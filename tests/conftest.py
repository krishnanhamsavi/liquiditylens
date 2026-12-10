import pytest

from liquiditylens.ledger import generate


@pytest.fixture(scope="session")
def ledger():
    """The SYNTHETIC ledger, generated in memory (about 3 seconds) so tests never depend on files."""
    return generate()
