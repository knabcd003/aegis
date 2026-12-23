"""The chat agent with a scripted model: what it may see, what it may do, and what only the owner can start."""
import json

import pytest

from aegis_agents import chat
from aegis_agents.chat import Look, Tools, unsupported_names, unsupported_numbers
from aegis_agents.chat_store import ChatBusy, ChatStore
from aegis_agents.evals.hidden_signal import make_study
from aegis_agents.llm import NoModelAvailable
from aegis_platform import pipelines, run_store
from aegis_platform.pipelines import PipelineStore
from aegis_platform.run_store import RunNotFound
from aegis_platform.study import Study
from tests.unit.agents.test_improver import STOP, Script, add


def look(tool, **args):
    return json.dumps({"look": {"tool": tool, "args": args}})


def say(text):
    return json.dumps({"answer": text})


@pytest.fixture
def space(tmp_path, monkeypatch):
    """A made-up pipeline called "world", and a way to talk to a scripted model about it."""
    root = tmp_path / "space"
    folder = root / "studies" / "world"
    folder.mkdir(parents=True)
    made = make_study(folder)
    path, lib = made.path, made.library
    assert path == folder / "study.json"
    monkeypatch.setattr(run_store, "_library", lambda *a: lib)
    monkeypatch.setattr(pipelines, "_library", lambda *a: lib)
    monkeypatch.setattr(chat, "_library", lambda *a: lib)
    monkeypatch.setattr(chat, "open_study", lambda p: Study(p.study_dir / "study.json", library=lib))

    def talk(*replies, start=lambda work: work()):
        ask = Script(*replies)
        return ChatStore(tmp_path / "chats", PipelineStore([root]), ask=ask, fast=ask, start=start), ask
    return talk, made


def test_answers_come_with_what_was_looked_at(space):
    talk, _ = space
    store, ask = talk(look("pipeline", id="world"), say("No\u202fedge yet."))
    c = store.get(store.send(None, "How is it going?", {"pipeline": "world"}))
    assert [m["role"] for m in c["messages"]] == ["user", "assistant"] and c["doing"] is None
    assert c["messages"][1]["text"] == "No edge yet." and c["messages"][1]["lookups"][0]["tool"] == "pipeline"
    assert "looking at: pipeline world" in ask.sent[0][-1]["content"] and "No attempts yet" in ask.sent[1][-1]["content"]


def test_the_model_can_draft_but_only_the_owner_starts_a_test(space):
    talk, study = space
    store, ask = talk(look("draft_change", pipeline="world", idea="Use the site measurements"), add("site_measurements"), say("Drafted."))
    id_ = store.send(None, "Try the site measurements", {})
    draft = next(m["draft"] for m in store.get(id_)["messages"] if m["role"] == "draft")
    assert draft["state"] == "ready" and draft["needs"] == pytest.approx(0.8) and "Use the site measurements" in ask.sent[1][1]["content"]
    assert study.state()["attempts"] == 0
    store.test(id_, draft["id"])
    draft = next(m["draft"] for m in store.get(id_)["messages"] if m["role"] == "draft")
    assert draft["state"] == "done" and draft["result"]["decision"] == "confirmed" and draft["result"]["run_id"]
    assert study.state()["attempts"] == 1
    with pytest.raises(ChatBusy):
        store.test(id_, draft["id"])
    ask.replies += [look("pipelines"), say("It worked.")]
    store.send(id_, "And?", {})
    assert "Tested: confirmed" in json.dumps(ask.sent[-1])


@pytest.mark.parametrize("tool", ["test", "exam", "_run", "call", "store", "open_study"])
def test_no_tool_tests_or_opens_anything(space, tool):
    talk, study = space
    store, _ = talk(look(tool), *[say("I cannot do that.")] * 3)
    c = store.get(store.send(None, "Run the final test", {}))
    assert c["messages"][1]["lookups"][0]["ok"] is False and study.state()["attempts"] == 0


def test_a_draft_goes_stale_when_the_pipeline_moves_on(space):
    talk, study = space
    store, ask = talk(look("draft_change", pipeline="world", idea="noise"), add("post_counts"), say("ok"), look("draft_change", pipeline="world", idea="signal"), add("site_measurements"), say("ok"))
    first, second = store.send(None, "a", {}), store.send(None, "b", {})
    draft = lambda c: next(m["draft"] for m in store.get(c)["messages"] if m["role"] == "draft")
    store.test(second, draft(second)["id"])
    assert draft(first)["state"] == "outdated"
    with pytest.raises(ChatBusy, match="has changed since"):
        store.test(first, draft(first)["id"])
    assert study.state()["attempts"] == 1


def test_an_idea_the_library_cannot_express_costs_nothing(space):
    talk, study = space
    store, ask = talk(look("draft_change", pipeline="world", idea="Use the weather"), STOP, say("We would need weather data."))
    c = store.get(store.send(None, "Use the weather", {}))
    assert all(m["role"] != "draft" for m in c["messages"]) and "breaking injury news" in ask.sent[-1][-1]["content"]
    assert [e["kind"] for e in study.ledger.entries()] == ["study_opened"]


def test_results_on_held_back_dates_are_hidden(space, monkeypatch):
    talk, study = space
    store, _ = talk(look("draft_change", pipeline="world", idea="signal"), add("site_measurements"), say("ok"))
    id_ = store.send(None, "a", {})
    store.test(id_, next(m["draft"]["id"] for m in store.get(id_)["messages"] if m["role"] == "draft"))
    tools = Tools(store.pipelines, store.ask, print)
    run = store.pipelines.get("world").runs[0].id
    assert tools.call(Look(tool="run", args={"id": run}))["results"]["recommended"] > 0
    assert "won" in tools.call(Look(tool="picks", args={"run": run}))["rows"][0]
    monkeypatch.setattr(Tools, "_held_back", staticmethod(lambda r, p: True))
    hidden = tools.call(Look(tool="run", args={"id": run}))
    assert "hidden" in hidden["results"] and hidden["study_result"] == {}
    assert not {"won", "pnl"} & set(tools.call(Look(tool="picks", args={"run": run}))["rows"][0])


