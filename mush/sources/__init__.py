"""Task sources and `mush next` (SPEC: Task sources).

1. Collect: one read-only agent call per source, in parallel, with only the connector's read tools (S3). The reply
   is checked against the schema; a bad item is reported, never guessed at.
2. Triage: unstructured items (messages, meeting notes) go to the `triage` role as text, in memory only. Its tasks
   name an area and an owner, or say what is unresolved. A duplicate of a known task is linked to it.
3. Group for the person: yours, in your areas but owned by someone else, waiting on another lead, unresolved.
4. Show. Nothing is written anywhere, except `mush next --add` into `.mush/tasks.toml` and, after a yes, one card.

Privacy (M17, M22, M35): mush stores ids, titles and links only. Item texts live in memory for the triage call.
A source's `allow_agents` names the agents that may see its content; others never get it.
"""

from __future__ import annotations

import json
import re
import time
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from mush import notes
from mush.agents import Access, Reply, Request
from mush.flows import prompts
from mush.team import Identity, Team
from mush.workspace import Workspace

CONNECTOR = "mcp__claude_ai_{app}__{tool}"
# kind -> (claude.ai connector app, read tools, structured: items are tasks without triage)
KINDS = {
    "trello": ("Trello", ["trelloReadBoard", "trelloReadList", "trelloReadCard", "trelloSearch", "trelloReadMember"],
               True),
    "notion": ("Notion", ["notion-search", "notion-fetch", "notion-query-meeting-notes"], False),
    "slack": ("Slack", ["slack_read_channel", "slack_read_thread", "slack_search_public", "slack_search_channels",
                        "slack_read_user_profile"], False),
}
CARD_TOOLS = {"trello": ["trelloReadBoard", "trelloReadList", "trelloWriteCard"]}
POST_TOOLS = {"slack": ["slack_search_channels", "slack_send_message"]}
OWN_KEYS = {"via", "kind", "tools", "allow_agents", "members", "add_list", "me", "teams", "account"}  # mush's keys; the rest goes to the agent
REQUIRED = {"id", "title", "link", "source", "status"}
OPTIONAL = {"area", "assignee", "due", "text"}
STATUSES = {"open", "doing", "done", "unknown"}
VIA_LATER = {"mcp", "api"}  # SPEC: later
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TEXT_LIMIT = 2000


class SourceError(Exception):
    pass


@dataclass
class Item:
    id: str
    title: str
    link: str
    source: str
    status: str
    area: str | None = None
    assignee: str | None = None
    due: str | None = None
    text: str | None = field(default=None, repr=False)  # memory only


@dataclass
class Task:
    id: str
    title: str
    source: str
    status: str = "open"
    links: list[str] = field(default_factory=list)
    area: str | None = None
    owners: list[str] = field(default_factory=list)
    due: str | None = None
    unresolved: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    known: str | None = None  # triage: the id of the known task this one duplicates


@dataclass
class Collected:
    source: str
    items: list[Item] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


Caller = Callable[[str, Request], Reply]


def kind_of(name: str, spec: dict) -> str:
    return spec.get("kind", name)


def allowed(spec: dict, agent: str) -> bool:
    agents = spec.get("allow_agents")
    return agents is None or agent in agents


def reader(config, spec: dict, cls: str = "light") -> str:
    """The model that reads this source: the one that `via` names, else (`via = "auto"`, the default) the first model
    for this job class that has the connectors, may read the source, and has room in its limits."""
    via = spec.get("via") or "auto"
    if via != "auto":
        return via
    from mush import pick
    return next(iter(pick.able(config, cls, Access.COLLECT, lambda n: allowed(spec, n))), "auto")


def tools(name: str, spec: dict, table: dict[str, list[str]] | None = None) -> list[str]:
    kind = kind_of(name, spec)
    if "tools" in spec and table is None:
        return list(spec["tools"])
    if kind not in KINDS:
        raise SourceError(f"sources.{name}: no tool list for kind '{kind}'; set `tools` to the exact tool names")
    app, read, _ = KINDS[kind]
    names = (table or {}).get(kind, read)
    return [CONNECTOR.format(app=app, tool=tool) for tool in names]


