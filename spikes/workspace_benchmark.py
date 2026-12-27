"""Run from the checkout root with 'uv run python spikes/workspace_benchmark.py'.

All fixtures are local and disposable. Times are medians of five calls after
warmup, except for the full rebuild (one timed call). The peak is measured
on a separate call with tracemalloc and covers Python allocations, not RSS.
Use the same interpreter and machine to compare two checkouts.
"""

import json
import lzma
import statistics
import sys
import tempfile
import time
import tracemalloc
from contextlib import closing
from pathlib import Path

sys.path[:0] = [str(Path.cwd()), str(Path.cwd() / "tests")]

from helpers_graph import note, project, write  # noqa: E402
from mush import graph, know, recall  # noqa: E402
from mush.flows import runs  # noqa: E402
from mush.ui import activity, knowledge_api, tasks_api  # noqa: E402


def measure(label, operation, repeats=5):
    if repeats > 1:
        operation()
    elapsed = []
    for _ in range(repeats):
        start = time.perf_counter()
        operation()
        elapsed.append(1000 * (time.perf_counter() - start))
    tracemalloc.start()
    try:
        operation()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print(f"{label:24} {statistics.median(elapsed):9.2f} ms   {peak / 2**20:8.3f} MiB")


def knowledge(root):
    ws = project(root, {
        f"src/unit{i}.py": f"# {i}" + "-" * 12000 + "\n" +
        "".join(f"def queue_{i}_{j}(arg): return arg\n" for j in range(6))
        for i in range(1200)
    })

    def change_note():
        write(root, {"memory/foo.md": note("decision", f"Queue maintenance {time.time_ns()}")})
        graph.refresh(ws).close()

    measure("Full rebuild", lambda: graph.rebuild(ws), repeats=1)
    measure("Edit one note", change_note)
    measure("Graph payload", lambda: knowledge_api.whole(root / "mush.toml"))
    with closing(graph.connect(ws)) as db:
        measure("Common query", lambda: know.find(db, "queue"))
    log = root / recall.USE_LOG
    log.parent.mkdir(exist_ok=True)
    entry = dict(run="r", node="write", when="2026-12-05", ids=["memory/foo.md", "napkin:1"])
    log.write_text((json.dumps(entry) + "\n") * 50000, encoding="utf-8")
    measure("Knowledge report", lambda: knowledge_api.report(root / "mush.toml"))


def history(root):
    ws = project(root, {})
    for i in range(180):
        folder = ws.state / "runs" / str(i)
        folder.mkdir(parents=True)
        data = dict(id=str(i), flow="plan", status="done", task="build a queue",
                    nodes={"n": {"result": {"text": "word " * 30000}}})
        (folder / runs.PACKED).write_bytes(lzma.compress(json.dumps(data).encode(), preset=1))
    measure("Task report", lambda: tasks_api.report(root / "mush.toml"))

    def pack():
        (folder / "state.json").write_text(json.dumps(data), encoding="utf-8")
        runs.pack(folder, 0)

    measure("Pack one run", pack)


def polling(root):
    folder = root / ".mush/runs/r"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps(dict(id="r", status="done")), encoding="utf-8")
    with (folder / "steps.jsonl").open("w", encoding="utf-8") as log:
        for i in range(5000):
            log.write(json.dumps(dict(n=i*2+1, kind="tool", call="p", id=str(i), title="read")) + "\n")
            log.write(json.dumps(dict(n=i*2+2, kind="output", call="p", id=str(i), output="x" * 600)) + "\n")
    last = activity.run_steps(root, "r")[1]["last"]

    def poll():
        return activity.run_steps(root, "r", since=last)[1]

    measure("Idle activity poll", poll)
    print(f"Idle response size: {len(json.dumps(poll()).encode())} bytes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        knowledge(Path(temp) / "knowledge")
        history(Path(temp) / "history")
        polling(Path(temp) / "activity")
