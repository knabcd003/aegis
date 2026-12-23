"""The dashboard must say how far a pipeline has really got, and never more."""
import json

import pytest

from aegis_platform import run_store
from aegis_platform.pipelines import PipelineStore
from aegis_platform.run_store import RunNotFound
from aegis_platform.study import Study, StudyError
from tests.unit.platform import test_study as world

study = world.study  # the fixture
H = world.H


@pytest.fixture
def space(study, tmp_path, monkeypatch):
    """The practice study, moved to where a workspace keeps its studies."""
    from aegis_platform import pipelines
    monkeypatch.setattr(run_store, "_library", lambda *a: world.LIB)
    monkeypatch.setattr(pipelines, "_library", lambda *a: world.LIB)
    root = tmp_path / "space"
    (root / "studies").mkdir(parents=True)
    folder = root / "studies" / "prices"
    folder.mkdir()
    for f in study.dir.iterdir():
        if f != root:
            f.rename(folder / f.name)
    return root, Study(folder / "study.json", library=world.LIB)


def pipe(root):
    return PipelineStore([root]).get("prices")


def test_status_follows_the_evidence(space):
    root, s = space
    assert pipe(root).status()["state"] == "new"
    s.test(world.system("lucky"), H)
    p = pipe(root)
    assert p.status()["state"] == "searching" and p.progress()["retests"] == 1 and p.progress()["confirmed"] == 0
    good = s.test(world.system("truth"), H)
    assert pipe(root).status()["state"] == "ready"
    s.exam(good["system_id"], world.PASS)
    p = pipe(root)
    assert p.status()["state"] == "proven" and p.progress()["exam"] == "passed"


def test_detail_links_ideas_to_their_runs(space):
    root, s = space
    r = s.test(world.system("truth"), H)
    s.add_lesson(r["system_id"], "The hidden number matters.")
    d = pipe(root).detail()
    a = d["attempts"][0]
    assert a["hypothesis"] == H and a["lessons"] == ["The hidden number matters."] and a["first_test"] > a["pass_mark"]
    assert a["run_id"] == d["run_list"][0]["id"] == d["current"]["run_id"]
    assert json.dumps(d, allow_nan=False)


def test_unlocked_final_test_asks_for_the_owner(space):
    root, _ = space
    assert pipe(root).progress()["exam"] == "locked" and pipe(root).needs_you() == []
    (root / "studies/prices/sealed.bin").unlink()
    assert pipe(root).progress()["exam"] == "unlocked" and "passphrase" in pipe(root).needs_you()[0]


def test_related_systems_join_the_study_and_others_stand_alone(space):
    root, s = space
    (root / "systems").mkdir()
    child = world.system(noise=0.5).model_copy(update={"derived_from": s.state()["baseline"]})
    (root / "systems/child.json").write_text(child.model_dump_json())
    (root / "systems/other_idea.json").write_text(world.system(noise=4.0).model_dump_json())
    found = PipelineStore([root]).pipelines()
    assert set(found) == {"prices", "other_idea"} and child.system_id in found["prices"].systems
    assert found["other_idea"].status()["state"] == "unstudied" and found["other_idea"].detail()["current"]["nodes"]


def test_wording_can_change_but_rules_cannot(space):
    root, s = space
    f = root / "studies/prices/study.json"
    d = json.loads(f.read_text())
    f.write_text(json.dumps({**d, "title": "Better name", "goal": "Say it plainly."}))
    Study(f, library=world.LIB)
    assert pipe(root).summary()["title"] == "Better name"
    f.write_text(json.dumps({**d, "fee_rate": 0.01}))
    with pytest.raises(StudyError, match="fee_rate"):
        Study(f, library=world.LIB)


def test_plain_titles_come_from_the_workspace(space):
    root, _ = space
    (root / "library").mkdir()
    (root / "library/titles.json").write_text('{"guess": "Estimate the chance"}')
    assert {n["name"]: n["title"] for n in pipe(root).detail()["current"]["nodes"]}["g"] == "Estimate the chance"


def test_unknown_pipeline_is_refused(space):
    with pytest.raises(RunNotFound):
        pipe_store = PipelineStore([space[0]])
        pipe_store.get("../../etc")
