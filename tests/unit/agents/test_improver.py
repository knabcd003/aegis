"""The improver with a scripted model: what it may send, what it may do, and what a mistake costs."""
import json

import pytest

from aegis_agents import llm
from aegis_agents.evals.hidden_signal import make_study
from aegis_agents.improver import Edit, Improver, apply_edit
from aegis_platform.graph import GraphError
from aegis_platform.study import StudyError

WHY = "The baseline only repeats the price, so its gain is zero in every bucket."


def add(source, **kw):
    return json.dumps({"action": "propose", "diagnosis": WHY, "hypothesis": f"{source} knows something the price does not.", "edit": {
        "op": "add_node", "node": "adj", "item": "signal_adjuster@1.0.0", "params": {"strength": 0.6},
        "inputs": {"probs": "price.probs", "signal": f"source:{source}@1.0.0.rows"}, "connect": {"picks.probs": "adj.probs"}} | kw})


STOP = json.dumps({"action": "stop", "diagnosis": WHY, "needs": ["breaking injury news with timestamps"]})


class Script:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def __call__(self, messages):
        self.sent.append(messages)
        return self.replies.pop(0), "scripted"


@pytest.fixture
def study(tmp_path):
    return make_study(tmp_path)


def kinds(study):
    return [e["kind"] for e in study.ledger.entries()]


def test_real_signal_is_confirmed_and_the_loop_ends(study):
    r = Improver(study, Script(add("site_measurements"))).run(steps=5)
    assert [x["decision"] for x in r] == ["confirmed"]
    reg = next(e for e in study.ledger.entries() if e["kind"] == "registered")
    assert reg["proposer"] == "improver (scripted)" and any("site_measurements" in x for x in reg["edit"])


def test_noise_is_rejected_then_the_agent_learns_and_can_stop(study):
    ask = Script(add("post_counts"), STOP, STOP)
    r = Improver(study, ask).run(steps=5)
    assert r[0]["decision"] == "rejected" and r[1]["action"] == "stop"
    assert "REJECTED: post_counts knows something" in ask.sent[1][1]["content"]
    assert "breaking injury news" in study.brief()


def test_mistakes_go_back_to_the_model_and_cost_no_attempt(study):
    ask = Script("not json", add("no_such_source"), add("site_measurements", inputs={"probs": "price.probs"}), add("site_measurements"))
    assert Improver(study, ask).step()["decision"] == "confirmed"
    assert study.state()["attempts"] == 1
    assert "no item no_such_source" in ask.sent[2][-1]["content"] and "not connected" in ask.sent[3][-1]["content"]


def test_repeating_a_tested_system_is_refused_for_free(study):
    Improver(study, Script(add("post_counts"))).step()
    ask = Script(add("post_counts"), STOP, STOP)
    assert Improver(study, ask).step()["action"] == "stop"
    assert "already tested: rejected" in ask.sent[1][-1]["content"] and study.state()["attempts"] == 1


def test_gives_up_after_too_many_mistakes(study):
    with pytest.raises(StudyError, match="could not produce a valid edit"):
        Improver(study, Script(*["{}"] * 4)).step()
    assert study.state()["attempts"] == 0


def test_dry_run_leaves_the_study_untouched(study):
    before = kinds(study)
    for replies in ([add("site_measurements")], [STOP, STOP]):
        Improver(study, Script(*replies)).run(steps=3, dry_run=True)
    assert kinds(study) == before


def test_prompt_has_totals_but_no_contract_or_event(study):
    text = json.dumps(Improver(study, Script()).prompt())
    ids = study._outcomes().contract_id
    assert not any(f"{i} " in text or f'"{i}"' in text for i in ids) and "signal_adjuster@1.0.0" in text


