"""Trello cards that follow the work (mush/cards.py): the plan decides from facts, only forward, and each move once."""

from datetime import datetime

from mush import cards
from mush.apps.trello import Board
from mush.cards import Job, Pr

NOW = datetime(2026, 12, 23, 12)
LISTS = {"todo": "To Do", "doing": "In progress", "review": "In review", "done": "Done", "blocked": "Blocked"}


def pr(n, state="open", title="x", body="", author="ann", branch=""):
    return Pr(f"ai#{n}", f"https://github.com/o/ai/pull/{n}", title, state, body, author, branch, "2026-12-22T00:00:00Z")


def card(short, where, *prs, name="work", label="AI", items=(), members=("BO",)):
    return {"id": short * 3, "shortLink": short, "name": name, "idList": where, "idMembers": list(members), "labels": [{"name": label}], "closed": False, "start": None,
            "attachments": [{"url": p.url} for p in prs], "checklists": [{"id": "k", "checkItems": [{"id": f"i{n}", "name": t, "state": "incomplete"} for n, t in enumerate(items)]}] if items else []}


def plan(cards_, prs=(), work=(), applied=(), ignored=()):
    board = Board("b", "b", "u", LISTS, {}, {}, {c["shortLink"]: c for c in cards_})
    changes, asks = cards.plan(board, list(prs), list(work), "ME", "ann", {"labels": ["AI"]}, set(applied), set(ignored), NOW)
    return {c.card: c.text for c in changes}, [(a.kind, a.ref or a.card, a.card) for a in asks], changes


def test_a_card_follows_its_pull_requests_and_never_goes_back():
    one, two = pr(1, "merged"), pr(2)
    found, asks, _ = plan([card("aaaaaaaa", "review", one), card("bbbbbbbb", "doing", one, two), card("cccccccc", "done", two), card("dddddddd", "blocked", two)], [one, two])
    assert found == {"aaaaaaaa": "In review -> Done", "bbbbbbbb": "In progress -> In review"} and asks == []


def test_a_card_of_another_team_is_left_alone():
    assert plan([card("aaaaaaaa", "doing", pr(1), label="FE")], [pr(1, author="bob")])[0] == {}


def test_a_move_that_a_person_took_back_is_not_done_again():
    changes = plan([card("aaaaaaaa", "doing", pr(1))], [pr(1)])[2]
    assert plan([card("aaaaaaaa", "doing", pr(1))], [pr(1)], applied=[changes[0].key])[0] == {}


def test_a_link_in_the_text_of_a_pr_or_a_similar_title_is_only_a_question():
    p = pr(27, "merged", "FLAR: settings of a project, on demand", "after https://trello.com/c/bbbbbbbb")
    found, asks, _ = plan([card("aaaaaaaa", "doing", name="FLAR: settings of a project"), card("bbbbbbbb", "todo", name="Merge to develop")], [p])
    assert found == {} and asks == [("create", "ai#27", "aaaaaaaa")]


def test_open_checklist_items_stop_the_move_to_done():
    found, asks, _ = plan([card("aaaaaaaa", "review", pr(1), items=["write the docs"])], [pr(1, "merged")])
    assert found == {} and asks == [("done", "aaaaaaaa", "aaaaaaaa")]


def test_a_finished_child_is_ticked_and_the_parent_is_a_question():
    parent = card("pppppppp", "blocked", name="【親】part", items=["https://trello.com/c/aaaaaaaa"])
    found, asks, _ = plan([parent, card("aaaaaaaa", "review", pr(1))], [pr(1, "merged")])
    assert found == {"aaaaaaaa": "In review -> Done", "pppppppp": 'tick "work"'} and asks == [("parent", "pppppppp", "pppppppp")]


def test_started_work_moves_its_card_and_work_without_a_card_is_a_question():
    job = lambda i, cards_=(), name="work": Job(i, name, list(cards_), [], {"trail-" + i}, True, True, "2026-12-22")  # noqa: E731
    found, asks, changes = plan([card("aaaaaaaa", "todo", members=())], [pr(3, branch="trail-T3")], [job("T1", ["aaaaaaaa"]), job("T2"), job("T3"), job("T4", name="Fix the comments on PR #30")])
    assert found == {"aaaaaaaa": "To Do -> In progress"} and ("POST", "cards/" + "aaaaaaaa" * 3 + "/idMembers", {"value": "ME"}) in changes[0].calls
    assert asks == [("create", "ai#3", ""), ("create", "T2", "")]


def test_the_person_joins_a_card_of_their_own_pr_only_when_nobody_is_on_it():
    found, _, changes = plan([card("aaaaaaaa", "done", pr(1), members=()), card("bbbbbbbb", "done", pr(1)), card("cccccccc", "done", pr(2), members=())], [pr(1, "merged"), pr(2, "merged", author="bob")])
    assert found == {"aaaaaaaa": "add you as member"} and changes[0].calls == [("POST", "cards/" + "aaaaaaaa" * 3 + "/idMembers", {"value": "ME"})]