# ---------------------------------------------------------------- collect


def collect_prompt(name: str, spec: dict, allowed_tools: list[str], me: str | None,
                   areas: list[str] | None = None) -> str:
    settings = {k: v for k, v in spec.items() if k not in OWN_KEYS}
    lines = [f"name: {name}", f"kind: {kind_of(name, spec)}", *(f"{k}: {json.dumps(v)}" for k, v in settings.items()),
             "areas: " + (json.dumps(areas) if areas else "none; leave `area` out of every item")]
    return prompts.build("collect", [("Source", "\n".join(lines)), ("Tools", "\n".join(allowed_tools)),
                                     ("Me", me or "unknown")], heading="#")


def parse_json(text: str) -> dict:
    cleaned = prompts.clean(text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.S)  # a sentence around the object
        if not match:
            raise SourceError("the reply is not JSON") from None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            raise SourceError("the reply is not JSON") from None
    if not isinstance(data, dict):
        raise SourceError("the reply is not a JSON object")
    return data


def check_items(name: str, data: dict, team: Team) -> Collected:
    """Schema check of a collect reply. A bad item is reported by its position and field, not by its content."""
    out = Collected(name)
    unknown: list[int] = []
    errors = data.get("errors", [])
    out.errors += [f"{name}: {str(e)[:300]}" for e in (errors if isinstance(errors, list) else [errors])]
    items = data.get("items")
    if not isinstance(items, list):
        out.errors.append(f"{name}: the reply has no `items` list")
        return out
    for n, raw in enumerate(items, 1):
        problems = []
        if not isinstance(raw, dict):
            out.errors.append(f"{name}: item {n} is not an object")
            continue
        missing = sorted(REQUIRED - raw.keys())
        extra = sorted(raw.keys() - REQUIRED - OPTIONAL)
        if missing:
            problems.append(f"missing {', '.join(missing)}")
        if extra:
            problems.append(f"unknown field(s) {', '.join(extra)}")
        if any(not isinstance(raw.get(k), str) for k in raw.keys() & (REQUIRED | OPTIONAL) if raw.get(k) is not None):
            problems.append("a field is not a string")
        if not problems:
            if raw["status"] not in STATUSES:
                problems.append(f"status '{raw['status'][:20]}'")
            if raw.get("due") and not DATE.fullmatch(raw["due"]):
                problems.append("due is not YYYY-MM-DD")
            if raw["source"] != name:
                problems.append(f"source is not '{name}'")
            if not raw["link"].startswith("https://"):
                problems.append("link is not https")
        if problems:
            out.errors.append(f"{name}: item {n} dropped: {'; '.join(problems)}")
            continue
        area = raw.get("area")
        item = Item(raw["id"], raw["title"].strip()[:100], raw["link"], name, raw["status"],
                    area if area in team.areas else None, raw.get("assignee"), raw.get("due"),
                    (raw.get("text") or None) and raw["text"][:TEXT_LIMIT])
        if area and area not in team.areas:
            unknown.append(n)
        out.items.append(item)
    if unknown:  # one line, not one per item: a board's labels often are no areas
        out.errors.append(f"{name}: {len(unknown)} item(s) name an unknown area (items {_ranges(unknown)}); "
                          "their area is left open")
    return out


def _ranges(numbers: list[int]) -> str:
    spans, start = [], numbers[0]
    for prev, cur in zip(numbers, numbers[1:] + [None]):
        if cur != prev + 1:
            spans.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = cur
    return ", ".join(spans)


