"""The feature map (mush/features.py): the writer knows what the app does, and a touched feature is used at the end."""

import pytest

from mush import calibrate, detect, features, tasks
from mush.flows import engine
from mush.flows.engine import Options
from test_flows import Agents, feature_done, gate_on, runtime
from test_free import DONE, free, make
from test_team_build import LGTM

MAP = ('[[feature]]\nid = "word"\nwhat = "The file shows the word."\nfiles = ["feature.txt"]\nhow = "cat feature.txt"\ncheck = "show word"\n\n'
       '[[feature]]\nid = "other"\nwhat = "Another part."\nfiles = ["src/*.py"]\ncheck = "show other"\n')


def test_a_map_is_checked_and_a_change_finds_its_features(tmp_path):
    assert features.load(tmp_path, "app") == []
    features.path(tmp_path, "app").parent.mkdir()
    features.path(tmp_path, "app").write_text(MAP, encoding="utf-8")
    items = features.load(tmp_path, "app")
    assert [f["id"] for f in features.touched(items, ["src/a/b.py", "README.md"])] == ["other"]
    features.path(tmp_path, "app").write_text(MAP.replace('id = "other"', 'id = "word"\nx = 1'), encoding="utf-8")
    with pytest.raises(features.FeatureError, match="unknown key 'x'.*used twice"):
        features.load(tmp_path, "app")


def test_the_writer_gets_the_map_and_a_broken_feature_goes_back(tmp_path):
    space = make(tmp_path)
    repo = next(iter(space.repos()))
    features.path(space.root, repo).parent.mkdir()
    features.path(space.root, repo).write_text(MAP, encoding="utf-8")
    ran = []

    def prove(ws, trail, where, command):
        ran.append((where, command))
        return (1, "no word on the screen") if len(ran) == 1 else (0, "ok")
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    rt = runtime(space, agents, gate=gate_on(feature_done))
    rt.prove = prove
    run = engine.start(rt, "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "word: The file shows the word." in prompts[0] and "other: Another part." in prompts[0]
    assert "no word on the screen" in prompts[1] and ran == [(repo, "show word")] * 2


def test_a_rule_that_becomes_a_check_also_proposes_a_cleanup_task(tmp_path):
    space = make(tmp_path)
    old = detect.Finding("old cases", 'the code still has old cases of "raw SQL": clean them up in a task of its own', "task", "", ["task:T001"], {}, "code")
    called = []
    p, = calibrate.propose(space, [old], called.append)
    assert not called and p.edit == "task Clean up the old cases of: raw SQL"
    made = tasks.get(space, calibrate.apply_edit(space, p)["task"])
    assert made.title == "Clean up the old cases of: raw SQL" and "raw SQL. Not part of it" in made.goal
