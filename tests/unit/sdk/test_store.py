"""Libraries load by path, and only Aegis's own items count as core."""
import sys

import pytest

from aegis_sdk.library import LibraryError
from aegis_sdk.store import DEFAULT_ROOT, load_library


def test_another_library_folder_first_on_the_path_does_not_matter(tmp_path, monkeypatch):
    (tmp_path / "library").mkdir()
    (tmp_path / "library/__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "library", raising=False)
    assert load_library([DEFAULT_ROOT]).get("equal_weight@1.0.0")


def test_a_copy_outside_aegis_cannot_claim_core_trust(tmp_path):
    item = tmp_path / "library/equal_weight/v1_0_0.py"
    item.parent.mkdir(parents=True)
    item.write_text((DEFAULT_ROOT / "equal_weight/v1_0_0.py").read_text())
    with pytest.raises(LibraryError, match="core_outside_repo"):
        load_library([tmp_path / "library"])
