"""S9 skip reasons (engine and job level) and S10 the task template."""

from helpers import set_flow
from mush.agents import Reply
from mush.flows import engine, prompts, runs, tasktemplate
from mush.flows.engine import Options
from mush.ui import activity
from test_graph_engine import line, runtime, space

DONE = "Goal: x\nDone when: the run ends"


def branching():
    return {'nodes': [{'id': 'start', 'start': True}, {'id': 'choose', 'if': 'group == C'},
                      {'id': 'yes', 'agent': 'reader'}, {'id': 'no', 'agent': 'reader'},
                      {'id': 'tail', 'agent': 'reader'}, {'id': 'end', 'end': True}],
            'edges': [{'from': 'start', 'to': 'choose'}, {'from': 'choose', 'to': 'yes', 'when': 'yes'},
                      {'from': 'choose', 'to': 'no', 'when': 'no'}, {'from': 'yes', 'to': 'tail'},
                      {'from': 'tail', 'to': 'end'}, {'from': 'no', 'to': 'end'}]}


def test_a_dead_path_names_the_if_step_and_its_branch_and_a_later_node_takes_the_reason(tmp_path):
    result = engine.start(runtime(space(tmp_path, branching())), 'plan', DONE, Options())
    assert result.data['status'] == 'done', result.data['reason']
    taken = result.data['nodes']['choose']['result']['branch']
    dead = 'yes' if taken == 'no' else 'no'
    want = {'skipped': True, 'reason': f"the if step 'choose' took '{taken}'"}
    assert result.data['nodes'][dead] == {**result.data['nodes'][dead], 'status': 'skipped', 'result': want}
    if dead == 'yes':
        assert result.data['nodes']['tail']['result'] == want


def test_a_solo_skip_stores_its_reason(tmp_path):
    workspace = space(tmp_path, line({'id': 'crit', 'agent': 'reader', 'solo': 'skip'}))
    result = engine.start(runtime(workspace), 'plan', DONE, Options(council=False))
    assert result.data['status'] == 'done', result.data['reason']
    assert result.data['nodes']['crit']['result'] == {'skipped': True, 'reason': 'solo: the flow runs with one model'}


def test_the_plan_judge_with_nothing_to_judge_stores_its_reason():
    from types import SimpleNamespace
    events = []
    flow = SimpleNamespace(council=True, latest=lambda key: {'replies': [{'text': 'CRITIQUE: AGREE'}]}.get(key),
                           event=lambda label, text: events.append(text))
    assert engine.Flow.plan_judge(flow, '3 judge') == {'skipped': True, 'reason': 'every critic agrees'}
    assert events == ['skipped: every critic agrees']   # the event log keeps its line
    flow.latest = lambda key: None
    assert engine.Flow.plan_judge(flow, '3 judge')['reason'] == 'no critique'


def test_the_skipped_list_of_a_job_report():
    assert prompts.skipped_list("ANSWER: ok\nSkipped: none") == []
    assert prompts.skipped_list("ANSWER: ok\n\n**Skipped:**\n- 2: no git history\n- 4: no test runner\n") == \
        ["2: no git history", "4: no test runner"]
    assert prompts.skipped_list("ANSWER: ok\nSkipped: 3: the diff is empty") == ["3: the diff is empty"]
    assert prompts.skipped_list("ANSWER: ok\nSkipped steps are fine") is None
    assert prompts.skipped_list("ANSWER: ok") is None
    result = prompts.with_skipped({'text': 'A\nSkipped: none',
                                   'replies': [{'agent': 'gpt', 'text': 'B\nSkipped:\n- 1: no log'}]})
    assert result['skipped_steps'] == ['gpt: 1: no log']
    assert 'skipped_steps' not in prompts.with_skipped({'text': 'no list'})


