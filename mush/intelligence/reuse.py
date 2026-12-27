"""Bounded per-run reuse. No model session, account or independent review crosses a boundary."""
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import replace
from threading import Lock

from mush import agents
from . import digest


class Cache:
    def __init__(self, maximum=16):
        self.maximum = maximum
        self.lock = Lock()
        self.cache = OrderedDict()

    def obtain(self, key, compute, keep):
        with self.lock:
            prior = self.cache.get(key)
            if prior:
                self.cache.move_to_end(key)
            else:
                job = self.cache[key] = Future()
                while len(self.cache) > self.maximum:
                    self.cache.popitem(last=False)
        if prior:
            return prior.result(), True
        try:
            value = compute()
            job.set_result(value)
            return value, False
        except BaseException as error:
            job.set_exception(error)
            raise
        finally:
            with self.lock:
                if self.cache.get(key) is job and (job.exception() or not keep(job.result())):
                    self.cache.pop(key)


def dispatch(flow, agent, request, report, invocation):
    def run():
        return flow.rt.call(agent, request), invocation

    if not (flow.policy.get("deduplicate") and report.get("role") == "investigate" and
            request.access in (agents.Access.READ, agents.Access.TEXT) and not request.session and
            not flow.council and report.get("attempt") == 1 and report.get("snapshot")):
        return run()[0]
    tree = agents.snapshot(request.trail) if request.trail else {}
    if request.trail and not tree:
        return run()[0]
    key = digest([report["snapshot"], agent, tree, request.handoffs, request.tool_cap, request.timeout])
    def eligible(pair):
        reply, _ = pair
        return (reply.ok and not reply.diff and not reply.session and len(reply.text.encode()) <= 65536
                and (not request.trail or agents.snapshot(request.trail) == tree))
    (reply, original), reused = flow.reads.obtain(key, run, eligible)
    if not reused:
        return reply
    if not eligible((reply, original)):
        return run()[0]
    report["reused"] = original
    return replace(reply, tokens=None, tool_calls=0, seconds=0, activity=[], limits=None, proxy_log=[])