def by_key(workspace: Workspace, name: str, spec: dict, me: Identity) -> Collected:
    """The items of a source through the API of the app, with the person's key (mush.apps): no model call."""
    from mush import apps, inbox
    from mush.apps.gather import Gather
    kind, team, out = kind_of(name, spec), Team(workspace.config.data), Collected(name)
    days = re.match(r"\d+", str(spec.get("since") or ""))
    since = time.time() - (int(days.group(0)) if days else {"slack": 7}.get(kind, 14)) * 86400
    try:
        gather = Gather(kind, inbox.folder(workspace), str(spec.get("account") or ""), inbox.notion_account(workspace), inbox.trello_account(workspace))
        if kind == "trello":
            from mush.apps.trello import in_scope
            board, mine = gather.client.board(spec["board"], "open"), gather.client.me()["id"]
            login = team.mushers.get(me.name or "", {}).get("github") or me.name
            names = {**{"doing": "In progress", "review": "In review", "done": "Done"}, **(spec.get("card_lists") or {})}
            by_list = {names["doing"].lower(): "doing", names["review"].lower(): "doing", names["done"].lower(): "done"}
            for c in board.cards.values():
                where = board.lists.get(c["idList"], "")
                status = by_list.get(where.lower(), "open")
                if status == "done" or not in_scope(c, spec.get("labels") or [], mine) or spec.get("list") and where != spec["list"]:
                    continue
                tags = [where] if spec.get("area_by") == "list" else [x["name"] for x in c["labels"]]
                people = [login if m == mine else board.members[m]["fullName"] for m in c["idMembers"] if m in board.members]
                out.items.append(Item(f"{name}:{c['shortLink']}", c["name"].strip()[:100], f"https://trello.com/c/{c['shortLink']}", name, status,
                                      next((t for t in tags if t in team.areas), None), ", ".join(x for x in people if x) or None, (c.get("due") or "")[:10] or None))
            return out
        for place, area in inbox.places_of(kind, name, spec).items():
            units, _, problems = gather.place(spec, place, "", since, time.time(), {}, False, lambda *a: None)
            out.errors += [f"{name}: {p}" for p in problems]
            for u in units:
                if kind == "slack" and spec.get("mentions") and not any("mentions the person" in f for f in u.facts):
                    continue
                text = u.docs[0].text if kind == "notion" and u.docs else u.text[-TEXT_LIMIT:]
                out.items.append(Item(u.id, u.title[:100], u.link, name, "unknown", area if area in team.areas else None, None, None, text[:TEXT_LIMIT * (4 if kind == "notion" else 1)]))
    except (apps.AppError, KeyError) as error:
        out.errors.append(f"{name}: {error}")
    return out


def uses_key(name: str, spec: dict) -> bool:
    """Code reads this source with a key. A source that names an account is never read in another way: the connector of
    the model can belong to another account."""
    from mush import apps
    kind = kind_of(name, spec)
    return kind in apps.NAMES and (bool(spec.get("account")) or spec.get("via", "auto") == "auto" and "tools" not in spec and apps.ready(kind))


def collect(workspace: Workspace, call: Caller, name: str, spec: dict, me: Identity) -> Collected:
    if uses_key(name, spec):
        return by_key(workspace, name, spec, me)
    via = reader(workspace.config, spec)
    if via == "auto":
        return Collected(name, errors=[f"{name}: no Claude model may read this source; add one on the Models tab"])
    if via in VIA_LATER:
        return Collected(name, errors=[f"{name}: via = \"{via}\" is not built yet; use a claude model"])
    if via == "paste":
        return Collected(name)  # its items come from `mush next --paste`
    if not allowed(spec, via):
        return Collected(name, errors=[f"{name}: model '{via}' is not in allow_agents"])
    try:
        names = tools(name, spec)
    except SourceError as error:
        return Collected(name, errors=[str(error)])
    account = {v: k for k, v in spec.get("members", {}).items()}.get(me.name or "", None)
    login = Team(workspace.config.data).mushers.get(me.name or "", {}).get("github")
    prompt = collect_prompt(name, spec, names, spec.get("me") or account or login or me.name,
                            sorted(Team(workspace.config.data).areas))
    try:
        reply = call(via, Request(prompt, None, Access.COLLECT, timeout=600, tool_cap=60, allowed_tools=names))
    except Exception as error:
        return Collected(name, errors=[f"{name}: the collect call failed: {type(error).__name__}: {error}"[:400]])
    if not reply.ok:
        return Collected(name, errors=[f"{name}: the collect call failed: {reply.error[:300]}"])
    try:
        return check_items(name, parse_json(reply.text), Team(workspace.config.data))
    except SourceError as error:
        return Collected(name, errors=[f"{name}: {error}"])