def test_edits_touch_one_thing_and_drop_dead_nodes(study):
    base = study.system(study.state()["baseline"])
    g = apply_edit(base, Edit(op="add_node", node="p2", item="price_follower@1.0.0", inputs={"quotes": "quotes.rows"}, connect={"picks.probs": "p2.probs"}))
    assert set(g.nodes) == {"events", "quotes", "p2", "picks"} and set(base.nodes) == {"events", "quotes", "price", "picks"}
    with pytest.raises(GraphError, match="re-feed it"):
        apply_edit(base, Edit(op="remove_node", node="price"))
    with pytest.raises(ValueError, match="exactly one param"):
        Edit(op="set_param", node="price", params={"a": 1, "b": 2})


KEYS = ("GROQ_API_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "NVIDIA_API_KEY", "ANTHROPIC_API_KEY")


class Response:
    headers = {}

    def __init__(self, status_code, content=""):
        self.status_code, self.ok, self.text, self.content = status_code, status_code == 200, "", content

    def json(self):
        return {"choices": [{"message": {"content": self.content}}]}


@pytest.fixture
def posts(monkeypatch):
    """Every request made; the host named in ``up`` answers, others are down."""
    urls, up = [], {}
    for k in KEYS:
        monkeypatch.setenv(k, "x")

    def post(url, **k):
        urls.append(url)
        return next((Response(200, c) for host, c in up.items() if host in url), Response(500))
    monkeypatch.setattr(llm.requests, "post", post)
    return urls, up


def test_real_studies_only_contact_providers_that_do_not_train_on_prompts(posts):
    with pytest.raises(llm.NoModelAvailable):
        llm.ask_private([])
    assert {u.split("/")[2] for u in posts[0]} == {"api.groq.com", "api.cloudflare.com"}


def test_cloudflare_takes_over_when_groq_is_down(posts):
    posts[1]["cloudflare"] = '```json\n{"a": 1}\n```'
    assert llm.ask_private([]) == ('{"a": 1}', "cloudflare/@cf/openai/gpt-oss-120b")


def test_a_provider_without_a_key_is_skipped(posts, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID")
    with pytest.raises(llm.NoModelAvailable, match="CLOUDFLARE_ACCOUNT_ID not set"):
        llm.ask_private([])
    assert not any("cloudflare" in u for u in posts[0])


@pytest.mark.parametrize("model", llm.PRACTICE_ONLY, ids=lambda m: m.id)
def test_practice_only_models_are_refused_for_real_studies(study, posts, model):
    with pytest.raises(StudyError, match="only be used on practice"):
        Improver(study, llm.ask_with(model.name))
    assert Improver(study, llm.ask_with(model.name), practice=True) and not posts[0]


def test_prompt_points_to_unused_sources(study):
    text = Improver(study, Script()).prompt()[1]["content"]
    part = text.split("# Sources the baseline does not use")[1].split("# Library")[0]
    assert "site_measurements@1.0.0" in part and "post_counts@1.0.0" in part and "exchange_quotes" not in part


def test_a_new_source_can_be_named_without_the_prefix(study):
    r = Improver(study, Script(add("x", inputs={"probs": "price.probs", "signal": "site_measurements.rows"}))).step()
    assert r["decision"] == "confirmed"


def test_a_failed_design_cannot_be_retuned_forever(study):
    tries = [add("post_counts", node=f"n{i}", connect={"picks.probs": f"n{i}.probs"}, params={"strength": s}) for i, s in enumerate((.5, 1.0, .1))]
    ask = Script(*tries, STOP, STOP)
    r = Improver(study, ask).run(steps=5)
    assert [x.get("decision") for x in r] == ["rejected", "rejected", None] and study.state()["attempts"] == 2
    assert "already failed 2 times" in ask.sent[3][-1]["content"]


def test_stopping_with_untried_data_is_questioned_once(study):
    ask = Script(STOP, add("site_measurements"))
    assert Improver(study, ask).step()["decision"] == "confirmed"
    assert "site_measurements@1.0.0" in ask.sent[1][-1]["content"] and "never been tried" in ask.sent[1][-1]["content"]
