"""Mock: mush in the terminal. Sample data only: it reads no workspace, starts no run and writes no file.

    python plans/mocks/terminal.py                      open it (q quits)
    python plans/mocks/terminal.py --print              print every screen once
    python plans/mocks/terminal.py --print run --width 80 --height 24
"""
import argparse
import os
import re
import shutil
import sys
import textwrap
import time
import unicodedata

# ---------------------------------------------------------------- sample data

FLOWS = {"plan": ["draft", "critique", "judge", "approve"], "build": ["draft", "approve", "goals", "write", "review", "end"],
         "fix": ["diagnose", "test-first", "write", "review", "end"], "do": ["work", "gate", "review", "end"]}


def step(name, state="todo", who="", secs=0, note="", out=""):
    return {"name": name, "state": state, "who": who, "secs": secs, "note": note, "out": textwrap.dedent(out).strip().splitlines()}


def run(id, flow, task, state, at, tokens, steps, ask="", trail="", name=""):
    return {"id": id, "flow": flow, "task": task, "state": state, "at": at, "tokens": tokens, "steps": steps, "ask": ask,
            "trail": trail, "name": name}


RUNS = {r["id"]: r for r in [
    run("1229-0912-plan", "plan", "T042", "done", "09:12", 81, [
        step("draft", "done", "claude opus", 101, "", "Plan with 4 steps. It reuses `cart/totals.py:88` for the sum."),
        step("critique", "done", "codex, claude", 144, "2 agents", "codex: step 3 forgets a coupon that ends during checkout.\nclaude: no finding."),
        step("judge", "done", "codex", 48, "1 kept", "Kept: check the end date again when the order is placed."),
        step("approve", "done", "you", 0, "yes", "You said yes at 09:21.")]),
    run("1229-0930-build", "build", "T042", "waiting", "09:30", 64, [
        step("draft", "done", "claude opus", 96, "", "Build plan from the approved plan (4 steps, 6 files)."),
        step("approve", "waiting", "you", 0, "needs you", """
            1. Add the table `coupon` and its migration (shop-api).
            2. Check a code in `POST /cart/coupon`: exists, not ended, not used.
            3. Check the end date again when the order is placed.
            4. Show the discount line in the cart (shop-web).

            Done when
            - A code that ended gives the error `coupon_ended`.
            - The total never goes below 0.

            Risk: C (money). Two reviewers will check it."""),
        step("goals"), step("write"), step("review"), step("end")],
        ask="Approve the build plan", trail="coupon-codes"),
    run("1229-1004-fix", "fix", "T045", "running", "10:04", 212, [
        step("diagnose", "done", "codex", 188, "", "Root cause: `jobs/mail.py:41` retries after a timeout, but the mail was already sent."),
        step("test-first", "done", "claude opus", 75, "1 test fails", "tests/test_mail.py::test_timeout_sends_once FAILED, as expected"),
        step("write", "running", "claude opus", 137, "try 2 of 2", """
            read   jobs/mail.py
            edit   jobs/mail.py  +9 -3
            run    pytest tests/test_mail.py
                   11 passed, 1 failed
            say    The key must be saved before the send, not after it.
            edit   jobs/mail.py  +4 -2
            run    pytest tests/test_mail.py
                   12 passed
            run    mush check shop-api"""),
        step("review"), step("end")], trail="mail-twice"),
    run("1229-1015-review", "review", "T046", "running", "10:15", 58, [
        step("review", "running", "codex, claude", 64, "2 agents", "codex   reads the diff (14 files)\nclaude  reads shop-web/src/cart/Totals.tsx"),
        step("judge"), step("end")], name="Review of shop-web#212"),
    run("1228-1640-do", "do", "T041", "blocked", "Mon 16:40", 390, [
        step("work", "done", "claude opus", 1260, "", "Moved 31 call sites to the new client. 2 are left in `legacy/`."),
        step("gate", "done", "code", 92, "passed", "ruff ok, mypy ok, pytest 418 passed"),
        step("review", "blocked", "codex", 210, "1 finding left", """
            Round 3 of 3. One finding is still open.

            F2 [BREAK] shop-api/legacy/export.py:57
            The old client retried on 503. The new one does not, so the
            nightly export stops at the first 503.
            Fix: pass `retry=RETRY_503`."""),
        step("end")], ask="Accept with F2 open", trail="http-client"),
    run("1228-1102-build", "build", "T040", "done", "Mon 11:02", 344, [
        step("draft", "done", "codex", 88), step("approve", "done", "you", 0, "yes"), step("goals", "done", "claude opus", 120, "3 goals"),
        step("write", "done", "claude opus", 640, "gate passed"), step("review", "done", "codex", 205, "LGTM, round 2"), step("end", "done", "code", 2)],
        trail="search-filters"),
    run("1227-1510-fix", "fix", "T039", "failed", "Sun 15:10", 97, [
        step("diagnose", "done", "codex", 240), step("test-first", "failed", "claude opus", 300, "no failing test", "The bug did not appear in 5 tries. The test passes on the old code."),
        step("write"), step("review"), step("end")], trail="slow-login"),
    run("1229-0800-slack-inbox", "slack-inbox", "", "done", "08:00", 22, [
        step("read", "done", "code", 6, "4 channels"), step("summarize", "done", "claude haiku", 31, "5 topics"), step("end", "done", "code", 1)]),
]}