# ---------------------------------------------------------------- tasks


def owners_of(assignee: str | None, spec: dict, team: Team) -> tuple[list[str], list[str]]:
    """Musher ids for a source's account names, by the source's `members` map, the musher id or the GitHub login."""
    if not assignee:
        return [], []
    members = {k.lower(): v for k, v in spec.get("members", {}).items()}
    logins = {(m.get("github") or "").lower(): musher for musher, m in team.mushers.items()}
    found, unresolved = [], []
    for name in [n.strip() for n in assignee.split(",") if n.strip()]:
        key = name.lstrip("@").lower()
        musher = members.get(key) or (key if key in team.mushers else None) or logins.get(key)
        if musher:
            found.append(musher)
        else:
            unresolved.append(f"owner: '{name[:40]}' matches no musher")
    return sorted(set(found)), unresolved


def from_item(item: Item, spec: dict, team: Team) -> Task:
    owners, unresolved = owners_of(item.assignee, spec, team)
    return Task(item.id, item.title, item.source, item.status, [item.link], item.area, owners, item.due,
                unresolved, [item.id])


def triage_prompt(team_json: dict, items: list[Item], known: list[Task], config=None) -> str:
    blocks = "\n\n".join(f"id: {i.id}\nsource: {i.source}\nlink: {i.link}\n"
                         + prompts.block("ITEM", i.id, i.text or i.title) for i in items)
    known_lines = "\n".join(f"- id: {t.id}; title: {t.title}; links: {', '.join(t.links)}" for t in known)
    sections = [("Team", json.dumps(team_json, indent=1, ensure_ascii=False)), ("Items", blocks)]
    if known:
        sections.append(("Known tasks", known_lines))
    if config is not None:   # the triage flow's agent node: its task, role and skills
        from mush.flows import system
        return system.prompt(config, "triage", sections, heading="#")
    return prompts.build("triage", sections, heading="#")


def check_tasks(data: dict, items: list[Item], known: list[Task], team: Team) -> tuple[list[Task], list[str]]:
    by_id = {i.id: i for i in items}
    known_ids = {t.id for t in known}
    tasks, errors = [], []
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        return [], ["triage: the reply has no `tasks` list"]
    covered: set[str] = set()
    for n, raw in enumerate(raw_tasks, 1):
        if not isinstance(raw, dict) or not isinstance(raw.get("title"), str):
            errors.append(f"triage: task {n} has no title")
            continue
        ids = [i for i in raw.get("items") or [] if i in by_id]
        if not ids:
            errors.append(f"triage: task {n} names no known item")
            continue
        covered.update(ids)
        unresolved = [str(u)[:200] for u in raw.get("unresolved") or []]
        area = raw.get("area")
        if area is not None and area not in team.areas:
            unresolved.append(f"area: '{str(area)[:40]}' is not an area")
            area = None
        owner = raw.get("owner")
        if owner is not None and owner not in team.mushers:
            unresolved.append(f"owner: '{str(owner)[:40]}' is not a musher")
            owner = None
        due = raw.get("due") if isinstance(raw.get("due"), str) and DATE.fullmatch(raw["due"]) else None
        task = Task(f"triage:{ids[0]}", raw["title"].strip()[:100], by_id[ids[0]].source,
                    "done" if raw.get("status") == "done" else "open", [by_id[i].link for i in ids], area,
                    [owner] if owner else [], due, unresolved, ids)
        task.known = raw.get("known") if raw.get("known") in known_ids else None
        tasks.append(task)
    for item in items:  # never drop an item: one triage did not use becomes an unresolved task
        if item.id not in covered:
            tasks.append(Task(item.id, item.title, item.source, item.status, [item.link], item.area, [], item.due,
                              ["triage found no task in it; check it yourself"], [item.id]))
    return tasks, errors


