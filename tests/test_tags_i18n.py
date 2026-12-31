"""Unit tests for TagStore and Bangla/English i18n helper."""
import os
import tempfile

from nfile.i18n import set_language, tr
from nfile.tags import TagStore


def test_i18n_en_and_bn():
    set_language("en")
    assert tr("Favorites") == "Favorites"
    assert tr("Trash") == "Trash"
    set_language("bn")
    assert tr("Favorites") == "প্রিয়"
    assert tr("Trash") == "ট্র্যাশ"
    assert tr("Unknown String") == "Unknown String"
    set_language("en")


def test_tag_store_persistence():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "tags.json")
        store = TagStore(path=path)
        store.set("file:///tmp/a.txt", "red")
        store.set("file:///tmp/b.txt", "blue")
        assert store.get("file:///tmp/a.txt") == "red"
        assert store.uris_for("blue") == ["file:///tmp/b.txt"]

        store2 = TagStore(path=path)
        assert store2.get("file:///tmp/a.txt") == "red"
        assert [k for k, _, _ in store2.active_colors()] == ["red", "blue"]

        store2.set("file:///tmp/a.txt", None)
        assert store2.get("file:///tmp/a.txt") is None