TASKS = {t["id"]: t for t in [dict(zip(("id", "title", "group", "why", "area", "due", "from", "summary", "runs", "debts", "pr"), row)) for row in [
    ("T042", "Coupon codes at checkout", "open", "1 run needs you: waiting.", "checkout", "Fri Jan 2", "Trello card 318",
     "A customer types a code in the cart. The discount shows before the payment.", ["1229-0912-plan", "1229-0930-build"], [], ""),
    ("T041", "Move to the new HTTP client", "open", "1 run needs you: blocked.", "platform", "", "you", "", ["1228-1640-do"],
     ["T041-D1  Two old call sites in legacy/ (fix when: export is rewritten)"], ""),
    ("T045", "The order mail is sent twice", "open", "A run works on it now.", "orders", "today", "Slack #shop-bugs", "", ["1229-1004-fix"], [], ""),
    ("T046", "Review shop-web#212", "open", "A run works on it now.", "checkout", "", "GitHub", "", ["1229-1015-review"], [], "shop-web#212"),
    ("T047", "Show stock on the product page", "open", "No run started yet.", "catalog", "Tue Jan 6", "Trello card 322", "", [], [], ""),
    ("T040", "Search filters stay after a reload", "review", "All its runs are done. Close it if the work is finished, or put it on hold.", "catalog", "", "you",
     "The filters are in the URL now.", ["1228-1102-build"], [], ""),
    ("T039", "Slow login on the first try", "review", "Its newest run is failed, and no run works on it. Continue it or close the task.", "accounts", "", "Slack #shop-bugs",
     "", ["1227-1510-fix"], [], ""),
    ("T036", "Invoices as PDF", "hold", "On hold since 2026-12-22: the new logo from design.", "orders", "", "Notion", "", [], [], ""),
    ("T038", "Faster image upload", "closed", "This task is closed.", "catalog", "", "you", "Images are resized in the browser before the upload.", [], [], "shop-web#209"),
]]}

INBOX = {i["id"]: i for i in [dict(zip(("id", "app", "who", "title", "at", "todo", "parts"), row)) for row in [
    ("s1", "Slack", "me", "Mails arrive twice again", "09:41", "Tell support when the fix is live.", ["3 customers wrote today.", "Support asks for a date.", "Task T045 works on this."]),
    ("t1", "Trello", "me", "Card 318: new deadline", "09:05", "Check if Friday is possible for T042.", ["Due date moved from Jan 6 to Jan 2.", "Reason: the New Year sale."]),
    ("n1", "Notion", "team", "Meeting: checkout plan for January", "Mon", "", ["Coupons come first, gift cards after that.", "Guest checkout moves to February."]),
    ("s2", "Slack", "other", "New staging address", "Mon", "", ["Staging has a new address from Jan 5."]),
]]}

FACTS = {f["id"]: f for f in [dict(zip(("id", "kind", "title", "text", "source", "links"), row)) for row in [
    ("k1", "ask", "Coupons: one per order, or more?", "The meeting of Dec 28 says one coupon per order. The rule of Nov 3 allows two.\nWhich one is right?",
     "Notion: checkout plan for January", ["rule: Two coupons per order", "task: T042"]),
    ("k2", "decision", "The server computes every total", "The browser shows totals but never computes them.", "T031, 2026-11-20", ["file: shop-api/cart/totals.py", "task: T042", "rule: Money is an integer"]),
    ("k3", "rule", "Money is an integer", "Amounts are in the smallest unit of the currency. Never use a float.", "memory/rules/money.md", ["decision: The server computes every total"]),
    ("k4", "lesson", "Save the key before the send", "A retry after a timeout sends again when the key is saved after the send.", "T045, today", ["file: shop-api/jobs/mail.py", "task: T045"]),
]]}

WEEK = [("Today", "T045 due: The order mail is sent twice"), ("Wed 31", "Release 2.8, 14:00"), ("Fri 2", "T042 due: Coupon codes at checkout"), ("Tue 6", "T047 due: Show stock")]
USAGE = [("claude", 62, "5 h", "resets 13:00"), ("claude", 38, "7 d", "resets Fri"), ("codex", 91, "5 h", "resets 11:20")]



def field(label, value, kind, toml, help, options=()):
    """kind: bool, pick (one of `options`), text, number, key (a secret: only "set" or "not set" is ever shown)."""
    return {"label": label, "value": value, "saved": value, "kind": kind, "toml": toml, "help": help, "options": options}


MODELS = ("auto", "claude", "gpt", "luna")
SETTINGS = {
    "models": ("Models", [
        field("Default", "auto", "pick", "defaults.model", "The model of every agent that names no model. With `auto`, mush picks one for each job.", MODELS),
        field("Plan", "gpt", "pick", "agents.draft.model", "Writes the build plan.", MODELS),
        field("Write", "winner", "pick", "agents.writer.model", "Writes the code. With `winner`, the model with the winning proposal writes.", ("winner", *MODELS)),
        field("Judge", "luna", "pick", "agents.judge.model", "Checks each finding and picks between proposals.", MODELS),
        field("claude: model", "claude-opus-5-5", "text", "models.claude.model", "The model name that the claude CLI gets."),
        field("claude: effort", "high", "pick", "models.claude.effort", "More effort is slower and uses more of the subscription.", ("low", "medium", "high", "max")),
        field("gpt: model", "gpt-6.1-sol", "text", "models.gpt.model", "The model name that the codex CLI gets.")]),
    "flows": ("Flows and hooks", [
        field("build: council", True, "bool", "flows.build.council", "Several agents propose, and a judge picks."),
        field("fix: council", False, "bool", "flows.fix.council", "Several agents propose, and a judge picks."),
        field("review: language", "English", "pick", "flows.review.comments", "The language of the drafted review comments.", ("English", "Japanese")),
        field("PR: extra checks", "ask", "pick", "flows.pr.extra_checks", "Run extra checks before a pull request opens.", ("ask", "always", "never")),
        field("PR: rounds", "3", "number", "flows.pr.max_rounds", "How many times the checks may fix and look again."),
        field("Hook: format", True, "bool", "hooks.format", "Runs `ruff format .` after each step that changes code.")]),
    "gate": ("Repos and gate", [
        field("Environment", "docker", "pick", "gate.env", "Where the checks run.", ("none", "mise", "pixi", "nix", "docker")),
        field("Checks", "ruff check ., pytest -q", "text", "gate.check", "The commands that must all pass, with a comma between them."),
        field("Time limit", "1200", "number", "gate.timeout", "Seconds for each check."),
        field("shop-api: protect", ".env, migrations/", "text", "repos.shop-api.protect", "Paths that a writer may not change.")]),
    "sources": ("Sources and keys", [
        field("Slack channels", "shop-bugs, shop-dev", "text", "sources.slack.channels", "The channels that the inbox reads."),
        field("Trello labels", "shop", "text", "sources.trello.labels", "The inbox reads cards with one of these labels, and your own cards."),
        field("Slack key", "set", "key", "SLACK_KEY", "Kept in the password store of this computer, never in mush.toml."),
        field("Trello key", "set", "key", "TRELLO_KEY", "Kept in the password store of this computer, never in mush.toml."),
        field("Notion key", "not set", "key", "NOTION_KEY", "Kept in the password store of this computer, never in mush.toml.")]),
    "style": ("Style and skills", [
        field("To agents", "plain", "text", "style.to_agents", "How agents write to other agents: plain, none, a path or an https address."),
        field("To you", "~/.agents/style.md", "text", "style.to_user", "How agents write to you: plain, none, a path or an https address."),
        field("Skills", "lean-code, test", "text", "skills.use", "The skills that the agents of this workspace may use.")]),
    "tasks": ("Tasks and knowledge", [
        field("Share tasks", False, "bool", "tasks.share", "On: the tasks are committed with the repo. Off: they stay on this computer."),
        field("Summaries", True, "bool", "tasks.summaries", "A model writes what was done when a task closes."),
        field("Update knowledge", "auto", "pick", "memory.update", "auto: clear facts are saved without a question.", ("auto", "ask", "off")),
        field("Lessons kept", "40", "number", "napkin.max_lines", "The lessons that were seen least drop out first.")]),
}

