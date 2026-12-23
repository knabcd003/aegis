"""Private work stays out of the public repo."""
import subprocess
from pathlib import Path

import pytest

from aegis_sdk import publish as pub
from aegis_sdk.library import LibraryError
from aegis_sdk.store import DEFAULT_ROOT, build_catalog, load_library

ITEM = (DEFAULT_ROOT / "equal_weight/v1_0_0.py").read_text().replace('trust = "core"', 'trust = "wrapped"')
PUBLIC = ITEM.replace('"equal_weight"', '"my_weights"')
PRIVATE = PUBLIC.replace('visibility="public",', "")


def put(root, text, id_="my_weights", version="1.0.0"):
    p = Path(root) / id_ / f"v{version.replace('.', '_')}.py"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.replace('version = "1.0.0"', f'version = "{version}"'))
    return p


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    return Repo(root)


class Repo:
    def __init__(self, root):
        self.root = root
        self.git("init", "-qb", "main")

    def git(self, *a):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, files, message="change"):
        for name, text in files.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
            self.git("add", "-f", name)
        self.git("commit", "-qm", message)

    def check(self):
        return pub.check_push([f"refs/heads/main {self.git('rev-parse', 'HEAD')} refs/heads/main {'0' * 40}"], "origin", self.root)


def test_items_are_private_unless_they_say_otherwise():
    assert pub.visibility(PRIVATE) == "private" and pub.visibility(PUBLIC) == "public"


def test_every_item_in_this_repo_is_public():
    assert all(c.manifest.visibility == "public" for c in map(load_library([DEFAULT_ROOT]).get, [i["key"] for i in load_library([DEFAULT_ROOT]).catalog()]))


def test_the_public_library_refuses_a_private_item(tmp_path, monkeypatch):
    put(tmp_path, PRIVATE)
    monkeypatch.setattr("aegis_sdk.store.DEFAULT_ROOT", tmp_path.resolve())
    _, reports = build_catalog(tmp_path)
    assert "private_in_public_library" in str(reports["my_weights@1.0.0"]) and not (tmp_path / "catalog.json").exists()


def test_one_version_is_published_and_the_next_stays_private(tmp_path):
    mine, public = tmp_path / "mine", tmp_path / "public"
    public.mkdir()
    put(mine, PUBLIC)
    put(mine, PRIVATE, version="1.1.0")
    pub.publish(mine, "my_weights@1.0.0", public)
    assert [p.name for p in public.glob("*/v*.py")] == ["v1_0_0.py"]
    with pytest.raises(LibraryError, match="is private"):
        pub.publish(mine, "my_weights@1.1.0", public)
    assert len(load_library([public, mine])) == 2  # the identical copy is not a clash


def test_a_published_version_cannot_quietly_change(tmp_path):
    put(tmp_path / "a", PUBLIC)
    put(tmp_path / "b", PUBLIC + "\n# changed\n")
    with pytest.raises(LibraryError, match="bump its version"):
        load_library([tmp_path / "a", tmp_path / "b"])


def test_items_that_read_local_files_cannot_be_published(tmp_path):
    put(tmp_path, PUBLIC + "\nHERE = __file__\n")
    with pytest.raises(LibraryError, match="stored next to it"):
        pub.publish(tmp_path, "my_weights@1.0.0", tmp_path / "public")


def test_clean_work_can_be_pushed(repo):
    repo.commit({"library/my_weights/v1_0_0.py": PUBLIC, "README.md": "hello",
                 "systems/s.json": '{"nodes": {"w": {"item": "my_weights@1.0.0"}}}'})
    assert repo.check() == []


@pytest.mark.parametrize("name, text, why", [
    ("library/my_weights/v1_0_0.py", PRIVATE, "item version is private"),
    ("systems/s.json", '{"nodes": {"w": {"item": "secret_sauce@1.0.0"}}}', "not in the public library"),
    ("studies/x/study.json", "{}", "stays private"),
    ("sub/ledger.jsonl", "{}", "stays private"),
    (".env", "A=1", "stays private"),
    ("a.py", "k = 'gsk_" + "a1" * 15 + "'", "an API key"),
    ("a.py", f"open('{Path.home()}/x')", "home folder"),
], ids=["item", "system", "study", "ledger", "env", "key", "home"])
def test_private_content_stops_a_push(repo, name, text, why):
    repo.commit({name: text})
    assert why in " ".join(repo.check())


def test_env_values_and_private_names_stop_a_push_without_being_printed(repo, tmp_path):
    put(tmp_path / "mine", PRIVATE, "my_weights")
    (repo.root / ".env").write_text("SOME_KEY=correct-horse-battery\n")
    (repo.root / pub.TERMS_FILE).write_text(f"# note\nProject X\nlibrary: {tmp_path / 'mine'}\n")
    repo.commit({"a.md": "correct-horse-battery", "b.md": "see project x", "c.md": "uses my_weights", "d.md": "my_weights_2 is fine"}, "for Project X")
    found = repo.check()
    assert len(found) == 4 and "SOME_KEY" in " ".join(found) and "correct-horse" not in " ".join(found)


def test_something_private_that_was_later_deleted_still_stops_the_push(repo):
    repo.commit({"studies/x.json": "{}"})
    repo.git("rm", "-q", "studies/x.json")
    repo.git("commit", "-qm", "clean up")
    assert "studies/x.json" in " ".join(repo.check())


def test_commits_the_remote_already_has_are_not_checked_again(repo):
    repo.commit({"studies/x.json": "{}"})
    repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
    repo.commit({"README.md": "hello"})
    assert repo.check() == []