def test_held_back_means_past_the_open_dates(space):
    talk, study = space
    store, _ = talk(look("draft_change", pipeline="world", idea="signal"), add("site_measurements"), say("ok"))
    id_ = store.send(None, "a", {})
    store.test(id_, next(m["draft"]["id"] for m in store.get(id_)["messages"] if m["role"] == "draft"))
    p = store.pipelines.get("world")
    assert not Tools._held_back(p.runs[0], p)
    p.config.open.end = p.config.open.start
    assert Tools._held_back(p.runs[0], p)


def test_mistakes_are_sent_back_and_endless_lookups_end(space):
    talk, _ = space
    store, ask = talk("not json", look("run", id="nope"), look("pipeline", wrong=1), look("pipelines"), say("Sorry."))
    c = store.get(store.send(None, "hi", {}))
    assert c["messages"][1]["text"] == "Sorry." and [x["ok"] for x in c["messages"][1]["lookups"]] == [False, False, True]
    store, _ = talk(*[look("pipelines")] * 20)
    m = store.get(store.send(None, "hi", {}))["messages"][1]
    assert m["failed"] and len(m["lookups"]) == chat.MAX_LOOKUPS


def test_problems_and_restarts_are_shown_in_plain_words(space):
    talk, _ = space
    waiting = []
    store, _ = talk(say("late"), start=waiting.append)
    id_ = store.send(None, "hi", {})
    assert store.get(id_)["doing"] == "Thinking"
    with pytest.raises(ChatBusy):
        store.send(id_, "again", {})
    reopened, _ = talk()
    assert "interrupted" in reopened.get(id_)["messages"][-1]["text"]

    def none_left(messages):
        raise NoModelAvailable("groq: 429 key details")
    store, _ = talk()
    store.ask = none_left
    m = store.get(store.send(None, "hi", {}))["messages"][-1]
    assert m["failed"] and "try again" in m["text"] and "429" not in m["text"]


def test_a_test_cut_off_by_a_restart_takes_its_result_from_the_record(space):
    talk, study = space
    waiting = []
    store, _ = talk(look("draft_change", pipeline="world", idea="signal"), add("site_measurements"), say("ok"))
    id_ = store.send(None, "a", {})
    store._start = waiting.append
    get = lambda s: next(m["draft"] for m in s.get(id_)["messages"] if m["role"] == "draft")
    store.test(id_, get(store)["id"])
    assert get(store)["state"] == "testing"
    reopened, _ = talk()
    assert get(reopened)["result"]["decision"] == "error"


@pytest.mark.parametrize("bad", ["../../etc/passwd", "nope", "0" * 12])
def test_only_saved_conversations_can_be_read(space, bad):
    with pytest.raises(RunNotFound):
        space[0]()[0].get(bad)


def test_an_answer_without_a_lookup_is_sent_back_then_withheld(space):
    talk, _ = space
    store, ask = talk(say("There were no picks on him."), look("pipelines"), say("I could not find him."))
    m = store.get(store.send(None, "How did he do?", {}))["messages"][-1]
    assert m["text"] == "I could not find him." and "looked anything up" in ask.sent[1][-1]["content"]
    store, ask = talk(*[say("There were no picks on him.")] * 3, look("pipelines"), say("Fine."), look("pipelines"), say("Yes."))
    id_ = store.send(None, "How did he do?", {})
    m = store.get(id_)["messages"][-1]
    assert m["failed"] and "no picks on him" not in json.dumps(store.get(id_))
    store.send(id_, "ok", {})
    assert "How did he do" not in json.dumps(ask.sent[-1])  # or it would try to answer that again
    store.send(id_, "sure?", {})
    assert [x["content"][:8] for x in ask.sent[-2][2:4]] == ['{"look":', "Result ("]  # past turns show that answers follow lookups


def test_invented_numbers_are_sent_back_then_flagged(space):
    talk, _ = space
    store, ask = talk(look("pipeline", id="world"), say("It won 57.3% of 412 picks."), say("It won 57.3%."))
    m = store.get(store.send(None, "How did it do?", {}))["messages"][-1]
    assert "57.3, 412" in ask.sent[2][-1]["content"] and m["warning"].endswith("57.3.")


@pytest.mark.parametrize("text, missing", [
    ("Needs 98.8% on attempt 16", []), ("roughly 1,235 rows", []), ("lost 3.4%", []), ("[run](/runs/12ab34cd56ef) and 12ab34cd56ef", []),
    ("on 2026-12-15", []), ("about 41%", ["41"]), ("0.61 chance", ["0.61"]), ("3 steps", []), ("98.9%", ["98.9"])])
def test_numbers_match_through_rounding(text, missing):
    assert unsupported_numbers(text, ['{"need": 0.9875, "attempt": 16, "rows": 1234.6, "roi": -0.0342, "at": "2026-12-15T01:15:00"}']) == missing


def test_made_up_block_names_are_caught():
    seen = ['{"item": "price_follower@1.0.0"}']
    assert unsupported_names("Swap price_follower for probability_weighted_average. See [it](/pipelines/some_pipeline)", seen) == ["probability_weighted_average"]
