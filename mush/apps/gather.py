"""What changed in one place (a channel, a board, a Notion page) since a time, as units of text. Code only, no model."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from mush.apps import AppError, Unit, ready

WORKERS = 4


class Gather:
    """The clients of one check. One source that has no key does not stop the others."""

    def __init__(self, kind: str, folder: Path | None = None, account: str = "", notion: str = "", trello: str = ""):
        """`account`: whose keys (mush.connections). `notion`, `trello`: the accounts for the Notion pages and the
        Trello cards that messages link to."""
        self.kind = kind
        if kind == "slack":
            from mush.apps.slack import Slack
            self.client: Any = Slack(account=account)
        elif kind == "trello":
            from mush.apps.trello import Trello
            self.client = Trello(account=account)
        else:
            from mush.apps.notion import Notion
            self.client = Notion(cache=folder / f"notion.parents{'.' + account if account else ''}.json" if folder else None, account=account)
        self.notion = None
        if kind == "slack" and ready("notion", notion):
            from mush.apps.notion import Notion
            self.notion = Notion(account=notion)
        self.trello = None
        if kind == "slack" and ready("trello", trello):
            from mush.apps.trello import Trello
            self.trello = Trello(account=trello)

    def one(self, item: dict[str, Any]) -> Unit:
        """All of one topic again, not only what is new: its thread, card or page, with what it links to."""
        here = item["id"].partition(":")[2]
        if self.kind == "slack":
            channel, _, ts = here.partition("/")
            unit = self.client.unit(channel, item["channel"], ts, float(ts) - 1, self.notion, True, self.trello)
        elif self.kind == "trello":
            if "/" in here:
                raise AppError("this topic counts the changes of a whole board, so there is no card to read")
            doc = self.client.card(here)
            if doc.read == "no":
                raise AppError(doc.why)
            unit = Unit(item["id"], item["channel"], doc.name.removeprefix("Trello card: "), item["link"], float(item["latest"]), doc.text, people=item.get("people") or [])
        else:
            unit = self.client.unit(self.client.get(f"pages/{here}"), item["channel"])[0]
        if unit is None:
            raise AppError("there is no text to read any more")
        return unit

    def place(self, spec: dict[str, Any], place: str, place_id: str, since: float, now: float, known: dict[str, dict[str, Any]],
              first: bool, tell: Callable[[int, int, str], None]) -> tuple[list[Unit], str, list[str]]:
        """The units with news, the id of the place, and the problems (a problem means: read this place again)."""
        fresh = lambda unit_id, latest: unit_id not in known or latest > float(known[unit_id]["latest"])  # noqa: E731
        if self.kind == "slack":
            place_id = place_id or self.client.channel_id(place)
            jobs = {ts: (since, False) for ts in self.client.threads(place_id, since, now)}
            for x in known.values():   # a document that the key could not open before: try again
                channel, _, ts = x["id"].partition(":")[2].partition("/")
                if channel == place_id and any(d.get("retry") for d in x.get("docs") or []) and ts not in jobs:
                    jobs[ts] = (float(ts) - 1, True)

            def read(item):
                ts, (start, force) = item
                unit = self.client.unit(place_id, place, ts, start, self.notion, force, self.trello)
                return None if unit and force and any(d.retry for d in unit.docs) else unit
            units, problems = self._all(read, list(jobs.items()), "threads", tell)
        elif self.kind == "trello":
            from mush.apps import trello
            tell(0, 0, "board")
            board = self.client.board(spec["board"])
            units, problems = trello.units(self.client, board, place, since, spec.get("labels") or []), []
        else:
            from mush.apps import notion
            tell(0, 0, "pages")
            pages = self.client.everything(spec["meetings"]) if first else self.client.changed(spec["meetings"], since)
            todo = [p for p in pages if fresh(f"notion:{notion.bare(p['id'])}", notion.epoch(p["last_edited_time"]))]
            units, problems = self._pages(todo, place, first, {notion.bare(p["id"]) for p in pages}, tell)
        return [u for u in units if u.force or fresh(u.id, u.latest)], place_id, problems

    def _pages(self, todo: list[dict], place: str, first: bool, seen: set[str], tell) -> tuple[list[Unit], list[str]]:
        """Read these pages. The first read also follows the pages and databases inside them."""
        from mush.apps import notion
        units, problems = [], []
        while todo:
            below: list[tuple[str, str]] = []

            def read(page):
                unit, inside = self.client.unit(page, place)
                below.extend(inside)
                return unit
            found, bad = self._all(read, todo, "pages", tell)
            units, problems, todo = units + found, problems + bad, []
            for kind, here in below if first else []:
                if here in seen:
                    continue
                seen.add(here)
                try:
                    rows = self.client.post(f"databases/{here}/query") if kind == "child_database" else [self.client.get(f"pages/{here}")]
                    for page in rows:
                        if (notion.bare(page["id"]) not in seen or kind == "child_page") and not page.get("archived"):
                            seen.add(notion.bare(page["id"]))
                            todo.append(page)
                except AppError as error:   # for example a linked database that the key may not open
                    if "404" not in str(error) and "400" not in str(error):
                        problems.append(str(error))
        return units, problems

    @staticmethod
    def _all(read, items: list, unit: str, tell) -> tuple[list[Unit], list[str]]:
        done, units, problems = 0, [], []
        tell(0, len(items), unit)

        def safe(item):
            try:
                return read(item), ""
            except AppError as error:
                return None, str(error)
        with ThreadPoolExecutor(WORKERS) as pool:
            for found, problem in pool.map(safe, items):
                done += 1
                tell(done, len(items), unit)
                if problem:
                    problems.append(problem)
                elif found:
                    units.append(found)
        return units, problems