def triage(workspace: Workspace, call: Caller, items: list[Item], known: list[Task], me: Identity,
           agent: str | None) -> tuple[list[Task], list[str]]:
    team = Team(workspace.config.data)
    if not items:
        return [], []
    if agent is None:
        return [Task(i.id, i.title, i.source, i.status, [i.link], i.area, [], i.due,
                     ["not triaged: set agents.triage.model"], [i.id]) for i in items], []
    from mush.flows import system
    prompt = triage_prompt(team.as_json(me), items, known, workspace.config)
    try:
        reply = call(agent, Request(prompt, None, Access.TEXT, timeout=600,
                                    style=system.style(workspace.config, "triage")))
        if not reply.ok:
            raise SourceError(reply.error[:300])
        return check_tasks(parse_json(reply.text), items, known, team)
    except Exception as error:
        return [Task(i.id, i.title, i.source, i.status, [i.link], i.area, [], i.due, ["triage failed"], [i.id])
                for i in items], [f"triage: {str(error)[:300]}"]


# ---------------------------------------------------------------- local tasks


def tasks_file(workspace: Workspace) -> Path:
    return workspace.state / "tasks.toml"


def local_tasks(workspace: Workspace) -> list[Task]:
    path = tasks_file(workspace)
    if not path.is_file():
        return []
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    return [Task(t["id"], t["title"], "local", t.get("status", "open"), list(t.get("links", [])), t.get("area"),
                 list(t.get("owners", [])), t.get("due"), [], [t["id"]]) for t in data.get("task", [])]