# ---------------------------------------------------------------- drawing

CODES = {"dim": "2", "bold": "1", "red": "31", "green": "32", "yellow": "33", "cyan": "36", "head": "1;36", "sel": "7"}
MARK = {"done": ("✓", "green"), "running": ("●", "cyan"), "waiting": ("?", "yellow"), "blocked": ("!", "yellow"), "failed": ("✗", "red"), "stopped": ("■", "red"), "todo": ("·", "dim")}
WORD = {"waiting": "needs you", "blocked": "needs you", "running": "working", "todo": ""}
ANSI = re.compile(r"(\x1b\[[0-9;]*m)")
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def c(style, text):
    return f"\x1b[{CODES[style]}m{text}\x1b[0m"


def plain(text):
    return ANSI.sub("", text)


def cell(ch):
    return 0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def width(text):
    return sum(map(cell, plain(text)))


def fit(text, w):
    """Exactly `w` columns: cut with an ellipsis or filled with spaces. Colors do not count; wide characters count 2."""
    if width(text) <= w:
        return text + " " * (w - width(text))
    out, used = [], 0
    for part in ANSI.split(text):
        if ANSI.fullmatch(part):
            out.append(part)
            continue
        for ch in part:
            if used + cell(ch) > w - 1:
                return "".join(out) + "…\x1b[0m" + " " * (w - 1 - used)
            out.append(ch)
            used += cell(ch)
    return "".join(out)


def sides(left, right, w):
    return fit(left, max(0, w - width(right) - 1)) + " " + right if right else fit(left, w)


def wrap(text, w, indent=""):
    return [indent + line for part in text.splitlines() for line in (textwrap.wrap(part, max(10, w - len(indent))) or [""])]


def clock(secs):
    return "" if not secs else f"{secs}s" if secs < 60 else f"{secs // 60}m {secs % 60:02d}s"


# ---------------------------------------------------------------- the app

PAGES = [("home", "Home"), ("tasks", "Tasks"), ("runs", "Runs"), ("inbox", "Inbox"), ("know", "Knowledge"), ("settings", "Settings")]
FILTERS = ["all", "needs you", "working", "review", "on hold", "closed"]
HELP = """
MOVE
  1-6, tab      change the page
  up, down      select            (also k, j)
  enter, right  open              (also l)
  esc, left     back              (also h)
  pgup, pgdn    scroll the text at the right

ON A TASK OR A RUN
  y / n         answer what waits for you
  s             start a run: plan, build, fix or do
  c             continue the chat of the agent in this terminal
  p             put on hold, or take it off hold
  x             close, or open again
  o             open this item in the browser (graph, timeline, flows)

IN SETTINGS
  enter         change the setting
  w / u         write the changes to mush.toml, or undo them
  e             open mush.toml in your editor

EVERYWHERE
  a             add a task
  /             search tasks
  f             next filter (Tasks)
  :             any mush command, for example `:check` or `:show T042`
  q             quit; runs keep working
"""


