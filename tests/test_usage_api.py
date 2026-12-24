"""The Models page API: the windows of each subscription, the ranking per job class with the numbers, and the order the
person sets for this hub or every hub."""

from datetime import datetime, timedelta

from mush import health, records, usage
from mush.tomledit import digest
from mush.ui import usage_api

NOW = datetime(2026, 12, 18, 12, 0)
TOML = ('[models.claude]\ncli = "claude"\nmodel = "claude-opus-5-5"\n\n[models.gpt]\ncli = "codex"\nmodel = "gpt-6.1-sol"\n\n'
        '[models.cursor]\ncli = "cursor"\nmodel = "grok-4.7-high-fast"\n')


def setup(tmp_path):
    path = tmp_path / "mush.toml"
    path.write_text(TOML, encoding="utf-8")
    return path


def test_the_report_has_every_subscription_the_ranking_and_the_rules(tmp_path):
    path = setup(tmp_path)
    usage.record("claude", {"windows": {"7d": {"used": 0.85, "resets": (NOW + timedelta(days=2)).isoformat()}}}, now=NOW)
    health.mark("cursor", "quota", "usage limit reached", now=NOW)
    status, body = usage_api.report(path, now=NOW)
    assert status == 200 and body["reserve"] == 0.2
    subs = {s["key"]: s for s in body["subscriptions"]}
    assert set(subs) == {"claude", "codex", "cursor"}
    assert subs["claude"]["windows"][0]["name"] == "7d" and subs["claude"]["windows"][0]["used"] == 0.85
    assert not subs["codex"]["reported"] and subs["cursor"]["down"]["class"] == "quota"
    write = next(c for c in body["classes"] if c["class"] == "write")
    assert [r["name"] for r in write["rows"]][:2] == ["claude", "gpt"]
    assert write["rows"][0]["blocked"].startswith("claude 7d window at 85% (reserve 20%)") and write["rows"][1]["blocked"] is None


def test_the_order_is_saved_for_this_hub(tmp_path):
    path = setup(tmp_path)
    base = digest(path.read_bytes())
    status, body = usage_api.set_rank(path, {"class": "review", "names": ["cursor", "gpt"], "base": base}, dry=False)
    assert status == 200, body
    assert '[rank]\nreview = ["cursor", "gpt"]' in path.read_text(encoding="utf-8")
    _, report = usage_api.report(path, now=NOW)
    review = next(c for c in report["classes"] if c["class"] == "review")
    assert [r["name"] for r in review["rows"]][:2] == ["cursor", "gpt"] and review["workspace"] == ["cursor", "gpt"]
    status, body = usage_api.set_rank(path, {"class": "review", "names": ["nope"], "base": digest(path.read_bytes())}, dry=False)
    assert status == 422 and "unknown model 'nope'" in body["errors"][0]["message"]
    status, _ = usage_api.set_rank(path, {"class": "review", "names": [], "base": digest(path.read_bytes())}, dry=False)
    assert status == 200 and "[rank]" not in path.read_text(encoding="utf-8")


def test_the_order_for_every_hub_goes_to_the_persons_file(tmp_path):
    path = setup(tmp_path)
    (health.STATE).mkdir(parents=True, exist_ok=True)
    (health.STATE / "models.toml").write_text('[cli]\nclaude = ["x"]\n', encoding="utf-8")
    status, _ = usage_api.set_rank(path, {"class": "light", "names": ["cursor"], "scope": "person",
                                          "base": digest(path.read_bytes())}, dry=False)
    assert status == 200
    text = (health.STATE / "models.toml").read_text(encoding="utf-8")
    assert '[cli]\nclaude = ["x"]' in text and '[rank]\nlight = ["cursor"]' in text
    assert "[rank]" not in path.read_text(encoding="utf-8")


def test_a_better_model_below_is_an_idea_with_its_name(tmp_path, monkeypatch):
    path = setup(tmp_path)
    found = {("review", "codex:gpt-6.1-sol"): records.Stats(calls=20, failed=10), ("review", "claude:claude-opus-5-5"): records.Stats(calls=20)}
    monkeypatch.setattr(records, "collect", lambda *a, **k: found)
    usage_api.set_rank(path, {"class": "review", "names": ["gpt", "claude"], "base": digest(path.read_bytes())}, dry=False)
    _, body = usage_api.report(path, now=NOW)
    [idea] = body["ideas"]
    assert (idea["class"], idea["better"], idea["worse"]) == ("review", "claude", "gpt") and idea["score"] > idea["worse_score"]
    assert body["proposals"][0].startswith("review: claude:claude-opus-5-5 does better than codex:gpt-6.1-sol")
    usage_api.set_rank(path, {"class": "review", "names": ["claude", "gpt"], "base": digest(path.read_bytes())}, dry=False)
    assert usage_api.report(path, now=NOW)[1]["ideas"] == []


def test_a_stale_page_is_refused(tmp_path):
    path = setup(tmp_path)
    import pytest
    from mush.tomledit import WriteConflict
    with pytest.raises(WriteConflict) as raised:   # the server answers 409
        usage_api.set_rank(path, {"class": "review", "names": ["gpt"], "base": "old"}, dry=False)
    assert raised.value.status == 409