def save_local(workspace: Workspace, tasks: list[Task]) -> Path:
    path = tasks_file(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = ["# mush next --add: local tasks (ids, titles, links; never message bodies)\n"]
    for t in tasks:
        out.append("\n[[task]]\n" + "".join(
            f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in
            [("id", t.id), ("title", t.title), ("status", t.status), ("area", t.area), ("owners", t.owners),
             ("due", t.due), ("links", t.links)] if value is not None))
    path.write_text("".join(out), encoding="utf-8", newline="\n")
    return path


def add(workspace: Workspace, title: str, area: str | None, owner: str | None) -> Task:
    team = Team(workspace.config.data)
    if area is not None and area not in team.areas:
        raise SourceError(f"unknown area '{area}'; areas: {', '.join(sorted(team.areas)) or '(none)'}")
    if owner is not None and owner not in team.mushers:
        raise SourceError(f"unknown musher '{owner}'; mushers: {', '.join(sorted(team.mushers)) or '(none)'}")
    tasks = local_tasks(workspace)
    number = max([int(t.id.split(":")[1]) for t in tasks if re.fullmatch(r"local:\d+", t.id)] or [0]) + 1
    owner = owner or team.lead(area)
    task = Task(f"local:{number}", title.strip()[:100], "local", "open", [], area, [owner] if owner else [])
    save_local(workspace, [*tasks, task])
    return task


def card_prompt(name: str, spec: dict, task: Task) -> str:
    settings = {k: v for k, v in spec.items() if k not in OWN_KEYS}
    lines = [f"board: {json.dumps(settings.get('board'))}", f"list: {json.dumps(spec.get('add_list', 'the first open list'))}",
             f"title: {json.dumps(task.title)}"]
    return prompts.build("card", [("Card", "\n".join(lines))])


def write_card(workspace: Workspace, call: Caller, name: str, spec: dict, task: Task) -> str:
    """Create one card with only the write tool (after the person's yes). Returns its link."""
    kind = kind_of(name, spec)
    if kind not in CARD_TOOLS:
        raise SourceError(f"{name}: mush writes cards only to trello")
    from mush import apps
    account = str(spec.get("account") or "")
    if account or apps.ready("trello") and apps.key("trello_write"):
        from mush.apps.trello import Writer
        try:
            client = Writer(account=account)
            board = client.board(spec["board"], "open")
            target = board.list_id(spec["add_list"]) if spec.get("add_list") else next(iter(board.lists), "")
            if not target:
                raise SourceError(f"{name}: the board has no list '{spec.get('add_list', '')}'")
            return client.post("cards", idList=target, name=task.title)["shortUrl"]
        except apps.AppError as error:
            raise SourceError(f"{name}: {error}") from None
    via = reader(workspace.config, spec)
    if via == "auto" or not allowed(spec, via):
        raise SourceError(f"{name}: no Claude model may use this source (`via`, `allow_agents`)")
    names = tools(name, spec, CARD_TOOLS)
    reply = call(via, Request(card_prompt(name, spec, task), None, Access.COLLECT, timeout=300, tool_cap=10,
                                      allowed_tools=names))
    if not reply.ok:
        raise SourceError(f"{name}: the card call failed: {reply.error[:300]}")
    data = parse_json(reply.text)
    link = data.get("link")
    if not isinstance(link, str) or not link.startswith("https://"):
        raise SourceError(f"{name}: the card call gave no link: {str(data.get('error', ''))[:200]}")
    return link


def post_message(workspace: Workspace, call: Caller, name: str, spec: dict, channel: str, text: str) -> str:
    """Post one Slack message with only the send tool (after the person's yes). Returns its link."""
    if kind_of(name, spec) not in POST_TOOLS:
        raise SourceError(f"{name}: mush posts messages only to slack")
    if spec.get("account"):   # the connector would post as another account
        raise SourceError(f"{name}: mush posts to Slack only through the connector of a Claude model, and this source uses the account '{spec['account']}'")
    via = reader(workspace.config, spec)
    if via == "auto" or not allowed(spec, via):
        raise SourceError(f"{name}: no Claude model may use this source (`via`, `allow_agents`)")
    prompt = prompts.build("post", [("Message", f"channel: {json.dumps(channel)}\ntext: {json.dumps(text)}")])
    reply = call(via, Request(prompt, None, Access.COLLECT, timeout=300, tool_cap=10,
                                      allowed_tools=tools(name, spec, POST_TOOLS)))
    if not reply.ok:
        raise SourceError(f"{name}: the post call failed: {reply.error[:300]}")
    data = parse_json(reply.text)
    link = data.get("link")
    if not isinstance(link, str) or not link.startswith("https://"):
        raise SourceError(f"{name}: the post call gave no link: {str(data.get('error', ''))[:200]}")
    return link


# ---------------------------------------------------------------- next


@dataclass
class Next:
    groups: dict[str, list[Task]]
    debts: list[str]
    errors: list[str]

    def as_json(self) -> dict:
        return {"groups": {g: [asdict(t) for t in ts] for g, ts in self.groups.items()}, "debts": self.debts,
                "errors": self.errors}


GROUPS = ("yours", "in your areas, owned by others", "waiting on another lead", "unresolved")


def my_areas(team: Team, me: str | None) -> set[str | None]:
    """The areas whose nearest lead is me (None is the whole workspace). An area with its own lead belongs to
    that lead, even under an area I lead: its tasks wait on that lead first (SPEC: escalation)."""
    if me is None:
        return set()

    def nearest(area: str | None) -> str | None:
        return next((lead for a in team.chain(area) if (lead := team.lead(a))), None)

    return {a for a in [None, *team.areas] if nearest(a) == me}


def group(tasks: list[Task], team: Team, me: str | None, area: str | None = None) -> dict[str, list[Task]]:
    mine = my_areas(team, me)
    groups: dict[str, list[Task]] = {g: [] for g in GROUPS}
    for task in tasks:
        if task.status == "done":
            continue
        if area is not None and area not in team.chain(task.area):
            continue
        in_mine = task.area in mine
        if me in task.owners:
            groups["yours" if in_mine else "waiting on another lead"].append(task)
        elif task.unresolved and (in_mine or not task.owners):
            groups["unresolved"].append(task)
        elif in_mine:
            groups["in your areas, owned by others"].append(task)
    for tasks_ in groups.values():
        tasks_.sort(key=lambda t: (t.due or "9999", t.title))
    return groups


def next_tasks(workspace: Workspace, call: Caller, me: Identity, area: str | None = None,
               pasted: str | None = None) -> Next:
    config = workspace.config.data
    team = Team(config)
    if area is not None and area not in team.areas:
        raise SourceError(f"unknown area '{area}'; areas: {', '.join(sorted(team.areas)) or '(none)'}")
    sources: dict[str, dict] = workspace.config.sources
    with ThreadPoolExecutor(max_workers=max(1, len(sources))) as pool:
        collected = list(pool.map(lambda kv: collect(workspace, call, kv[0], kv[1], me), sources.items()))
    errors = [e for c in collected for e in c.errors]
    if pasted and pasted.strip():
        collected.append(Collected("paste", [Item("paste:1", pasted.strip().splitlines()[0][:100], "(pasted)",
                                                  "paste", "open", text=pasted.strip()[:TEXT_LIMIT * 4])]))
    known = local_tasks(workspace)
    unstructured: dict[str, list[Item]] = {}
    for c in collected:
        spec = sources.get(c.source, {"via": "paste"})
        structured = KINDS.get(kind_of(c.source, spec), (None, None, False))[2]
        for item in c.items:
            if structured or not item.text:
                known.append(from_item(item, spec, team))
            else:
                unstructured.setdefault(c.source, []).append(item)
    from mush.flows import system
    agent = system.model(workspace.config, "triage")
    tasks = list(known)
    by_id = {t.id: t for t in known}
    for name, items in unstructured.items():
        spec = sources.get(name, {"via": "paste"})
        who = agent if agent is None or allowed(spec, agent) else None
        found, triage_errors = triage(workspace, call, items, known, me, who)
        if agent is not None and who is None:
            for task in found:
                task.unresolved = [f"not triaged: model '{agent}' is not in {name}'s allow_agents"]
        errors += triage_errors
        for task in found:
            twin = by_id.get(task.known or "")
            if twin is not None:  # the same task elsewhere: one task, all links
                twin.links += [link for link in task.links if link not in twin.links]
                twin.items += task.items
            else:
                tasks.append(task)
    debts = [f"{n.path} ({n.area or 'workspace'}): {n.get('summary')}" for n in notes.load(workspace)
             if n.get("kind") == "debt" and n.get("status") == "active" and n.area in my_areas(team, me.name)]
    return Next(group(tasks, team, me.name, area), debts, errors)


def render(result: Next) -> list[str]:
    lines = []
    for name, tasks in result.groups.items():
        lines.append(f"{name.capitalize()} ({len(tasks)})")
        for t in tasks:
            who = ", ".join(t.owners) or "no owner"
            due = f", due {t.due}" if t.due else ""
            lines.append(f"- [{t.area or 'workspace'}] {t.title} ({who}{due}; {t.id})")
            lines += [f"    {link}" for link in t.links]
            lines += [f"    unresolved: {u}" for u in t.unresolved]
        lines.append("")
    if result.debts:
        lines.append(f"Debts in your areas ({len(result.debts)})")
        lines += [f"- {d}" for d in result.debts]
        lines.append("")
    lines += [f"error: {e}" for e in result.errors]
    return lines