class App:
    def __init__(self):
        self.page, self.view = "home", []          # view: what is open on the page: ("task", id), ("run", id)
        self.sel, self.keys = {}, {}               # per pane: the selected key, and the keys it shows
        self.filter, self.search, self.scroll = "all", "", 0
        self.prompt, self.typed = None, ""         # (label, letters or None for free text, what to do with the answer)
        self.say, self.help, self.done = "", False, False
        self.begun = time.time()

    # -- facts about the sample data

    def tick(self):
        return int(time.time() - self.begun)

    def asks(self, task_id):
        return next((RUNS[r] for r in TASKS[task_id]["runs"] if RUNS[r]["ask"]), None) if TASKS[task_id]["group"] == "open" else None

    def works(self, task_id):
        return any(RUNS[r]["state"] == "running" for r in TASKS[task_id]["runs"])

    def kind(self, t):
        return "needs you" if self.asks(t["id"]) else "working" if self.works(t["id"]) else {"hold": "on hold"}.get(t["group"], t["group"])

    def mark(self, state):
        sign, color = MARK[state]
        return c(color, SPIN[int(time.time() * 5) % len(SPIN)] if state == "running" and self.begun else sign)

    def secs(self, s):
        return s["secs"] + (self.tick() if s["state"] == "running" else 0)

    # -- rows of each pane: (text, key or None)

    def home(self, w):
        rows = [(c("head", "NEEDS YOU"), None)]
        waiting = [t for t in TASKS.values() if self.asks(t["id"])]
        rows += [(sides(f"{c('yellow', '?')} {t['id']}  {t['title']}", c("yellow", self.asks(t["id"])["ask"]), w), ("task", t["id"])) for t in waiting]
        rows += [(sides(f"{c('yellow', '?')} Fact  {f['title']}", c("yellow", "Decide"), w), ("know", f["id"])) for f in FACTS.values() if f["kind"] == "ask"]
        if len(rows) == 1:
            rows.append((c("dim", "  Nothing waits for you."), None))
        rows += [("", None), (c("head", "WORKING NOW"), None)]
        for r in RUNS.values():
            if r["state"] == "running":
                s = next(s for s in r["steps"] if s["state"] == "running")
                name = TASKS[r["task"]]["title"] if r["task"] else r["flow"]
                rows.append((sides(f"{self.mark('running')} {r['task']}  {name}", c("dim", f"{r['flow']} > {s['name']}  {clock(self.secs(s))}"), w), ("run", r["id"])))
        rows += [("", None), (c("head", "FOR REVIEW"), None)]
        rows += [(f"{c('green', '✓')} {t['id']}  {t['title']}", ("task", t["id"])) for t in TASKS.values() if t["group"] == "review"]
        rows += [("", None), (c("head", "INBOX FOR YOU"), None)]
        rows += [(sides(f"  {i['title']}", c("dim", f"{i['app']} {i['at']}"), w), ("inbox", i["id"])) for i in INBOX.values() if i["who"] == "me"]
        return rows

    def beside_home(self, w):
        out = [c("head", "THIS WEEK")] + [f"{c('bold', fit(day, 7))} {text}" for day, text in WEEK] + ["", c("head", "SUBSCRIPTIONS")]
        for name, used, window, reset in USAGE:
            bar = "█" * round(used / 10) + "░" * (10 - round(used / 10))
            out.append(f"{fit(name, 7)} {window}  {c('red' if used > 85 else 'green', bar)} {used:>3}%  {c('dim', reset)}")
        return out

    def tasks(self, w):
        rows = []
        for group in FILTERS[1:4] + ["open"] + FILTERS[4:]:
            found = [t for t in TASKS.values() if self.kind(t) == group and self.search.lower() in f"{t['id']} {t['title']} {t['area']}".lower()]
            if not found or self.filter not in ("all", group) or (group == "closed" and self.filter == "all" and not self.search):
                continue
            title = "NOT STARTED" if group == "open" else "FOR REVIEW" if group == "review" else group.upper()
            rows += ([("", None)] if rows else []) + [(c("head", title) + c("dim", f"  {len(found)}"), None)]
            state = {"needs you": "waiting", "working": "running", "closed": "done"}.get(group)
            for t in found:
                sign = self.mark(state) if state else c("dim", {"review": "○", "on hold": "‖", "open": "·"}[group])
                rows.append((sides(f"{sign} {t['id']}  {t['title']}", c("dim", t["due"]), w), t["id"]))
        return rows or [(c("dim", "No task here. Press f for another filter, or a to add one."), None)]

    def steps_text(self, r, w):
        return [(sides(f"  {self.mark(s['state'])} {fit(s['name'], 11)} {c('dim', s['who'])}",
                       f"{c('yellow' if s['state'] in ('waiting', 'blocked') else 'dim', s['note'])}  {clock(self.secs(s)):>7}", w)) for s in r["steps"]]

    def task(self, w, t):
        rows = [(c("bold", f"{t['id']}  {t['title']}"), None), *[(c("dim", x), None) for x in wrap(t["why"], w)]]
        facts = [t["area"], f"due {t['due']}" if t["due"] else "", f"from {t['from']}", t["pr"]]
        rows += [(c("dim", " · ".join(x for x in facts if x)), None)]
        rows += [("", None), *[(x, None) for x in wrap(t["summary"], w)]] if t["summary"] else []
        asked = self.asks(t["id"])
        if asked:
            rows += [("", None), (c("yellow", f"? {asked['ask']}") + "   " + c("bold", "y") + " yes  " + c("bold", "n") + " no", None)]
        rows += [("", None), (c("head", "RUNS") + c("dim", "  oldest first"), None)]
        for id in t["runs"]:
            r = RUNS[id]
            rows.append((sides(f"{self.mark(r['state'])} {c('bold', fit(r['flow'], 7))} {r['at']}  {WORD.get(r['state'], r['state'])}",
                               c("dim", f"{clock(sum(self.secs(s) for s in r['steps']))}  {r['tokens']}k tokens"), w), id))
            if id == t["runs"][-1]:
                rows += [(x, None) for x in self.steps_text(r, w)]
        if not t["runs"]:
            rows.append((c("dim", "No run yet. Press s to start one."), None))
        if t["debts"]:
            rows += [("", None), (c("head", "DEBTS"), None), *[(x, None) for d in t["debts"] for x in wrap(d, w)]]
        return rows

    def runs(self, w):
        rows = []
        for title, states in (("NEEDS YOU", ("waiting", "blocked")), ("WORKING", ("running",)), ("ENDED", ("done", "failed", "stopped"))):
            found = [r for r in RUNS.values() if r["state"] in states]
            if found:
                rows += ([("", None)] if rows else []) + [(c("head", title) + c("dim", f"  {len(found)}"), None)]
            for r in found:
                name = r["name"] or (TASKS[r["task"]]["title"] if r["task"] else "routine")
                rows.append((sides(f"{self.mark(r['state'])} {fit(r['flow'], 7)} {r['task'] or '    '}  {name}", c("dim", r["at"]), w), r["id"]))
        return rows

    def run_head(self, r, w):
        head = [c("bold", f"{r['task']} {r['flow']}") + f"  {WORD.get(r['state'], r['state'])}", c("dim", r["id"] + (f" · trail {r['trail']}" if r["trail"] else ""))]
        if r["ask"]:
            head.append(c("yellow", f"? {r['ask']}") + "   " + c("bold", "y") + " yes  " + c("bold", "n") + " no")
        return head + [""]

    def steps(self, w, r):
        return [(x, None) for x in self.run_head(r, w)] + [(text, i) for i, text in enumerate(self.steps_text(r, w))]

    def output(self, r, w):
        s = r["steps"][self.sel.get("steps", 0) or 0]
        lines = s["out"]
        if s["state"] == "running" and lines and self.begun:   # sample output arrives line by line
            lines = lines[:min(len(lines), 5 + self.tick() // 2)]
        head = [c("bold", s["name"]) + c("dim", f"  {s['who']}  {clock(self.secs(s))}  {s['note']}"), ""]
        body = [x for line in lines for x in ([line] if line.startswith(" ") else wrap(line, w))]
        return head + (body or [c("dim", "This step did not start yet." if s["state"] == "todo" else "No text was kept for this step.")])

    def inbox(self, w):
        rows = []
        for who, title in (("me", "FOR YOU"), ("team", "FOR YOUR TEAM"), ("other", "OTHER NEWS")):
            found = [i for i in INBOX.values() if i["who"] == who]
            if found:
                rows += ([("", None)] if rows else []) + [(c("head", title), None)]
            rows += [(sides(f"{c('dim', fit(i['app'], 6))}  {i['title']}", c("dim", i["at"]), w), i["id"]) for i in found]
        return rows or [(c("dim", "The inbox is empty."), None)]

    def topic(self, i, w):
        out = [c("bold", i["title"]), c("dim", f"{i['app']} · {i['at']}"), ""]
        out += [c("head", "TO DO"), *wrap(i["todo"], w), ""] if i["todo"] else []
        out += [c("head", "NEWS"), *[x for p in i["parts"] for x in wrap("- " + p, w)], ""]
        return out + [f"{c('bold', 't')} make it a task   {c('bold', 'x')} done   {c('bold', 'o')} open the source"]

    def know(self, w):
        rows = [(c("head", "ASK") + c("dim", "  press / and type a question"), None), ("", None)]
        for kinds, title in ((("ask",), "WAITS FOR YOUR DECISION"), (("decision", "rule", "lesson"), "KNOWN")):
            found = [f for f in FACTS.values() if f["kind"] in kinds]
            if found:
                rows += [(c("head", title), None)] + [(f"{c('yellow' if f['kind'] == 'ask' else 'dim', fit(f['kind'], 8))}  {f['title']}", f["id"]) for f in found] + [("", None)]
        return rows

    def fact(self, f, w):
        out = [c("bold", f["title"]), c("dim", f"{f['kind']} · {f['source']}"), "", *wrap(f["text"], w), ""]
        out += [c("yellow", "? ") + f"{c('bold', 'y')} the new one is right   {c('bold', 'n')} keep the old one", ""] if f["kind"] == "ask" else []
        out += [c("head", "CONNECTED TO")] + [("└ " if n == len(f["links"]) - 1 else "├ ") + x for n, x in enumerate(f["links"])]
        return out + ["", c("dim", "Press o to see it in the graph (browser).")]

    def changed(self):
        return [f for _, fields in SETTINGS.values() for f in fields if f["kind"] != "key" and f["value"] != f["saved"]]

    def shown(self, f, key="value"):
        return ("on" if f[key] else "off") if f["kind"] == "bool" else f[key]

    def toml(self, f, key="value"):
        value = f[key]
        if f["toml"] in ("gate.check", "repos.shop-api.protect", "sources.slack.channels", "sources.trello.labels", "skills.use"):
            return "[" + ", ".join(f'"{x.strip()}"' for x in value.split(",") if x.strip()) + "]"
        return str(value).lower() if f["kind"] == "bool" else value if f["kind"] == "number" else f'"{value}"'

    def settings(self, w):
        rows = [(c("head", "SETTINGS") + c("dim", "  mush.toml of shop"), None)]
        for id, (title, fields) in SETTINGS.items():
            count = sum(f in self.changed() for f in fields)
            missing = sum(f["value"] == "not set" for f in fields)
            rows.append((sides(title, c("yellow", f"{count} changed" if count else f"{missing} key not set" if missing else ""), w), id))
        return rows

    def fields(self, w, id):
        title, fields = SETTINGS[id]
        rows = [(c("head", title.upper()), None)]
        for n, f in enumerate(fields):
            value = self.shown(f)
            color = "green" if value in ("on", "set") else "yellow" if value == "not set" else "dim" if value == "off" else "bold"
            rows.append((f"{c('yellow', '*') if f in self.changed() else ' '} {fit(f['label'], 18)}  {c(color, value)}", n))
        return rows

    def field_help(self, f, w):
        out = [c("bold", f["label"]), c("dim", f["toml"]), "", *wrap(f["help"], w)]
        out += ["", "Choices: " + ", ".join(f["options"])] if f["options"] else []
        if self.changed():
            out += ["", c("head", "NOT SAVED YET")]
            for x in self.changed():
                out += [c("red", f"- {x['toml']} = {self.toml(x, 'saved')}"), c("green", f"+ {x['toml']} = {self.toml(x)}")]
            out += ["", f"{c('bold', 'w')} write to mush.toml   {c('bold', 'u')} undo"]
        work = sum(r["state"] in ("running", "waiting", "blocked") for r in RUNS.values())
        return out + (["", *[c("dim", x) for x in wrap(f"{work} runs did not end yet. They keep the settings they started with.", w)]] if work else [])

    def change(self, f):
        def put(value):
            value = value.strip()
            if f["kind"] == "number" and not (value.isdecimal() and int(value) > 0):
                self.say = f"Not changed: {f['toml']} must be a whole number above 0."
            elif not value:
                self.say = "Not changed: the text is empty."
            else:
                f["value"] = value
        if f["kind"] == "bool":
            f["value"] = not f["value"]
        elif f["kind"] == "pick":
            letters = "".join(str(n + 1) for n in range(len(f["options"])))
            self.ask(f"{f['label']}: " + "  ".join(f"{n} {x}" for n, x in zip(letters, f["options"])), letters, lambda k: put(f["options"][int(k) - 1]))
        elif f["kind"] == "key":
            self.say = f"Mock: `mush key set {f['toml']}` would ask for the key here. The text you type stays hidden."
        else:
            self.ask(f"{f['label']}:", None, put)
            self.typed = f["value"]

    def write(self):
        count = len(self.changed())
        for f in self.changed():
            f["saved"] = f["value"]
        self.say = f"Mock: the check passed, and {count} change(s) would be in mush.toml now." if count else "There is nothing to save."

    # -- layout

    def pane(self):
        return {"task": "task", "run": "steps", "fields": "fields"}[self.view[-1][0]] if self.view else self.page

    def rows(self, pane, w):
        if pane == "task":
            return self.task(w, TASKS[self.view[-1][1]])
        if pane == "steps":
            return self.steps(w, RUNS[self.view[-1][1]])
        if pane == "fields":
            return self.fields(w, self.view[-1][1])
        return getattr(self, pane)(w)

    def beside(self, w):
        pane, key = self.pane(), self.sel.get(self.pane())
        if pane == "home":
            return self.beside_home(w)
        if pane == "steps":
            return self.output(RUNS[self.view[-1][1]], w)
        if key is None:
            return []
        if pane == "settings":
            return [x for x, _ in self.fields(w, key)]
        if pane == "fields":
            return self.field_help(SETTINGS[self.view[-1][1]][1][key], w)
        if pane == "tasks":
            return [x for x, _ in self.task(w, TASKS[key])]
        if pane in ("runs", "task"):
            return self.run_head(RUNS[key], w) + self.steps_text(RUNS[key], w)
        return self.topic(INBOX[key], w) if pane == "inbox" else self.fact(FACTS[key], w)

    def settle(self, pane, rows):
        """Keep the selection on a row that exists."""
        keys = [k for _, k in rows if k is not None]
        old = self.keys.get(pane, [])
        self.keys[pane] = keys
        if self.sel.get(pane) not in keys:
            at = old.index(self.sel[pane]) if self.sel.get(pane) in old else 0
            self.sel[pane] = keys[min(at, len(keys) - 1)] if keys else None

    def draw_list(self, pane, w, h):
        rows = self.rows(pane, w - 2)
        self.settle(pane, rows)
        at = next((n for n, (_, k) in enumerate(rows) if k is not None and k == self.sel[pane]), 0)
        first = max(0, min(at - h // 2, len(rows) - h))
        out = []
        for text, key in rows[first:first + h]:
            chosen = key is not None and key == self.sel[pane]
            out.append(c("sel", "▸ " + fit(plain(text), w - 2)) if chosen else "  " + fit(text, w - 2))
        return out + [" " * w] * (h - len(out))

    def footer(self):
        if self.prompt:
            label, letters, _ = self.prompt
            return c("yellow", label) + " " + (self.typed + "█" if letters is None else "") + c("dim", "   esc cancels")
        pane = self.pane()
        item = {"home": "enter open", "tasks": "enter open  y/n answer  s start  c chat  p hold  x close  f filter  / search",
                "task": "enter open the run  y/n answer  s start  c chat  p hold  x close  esc back", "runs": "enter open  y/n answer  c chat",
                "steps": "y/n answer  c chat  pgup/pgdn scroll  esc back", "inbox": "t task  x done  o source", "know": "y/n decide  / ask  o graph",
                "settings": "enter open  w write  u undo  e editor", "fields": "enter change  w write  u undo  e editor  esc back"}[pane]
        return c("dim", f"{item}  a add  : command  ? help  q quit")

    def frame(self, w, h):
        w, h = max(w, 40), max(h, 12)
        need, work = sum(bool(self.asks(t)) for t in TASKS) + sum(f["kind"] == "ask" for f in FACTS.values()), sum(r["state"] == "running" for r in RUNS.values())
        tabs = " ".join(c("sel", f" {n} {name} ") if key == self.page else f" {n} {name} " for n, (key, name) in enumerate(PAGES, 1))
        right = f"{c('yellow', f'{need} need you')}  {c('cyan', f'{work} working')} "
        top = [sides(f" {c('bold', 'mush')} {c('dim', 'shop')} {tabs}", right if w >= 100 else "", w), c("dim", "─" * w)]
        if self.page == "tasks" and not self.view:
            chosen = "  ".join(c("bold", f"[{f}]") if f == self.filter else c("dim", f) for f in FILTERS)
            top.append(fit("  " + chosen + (c("yellow", f"   search: {self.search}") if self.search else ""), w))
        room = h - len(top) - 3
        if self.help:
            body = [fit("  " + x, w) for x in HELP.strip().splitlines()][:room]
        elif w < 96:
            body = self.draw_list(self.pane(), w, room)
            if self.pane() == "steps" or self.page in ("inbox", "know", "settings"):   # these need their text also in a narrow window
                used = min(len(self.rows(self.pane(), w - 2)), room // 2 + 1)
                text = self.beside(w - 4)
                body = self.draw_list(self.pane(), w, used) + [c("dim", "─" * w)] + [fit("  " + x, w) for x in text[self.scroll:]]
                body = body[:room]
        else:
            lw = min(w // 2, 78)
            left = self.draw_list(self.pane(), lw, room)
            text = self.beside(w - lw - 4)
            self.scroll = max(0, min(self.scroll, len(text) - room))
            text = text[self.scroll:self.scroll + room]
            body = [a + c("dim", " │ ") + fit(b, w - lw - 3) for a, b in zip(left, text + [""] * (room - len(text)))]
        body += [" " * w] * (room - len(body))
        return top + body + [c("dim", "─" * w), fit(" " + self.say, w), fit(" " + self.footer(), w)]

    # -- what the person does

    def ask(self, label, letters, then):
        self.prompt, self.typed = (label, letters, then), ""

    def open(self, kind, id):
        if kind == "fields":
            self.view, self.sel["fields"], self.scroll = [(kind, id)], 0, 0
            return
        page = {"task": "tasks", "run": "runs"}.get(kind, kind)
        if kind in ("task", "run"):
            if kind == "task" or not self.view:
                self.page, self.view = page, []
                self.sel[page] = id
            self.view.append((kind, id))
            if kind == "task":
                asked = self.asks(id)
                self.sel["task"] = asked["id"] if asked else (TASKS[id]["runs"] or [None])[-1]
            else:   # open a run at the step that matters now
                steps = RUNS[id]["steps"]
                self.sel["steps"] = next((n for n, s in enumerate(steps) if s["state"] not in ("done", "todo")), len(steps) - 1)
        else:
            self.page, self.view = page, []
            self.sel[page] = id
        self.scroll = 0

    def current(self):
        """(task or None, run or None) that a key acts on."""
        pane, key = self.pane(), self.sel.get(self.pane())
        if pane == "home" and key and key[0] in ("task", "run"):
            pane, key = {"task": "tasks", "run": "runs"}[key[0]], key[1]
        if pane == "steps":
            r = RUNS[self.view[-1][1]]
        elif pane == "runs" and key:
            r = RUNS[key]
        elif pane in ("tasks", "task"):
            t = TASKS[self.view[-1][1]] if pane == "task" else TASKS.get(key)
            return t, self.asks(t["id"]) if t else None
        else:
            return None, None
        return TASKS.get(r["task"]), r

    def answer(self, yes):
        pane, key = self.pane(), self.sel.get(self.pane())
        fact = FACTS.get(key[1] if pane == "home" and key else key) if pane in ("know", "home") else None
        if fact and fact["kind"] == "ask":
            fact.update(kind="rule", title="One coupon per order" if yes else "Two coupons per order", text="You decided this today.")
            self.say = f"Saved: {fact['title']}."
            return
        _, r = self.current()
        if not r or not r["ask"]:
            self.say = "Nothing waits for an answer here."
        elif yes:
            def go(_):
                at = next(n for n, s in enumerate(r["steps"]) if s["state"] in ("waiting", "blocked"))
                r["steps"][at].update(state="done", note="yes")
                left = [s for s in r["steps"][at + 1:] if s["name"] != "end"]
                if left:
                    left[0].update(state="running", who="claude opus", note="", secs=-self.tick())
                else:
                    r["steps"][-1].update(state="done")
                    if r["task"]:
                        TASKS[r["task"]].update(group="review", why="All its runs are done. Close it if the work is finished, or put it on hold.")
                r.update(ask="", state="running" if left else "done")
                self.say = "Yes. The run goes on." if left else "Yes. The run is done."
            self.ask(f"{r['ask']}? y yes", "y", go)
        else:
            def stop(why):
                s = next(s for s in r["steps"] if s["state"] in ("waiting", "blocked"))
                s.update(state="stopped", note="you said no", out=s["out"] + ["", f"You: {why}"])
                r.update(ask="", state="stopped")
                if r["task"]:
                    TASKS[r["task"]].update(group="review", why="Its newest run is stopped, and no run works on it. Continue it or close the task.")
                self.say = "No. The run stopped, and your reason is kept with it."
            self.ask("No. Why?", None, stop)

    def start(self, t):
        def go(letter):
            flow = {"p": "plan", "b": "build", "f": "fix", "d": "do"}[letter]
            id = f"1229-{time.strftime('%H%M%S')}-{flow}"
            steps = [step(n) for n in FLOWS[flow]]
            steps[0].update(state="running", who="claude opus", secs=-self.tick())
            RUNS[id] = run(id, flow, t["id"], "running", time.strftime("%H:%M"), 0, steps)
            t["runs"].append(id)
            t.update(group="open", why="A run works on it now.")
            self.say = f"Started `mush {flow} --task {t['id']}`. It keeps working when you quit."
        self.ask(f"Start on {t['id']}: p plan  b build  f fix  d do", "pbfd", go)

    def add(self, title, source="you"):
        if title.strip():
            id = f"T{max(int(k[1:]) for k in TASKS) + 1:03d}"
            TASKS[id] = {"id": id, "title": title.strip(), "group": "open", "why": "No run started yet.", "area": "", "due": "", "from": source,
                         "summary": "", "runs": [], "debts": [], "pr": ""}
            self.filter, self.search = "all", ""
            self.open("tasks", id)
            self.say = f"Added {id}. Press s to start a run."

    def command(self, text):
        words = text.split()
        if not words:
            return
        if len(words) == 2 and words[0] == "show" and words[1].upper() in TASKS:
            self.open("task", words[1].upper())
        elif words[0] in dict(PAGES) or words[0] == "knowledge":
            self.page, self.view = "know" if words[0] == "knowledge" else words[0], []
        else:
            self.say = f"Mock: `mush {text}` would run here and show its output."

    def move(self, by):
        pane = self.pane()
        keys = self.keys.get(pane) or []
        if keys:
            self.sel[pane] = keys[max(0, min(len(keys) - 1, keys.index(self.sel[pane]) + by if self.sel[pane] in keys else 0))]
            if pane != "home":
                self.scroll = 0

    def key(self, k):
        if self.prompt:
            _, letters, then = self.prompt
            if k == "esc":
                self.prompt = None
            elif letters is not None:
                if k in letters:
                    self.prompt = None
                    then(k)
            elif k == "enter":
                self.prompt = None
                then(self.typed)
            elif k == "back":
                self.typed = self.typed[:-1]
            elif len(k) == 1:
                self.typed += k
            return
        self.say = ""
        if self.help:
            self.help = False
            return
        task, r = self.current()
        pane, at = self.pane(), self.sel.get(self.pane())
        names = [p for p, _ in PAGES]
        if k == "q" and self.changed():
            self.ask(f"{len(self.changed())} setting(s) are not saved. Quit and lose them? y yes", "y", lambda _: setattr(self, "done", True))
        elif k == "q":
            self.done = True
        elif self.page == "settings" and k in ("w", "u", "e"):
            if k == "w":
                self.write()
            elif k == "u":
                for f in self.changed():
                    f["value"] = f["saved"]
                self.say = "The changes are undone."
            else:
                self.say = "Mock: mush.toml would open in your editor. mush checks the file when you come back."
        elif pane == "fields" and k in ("enter", "right", "l", " "):
            self.change(SETTINGS[self.view[-1][1]][1][at])
        elif k == "?":
            self.help = True
        elif k in "123456" or k == "tab":
            self.page, self.view, self.scroll = names[(names.index(self.page) + 1) % len(names) if k == "tab" else int(k) - 1], [], 0
        elif k in ("up", "k", "down", "j"):
            self.move(-1 if k in ("up", "k") else 1)
        elif k in ("pgup", "pgdn"):
            self.scroll = max(0, self.scroll + (10 if k == "pgdn" else -10))
        elif k in ("esc", "left", "h", "back"):
            if self.view:
                self.view.pop()
            elif self.search:
                self.search = ""
            self.scroll = 0
        elif k in ("enter", "right", "l"):
            if at is not None and pane in ("home", "tasks", "task", "runs", "settings"):
                self.open(*(at if pane == "home" else ("fields" if pane == "settings" else "task" if pane == "tasks" else "run", at)))
        elif k in ("y", "n"):
            self.answer(k == "y")
        elif k == "a":
            self.ask("New task:", None, self.add)
        elif k == ":":
            self.ask("mush", None, self.command)
        elif k == "/" and self.page == "know":
            self.ask("Ask the project:", None, lambda q: setattr(self, "say", f"Mock: the answer of `mush know \"{q}\"` would show at the right."))
        elif k == "/":
            def find(text):
                self.page, self.view, self.filter, self.search = "tasks", [], "all", text.strip()
            self.ask("Search tasks:", None, find)
        elif k == "f" and pane == "tasks":
            self.filter = FILTERS[(FILTERS.index(self.filter) + 1) % len(FILTERS)]
        elif k == "o":
            self.say = "Mock: this item would open in the browser (`mush ui`)."
        elif k == "x" and pane == "inbox" and at:
            del INBOX[at]
            self.say = "Done. The topic is out of the inbox."
        elif k == "t" and pane == "inbox" and at:
            i = INBOX.pop(at)
            self.add(i["title"], i["app"])
        elif k == "s" and task:
            self.start(task)
        elif k == "c" and (task or r):
            self.say = "Mock: mush steps aside and `claude --resume` opens here. When you leave the chat, this page comes back."
        elif k == "p" and task:
            if task["group"] == "hold":
                task.update(group="review" if task["runs"] else "open", why="You took it off hold.")
            else:
                self.ask("On hold. What does it wait for?", None, lambda why: task.update(group="hold", why=f"On hold since today: {why or 'no reason given'}."))
        elif k == "x" and task:
            if task["group"] == "closed":
                task.update(group="review" if task["runs"] else "open", why="You opened it again.")
            else:
                self.ask(f"Close {task['id']}? y yes", "y", lambda _: task.update(group="closed", why="This task is closed."))


# ---------------------------------------------------------------- the terminal

if os.name == "nt":
    import msvcrt

    def read_key(wait):
        end = time.time() + wait
        while not msvcrt.kbhit():
            if time.time() > end:
                return None
            time.sleep(0.01)
        ch = msvcrt.getwch()
        if ch in "\x00\xe0":
            return {"H": "up", "P": "down", "K": "left", "M": "right", "I": "pgup", "Q": "pgdn"}.get(msvcrt.getwch(), "")
        return {"\r": "enter", "\x1b": "esc", "\t": "tab", "\x08": "back", "\x03": "quit"}.get(ch, ch)
else:
    import select

    def read_key(wait):
        if not select.select([0], [], [], wait)[0]:
            return None
        ch = os.read(0, 16).decode("utf-8", "replace")
        named = {"\x1b[A": "up", "\x1b[B": "down", "\x1b[D": "left", "\x1b[C": "right", "\x1b[5~": "pgup", "\x1b[6~": "pgdn",
                 "\r": "enter", "\n": "enter", "\x1b": "esc", "\t": "tab", "\x7f": "back", "\x08": "back", "\x03": "quit"}
        return named.get(ch, "" if ch.startswith("\x1b") else ch[:1])


def interact():
    old = None
    if os.name == "nt":
        os.system("")   # turns on colors in the old Windows console
    else:
        import termios
        import tty
        old = termios.tcgetattr(0)
        tty.setcbreak(0)
    app, last = App(), None
    sys.stdout.write("\x1b[?1049h\x1b[?25l")
    try:
        while not app.done:
            size = shutil.get_terminal_size()
            lines = app.frame(*size)[:size.lines]
            if lines != last:   # draw over the old text, never clear first: no flicker
                sys.stdout.write("\x1b[H" + "\r\n".join(x + "\x1b[K" for x in lines) + "\x1b[J")
                sys.stdout.flush()
                last = lines
            k = read_key(0.2)
            if k == "quit":
                break
            if k:
                app.key(k)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        if old:
            termios.tcsetattr(0, termios.TCSADRAIN, old)


SCREENS = {"home": "", "tasks": "2", "task": ["2", "enter"], "run": ["3", "down", "down", "enter"], "inbox": "4", "knowledge": "5", "settings": ["6", "enter", "down", "enter", "2"]}


def show(name, w, h):
    app = App()
    app.begun = 0   # no clock and no spinner: the same text each time
    app.tick = lambda: 0
    app.frame(w, h)
    for k in SCREENS[name]:
        app.key(k)
        app.frame(w, h)
    lines = app.frame(w, h)
    color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    print("\n".join(x if color else plain(x).rstrip() for x in lines))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = argparse.ArgumentParser(description="Mock of mush in the terminal (sample data).")
    args.add_argument("--print", nargs="?", const="all", choices=["all", *SCREENS], help="print one screen or all, and stop")
    args.add_argument("--width", type=int, default=120)
    args.add_argument("--height", type=int, default=30)
    a = args.parse_args()
    if a.print:
        for name in SCREENS if a.print == "all" else [a.print]:
            show(name, a.width, a.height)
            print()
    elif sys.stdin.isatty() and sys.stdout.isatty():
        interact()
    else:
        print("This needs a terminal. Use --print to print the screens.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
