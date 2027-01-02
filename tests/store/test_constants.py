import pytest

from novatag.errors import novatagError
from novatag.store.constants import StoreKind
from novatag.store.constants import StoreRating
from novatag.store.constants import to_item_kind
from novatag.store.constants import to_rating


def test_to_rating():
    assert to_rating("explicit") == StoreRating.EXPLICIT


def test_to_rating_for_invalid_str():
    with pytest.raises(novatagError, match="Unknown rating"):
        to_rating("invalid")


def test_to_item_kind():
    assert to_item_kind("song") == StoreKind.SONG


def test_to_item_kind_for_invalid_str():
    with pytest.raises(novatagError, match="Unknown item kind"):
        to_item_kind("invalid")
