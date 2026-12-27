"""Run with uv run python spikes/call_observer_benchmark.py. Synthetic calls only, no Docker or provider."""

import json
import os
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from mush import agents, observe, sandbox
from mush.config import Config
from mush.flows import prompts


def bench(folder, enabled):
    config = Config(folder / "mush.toml", {"models": {"a": {"api": "openai", "model": "test"}}})
    sections = [("Task", "Check this input. " * 1200), ("Diff", "テスト\n" * 400)]
    samples = []
    total = []
    recorder = observe.Recorder(folder, "bench", "plan") if enabled else None

    def dispatch(call, eng):
        samples.append((time.perf_counter() - start) * 1000)
        return sandbox.Result(0, '{"choices":[{"message":{"content":"ok"}}]}', "", 0, False)

    with patch.dict(os.environ, MUSH_OBSERVE_CALLS="1" if enabled else "0"), \
         patch.object(sandbox, "network_for", return_value=sandbox.Network([], [], "http://localhost", {})), \
         patch.object(sandbox, "run", new=dispatch):
        for i in range(101):
            start = time.perf_counter()
            prompt = prompts.build("draft", sections, config=config, observer=recorder)
            obs = recorder.start(str(i), "draft", "draft", "a", 1, None, prompt) if recorder else None
            request = agents.Request(prompt, access=agents.Access.TEXT, observation=obs)
            assert agents.call(config, None, "", "a", request).ok
            total.append((time.perf_counter() - start) * 1000)
    files = list(folder.glob("*.json"))
    assert len(files) == (101 if enabled else 0)
    if enabled:
        assert all(json.loads(f.read_bytes())["outcome"] == "ok" for f in files)
    return samples, total


def main():
    # Alternate the order. Cold here means the first call of a fresh recorder and directory.
    with tempfile.TemporaryDirectory() as temp:
        results = {(flag, i): bench(Path(temp) / f"{i}-{flag}", flag)
                   for i in range(4) for flag in ((False, True) if i % 2 == 0 else (True, False))}
    for index, name in enumerate(("Until dispatch", "Through completion")):
        for flag in (False, True):
            groups = [results[flag, i][index] for i in range(4)]
            cold = statistics.median(g[0] for g in groups)
            warm = [x for g in groups for x in g[1:]]
            p95 = statistics.quantiles(warm, n=100, method="inclusive")[94]
            print(f"{name:20} observer={str(flag):5}  cold median {cold:.3f} ms  "
                  f"warm median {statistics.median(warm):.3f} ms  warm p95 {p95:.3f} ms")


if __name__ == "__main__":
    main()
