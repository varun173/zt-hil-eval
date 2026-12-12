import pytest

from zthil import data

KEY = b"k" * 32


@pytest.fixture
def state():
    return data.new_state_db(1234)