def test_a_step_keeps_the_skipped_list_and_the_first_line_still_parses(tmp_path):
    reply = 'ANSWER: ok\nThe work.\nSkipped:\n- 2: no git history'
    workspace = space(tmp_path, line({'id': 'a', 'agent': 'reader'}))
    call = lambda model, request: Reply(model, reply, '', None, 0, 0, [])
    result = engine.start(runtime(workspace, call), 'plan', DONE, Options(council=False))
    assert result.data['status'] == 'done', result.data['reason']
    out = result.data['nodes']['a']['result']
    assert out['skipped_steps'] == ['2: no git history'] and out['text'].startswith('ANSWER: ok')


def test_the_task_template_parses_free_text_and_the_5_parts():
    assert tasktemplate.parse("fix the login")["Goal"] == "fix the login"
    text = "Fix the login.\nKnown: job 12 fails\n## Done when\npytest tests/test_login.py passes\n**Proof:** the output"
    fields = tasktemplate.parse(text)
    assert fields == {"Goal": "Fix the login.", "Known": "job 12 fails", "Constraints": "",
                      "Done when": "pytest tests/test_login.py passes", "Proof": "the output"}
    assert tasktemplate.parse(tasktemplate.render(fields)) == fields
    assert tasktemplate.no_done_when("fix it") and tasktemplate.no_done_when(tasktemplate.blank())
    assert tasktemplate.no_done_when("## Done when\nNone") and not tasktemplate.no_done_when(DONE)


def test_a_run_task_with_no_done_when_gets_a_warning_and_the_run_goes_on(tmp_path):
    said = []
    workspace = space(tmp_path, line({'id': 'a', 'agent': 'reader'}))
    result = engine.start(runtime(workspace, said=said), 'plan', 'fix it', Options(council=False))
    assert result.data['status'] == 'done'
    assert any(s.startswith('warning: the task has no "Done when"') for s in said)
    said.clear()
    engine.start(runtime(set_flow(workspace, 'plan', line({'id': 'a', 'agent': 'reader'})), said=said), 'plan',
                 DONE, Options(council=False, new=True))
    assert not any('Done when' in s for s in said)


def test_the_chat_brief_asks_for_done_when_and_proof_and_a_brief_with_it_needs_no_warning(tmp_path):
    from mush import memory
    assert "## Done when\n## Proof" in memory.BRIEF_PROMPT
    said = []
    workspace = space(tmp_path, line({'id': 'a', 'agent': 'reader'}))

    def call(model, request):
        if request.prompt.startswith("# Chat brief"):
            return Reply(model, "## Decisions\n- Keep it.\n## Done when\n- the test passes\n## Proof\nNone", "", None, 0, 0, [])
        return Reply(model, "ANSWER: ok", "", None, 0, 0, [])
    run = engine.start(runtime(workspace, call, confirm=lambda q: True, said=said), 'plan', 'fix it',
                       Options(chat="## user\nfix it\n"))
    assert run.data['status'] == 'done', run.data.get('reason')
    assert not any(s.startswith('warning:') for s in said)


def test_the_run_view_gets_skip_reasons_the_skipped_lists_and_the_brief(tmp_path):
    folder = tmp_path / ".mush" / "runs" / "r1"
    folder.mkdir(parents=True)
    runs.Run(folder, {"id": "r1", "flow": "plan", "task": "t", "status": "done", "calls": [], "nodes": {
        "a": {"status": "skipped", "seq": 1, "result": {"skipped": True, "reason": "the if step 'c' took 'no'"}},
        "old": {"status": "skipped", "seq": 2, "result": {}},
        "b": {"status": "done", "seq": 3, "result": {"text": "x", "skipped_steps": ["2: no log"]}}}}).save()
    (folder / "brief.md").write_text("## Done when\n- tests pass\n", encoding="utf-8")
    run = activity.run_steps(tmp_path, "r1")[1]["run"]
    assert run["skips"] == {"a": "the if step 'c' took 'no'", "old": "no reason was recorded (an older run)"}
    assert run["skipped_steps"] == {"b": ["2: no log"]}
    assert run["brief"].startswith("## Done when") and run["brief_approved"] is False
