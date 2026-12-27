"""Workspace-scoped local inspector. No launch, tool, model or permission changes in preview."""
from contextlib import closing
from itertools import islice
from pathlib import Path
import sqlite3
import tempfile

from mush import agents, graph, redact
from mush.flows import engine, inputs, nodes, prompts, runs, snapshots
from mush.intelligence import Blocked, policy, advice, ledger, resources
from mush.ui.storage_api import _workspace


def steps(ws):
    """Only saved agent steps are eligible. Never resolve a path from a preview request."""
    from mush.config import builtin_flows
    for name in dict.fromkeys((*builtin_flows(), *ws.config.data.get("flows", {}))):
        if Path(name).name != name or "/" in name or "\\" in name or ":" in name:
            continue
        try:
            graph_data = engine.load_graph(ws, name)
        except engine.FlowError:
            continue
        for node in graph_data["nodes"]:
            if node.get("agent"):
                upstream = sorted({source for value in inputs.mapping(node).values()
                                   for source in (value if isinstance(value, list) else [value])
                                   if source not in inputs.SOURCES})
                yield dict(flow=name, node=node["id"], role=node["agent"], jobs=node.get("jobs") or [],
                           upstream=upstream)


def preview(ws, args):
    options = {"context":True, "skills":True, "retrieval":True, **policy(ws.root)}
    options["context"] = True
    if args.get("legacy"):
        options["retrieval"] = False
    if args.get("control"):
        options["optional_skills"] = []
        options["no_optional"] = True
    agent = args.get("agent") or "offline"
    if not ws.config.models:
        ws.config.data["models"] = {"offline":{"api":"openai", "model":"offline"}}
    selected = None
    flow_name = args.get("flow", "")
    if flow_name:
        selected = next((x for x in steps(ws) if (x["flow"], x["node"]) == (flow_name, args.get("node"))), None)
        if not selected:
            raise Blocked("Choose a saved agent step")
    name = selected["role"] if selected else args["role"]
    diff = args.get("diff", "")
    if not isinstance(diff, str) or len(diff) > 64000:
        raise Blocked("Preview diff is limited to 64,000 characters")
    if name not in prompts.defaults(ws.config) or agent not in ws.config.models:
        raise Blocked("Select a configured role and model")
    if args.get("limit"):
        options.setdefault("models", {}).setdefault(agent, {})["limit"] = int(args["limit"])
    task = args["task"].strip()
    if not task or len(task) > 64000:
        raise Blocked("Provide a task of up to 64,000 characters")
    areas = args.get("areas") or []
    if set(areas) - set(ws.config.data.get("areas", {})):
        raise Blocked("Unknown area")
    node = {"id":"preview", "agent":name}
    definition = {"nodes":[{"id":"start", "start":True}, node, {"id":"end", "end":True}],
                  "edges":[{"from":"start", "to":"preview"}, {"from":"preview", "to":"end"}]}
    if selected:
        definition = engine.load_graph(ws, flow_name)
    supplied = args.get("upstream", {})
    if (not isinstance(supplied, dict) or set(supplied) - set(selected["upstream"] if selected else ())
            or any(not isinstance(value, str) or not value.strip() for value in supplied.values())
            or sum(map(len, supplied.values())) > 64000):
        raise Blocked("Use declared upstream steps and up to 64,000 characters of example output")
    missing = []
    def forbidden(*a, **kw):
        raise AssertionError("Preview never dispatches")
    with tempfile.TemporaryDirectory(prefix="mush-preview-") as d:
        folder = Path(d) / "preview"
        folder.mkdir()
        run = runs.Run(folder, dict(id="preview", handoff_sources=list(supplied), nodes={}, calls=[], seq=0, folder=str(ws.root), flow=flow_name or "plan", task=task, diff=diff,
                                    intelligence=options, preview=True, areas=areas, handoff_version=1, council=True))
        for key, value in supplied.items():
            run.complete(key, {"text":value})
        snapshots.create(ws, run, definition)
        frozen, definition = snapshots.load(ws, run)
        if selected:
            node = next(n for n in definition["nodes"] if n["id"] == selected["node"])
        flow = engine.Flow(engine.Runtime(frozen, forbidden, forbidden, forbidden, say=lambda _:None), run, definition, engine.Options())
        flow.node = node
        role = nodes.bind(flow, node) or name
        access = flow.access(agent)
        if flow.config.agents[name].get("tools") == "write" or role == "write":
            access = agents.Access.WRITE
            agents.check_access(flow.config, agent, access)
        if selected:
            original = flow.source

            def placeholder(value):
                resolved = flow.ran(value)
                if resolved == "user" or resolved in supplied or resolved == "diff" and diff:
                    return original(value)
                label = str(value)
                if label not in missing:
                    missing.append(label)
                return "[Unavailable in preview: " + label + "]"

            flow.source = placeholder
        prompt = flow.build(role, flow.base_sections(diff or None))
        job = None
        if node.get("jobs"):
            index = int(args.get("job", 0))
            if not 0 <= index < len(node["jobs"]):
                raise Blocked("Unknown job")
            ref = node["jobs"][index]
            if ref:
                job = flow.find_job(ref, prompt)
                prompt += f"\n\n## Your job\n\n{flow.job_text(job)}\n"
        prompt, staged = flow.render_inputs(prompt, access, role, {})
        if access is agents.Access.TEXT:
            prompt += ("\n## Actual access\n\nText only. You cannot open files or run commands. "
                       "Use the supplied evidence and mark anything else as unverified.\n")
        _, text, result = flow.plan_request(role, agent, prompt, access, staged=staged,
                                            pin=args.get("pin", []), exclude=args.get("exclude", []))
        if selected:
            from mush.intelligence import digest
            result.update(step=selected, job=job, missing=missing, examples=list(supplied),
                          delivery_mode="read-only file plus summary" if staged else "inline")
            result["snapshot"] = digest([result["snapshot"], selected, job, diff])
        from mush.intelligence.retrieval import named_paths
        provided = [row["id"].removeprefix("code:") for row in result["sources"]
                    if row["selected"] and row["id"].startswith("code:")]
        result["unmatched"] = [path for path in named_paths(task)
                               if not any(name == path or name.endswith("/"+path) for name in provided)]
        if args.get("show"):
            result["text"] = text
        from mush.intelligence import digest
        target = dict(result, node=node["id"], flow=flow_name or "plan",
                      gate_revision=digest([flow.config.data.get("gate"), flow.gate_text()]))
        result["models"] = advice.models(flow.config, role, access, list(islice(advice.records(ws, 30), 300)),
                                         result["advice"]["profile"], target, options)
        return result


VIEWS = {"Dependencies":["code", "api"], "Decisions":["rule", "decision", "fact"], "Impact":["code", "api", "task", "debt"],
         "Freshness":[], "Retrieval":[], "Failures":["issue", "debt", "run"], "Task lineage":["task", "run", "pr", "plan"],
         "Agent contribution":["run", "plan", "pr"]}


def impact(db, key, area, offset):
    """Breadth first, bounded fan-out, shortest recorded path and no expansion across a scope."""
    from collections import deque
    pending = deque([(key, [])])
    seen, matches, clipped = {key}, [], False
    while pending and len(matches) < 240:
        start, path = pending.popleft()
        edges = db.execute("""SELECT src,kind,dst FROM edge WHERE src=? OR dst=? LIMIT 33""",
                           (start, start)).fetchall()
        clipped |= len(edges) > 32
        for edge in edges[:32]:
            other = edge["dst"] if edge["src"] == start else edge["src"]
            if other in seen:
                continue
            seen.add(other)
            row = db.execute("""SELECT id,title,kind,area,path,state,why FROM node
                                WHERE id=? AND (?='' OR area=?)""", (other, area, area)).fetchone()
            if not row:
                continue
            links = [*path, dict(edge)]
            matches.append(dict(row, links=links))
            if len(links) < 3:
                pending.append((other, links))
            if len(matches) == 240:
                clipped = True
                break
    return dict(rows=matches[offset:offset+40], more=len(matches)>offset+40, truncated=clipped)


def neighborhood(ws, args):
    view = args.get("view", "Dependencies")
    kinds = VIEWS[view]
    key, offset = args.get("id", ""), max(0, min(1000000, int(args.get("offset", 0))))
    with closing(graph.refresh(ws)) as db:
        params, cond = [], []
        area = args.get("area") or ""
        if key and area and not db.execute("SELECT 1 FROM node WHERE id=? AND area=?", (key, area)).fetchone():
            raise Blocked("Select a node within this area")
        if view == "Impact" and key:
            item = db.execute("SELECT id,title,text,state,why,area,path FROM node WHERE id=?", (key,)).fetchone()
            if not item:
                raise Blocked("Source was removed")
            return dict(impact(db, key, area, offset), detail=dict(item))
        if not key and view in ("Retrieval", "Agent contribution", "Failures"):
            calls = list(islice(advice.records(ws, 50), 250))
            matches = []
            for call in calls:
                if view == "Failures" and not call.get("signature"):
                    continue
                if view == "Retrieval":
                    for item in call["sources"]:
                        matches.append(dict(id=item["id"], title=item["id"], path=call["run"], area=item["scope"],
                                            state=item["reason"], why=" · ".join(item["trace"]), kind=item["kind"], links=[]))
                else:
                    matches.append(dict(id="run:" + call["run"], title=call["role"]+" / " + call["model"], path=call["run"],
                                        area="", kind=call["node"], links=[], state=call["status"],
                                        why=call.get("category") or call.get("patch") or call["call"]))
            if calls:
                q = str(args.get("search", "")).casefold()
                matches = [r for r in matches if (not args.get("area") or args["area"] == r["area"])
                           and q in " ".join(str(v) for v in r.values()).casefold()]
                return dict(rows=matches[offset:offset + 40], more=len(matches) > offset + 40, detail={})
        if key:
            cond.append("n.id IN (SELECT dst FROM edge WHERE src=? UNION SELECT src FROM edge WHERE dst=?)")
            params += [key, key]
        elif kinds:
            cond.append("n.kind IN (" + ",".join("?" for _ in kinds)+")")
            params += kinds
        elif view == "Freshness":
            cond.append("n.state='check'")
        if args.get("area"):
            cond.append("n.area=?")
            params.append(args["area"])
        if args.get("search"):
            cond.append("""(instr(lower(n.title||' '||n.path),lower(?)) OR n.id IN
                         (SELECT file FROM symbol WHERE instr(lower(name),lower(?))))""")
            params += [args["search"][:160]]*2
        where = " WHERE " + " AND ".join(cond) if cond else ""
        rows = list(db.execute("SELECT n.id,n.title,n.kind,n.area,n.path,n.state,n.why FROM node n" + where +
                               " ORDER BY n.id LIMIT 41 OFFSET ?", [*params, offset]))
        out = []
        for item in rows[:40]:
            edges = list(db.execute("""SELECT kind,src,dst FROM edge WHERE (src=? AND dst=?) OR (src=? AND dst=?) LIMIT 3""",
                                    (key, item["id"], item["id"], key))) if key else []
            out.append({**dict(item), "links":[dict(e) for e in edges]})
        source = db.execute("SELECT id,title,text,state,why,area,path FROM node WHERE id=?", (key,)).fetchone()
        detail = dict(source) if source else {}
        if detail and policy(ws.root).get("retrieval"):
            if db.execute("SELECT 1 FROM provenance WHERE id=?", (key,)).fetchone() is None:
                return {"rows":out, "more":len(rows) > 40, "detail":detail}
            detail["rev"] = ledger.version(db, key)
            detail["decision"] = dict(db.execute("SELECT * FROM dispositions")).get(key, "")
            kind = db.execute("SELECT kind FROM node WHERE id=?", (key,)).fetchone()[0]
            if kind in ("fact", "decision", "lesson", "doc"):
                detail["next"] = sorted(ledger.STATES.get(detail["decision"], {"proposed"}))
            detail["ingested"] = db.execute("SELECT ingested FROM provenance WHERE id=?", (key,)).fetchone()[0]
        if detail:
            detail["evidence"] = [dict(r) for r in db.execute("""SELECT n.id,n.title,n.text,n.path,n.state
                   FROM edge e JOIN node n ON n.id=e.dst WHERE e.src=? AND e.kind='evidence' AND (?='' OR n.area=?) LIMIT 8""", (key, area, area))]
        return {"rows":out, "more":len(rows) > 40, "detail":detail}


def endpoint(path, action, args):
    try:
        ws = _workspace(path)
        opts = policy(ws.root)
        if action == "options":
            result = dict(models=list(ws.config.models) or ["offline"], roles=list(prompts.defaults(ws.config)),
                          areas=list(ws.config.data.get("areas", {})), views=list(VIEWS), steps=list(steps(ws)), enabled=bool(opts))
        elif action == "preview":
            result = preview(ws, args)
        elif action == "apply" and opts.get("context"):
            from mush.intelligence import overrides
            if args.get("legacy") or args.get("control") or args.get("limit") or args.get("diff") or args.get("upstream"):
                raise Blocked("Use the live model budget and retrieval settings before applying")
            overrides.enqueue(ws, args, preview(ws, args))
            result = {}
        elif action == "graph":
            result = neighborhood(ws, args)
        elif action == "decide" and opts.get("retrieval"):
            with closing(graph.refresh(ws)) as db:
                if not db.execute("SELECT 1 FROM node WHERE id=? AND kind IN ('fact','decision','lesson','doc')", (args["id"],)).fetchone():
                    raise Blocked("Use the existing policy or task review controls for this item")
                ledger.decide(ws, db, args["id"], args["rev"], args["previous"], args["state"], args["actor"], args["method"],
                              replacement=args.get("replacement", ""))
            result = {}
        elif action == "outcomes":
            rows = list(islice(advice.records(ws, 100), 500))
            result = {"skills":advice.dashboard(rows)[:100], "patterns":advice.patterns(rows)[:50], "count":len(rows)}
        elif action == "history":
            offset = min(1000, max(0, int(args.get("offset", 0))))
            rows = list(islice(advice.records(ws), offset, offset + 21))
            result = {"rows":rows[:20], "more":len(rows) > 20, "patterns":advice.patterns(rows[:20])}
        elif action == "resources":
            pause = args.get("pause")
            result = resources.status(ws.root, opts.get("resources", {}),
                                      pause if opts and type(pause) is bool else None,
                                      args.get("cancel") if opts else None)
        else:
            raise Blocked("Unknown or disabled action")
        return 200, {"ok":True, "data":redact.deep(result)}
    except (KeyError, TypeError, ValueError, AttributeError, sqlite3.Error, agents.AgentError, engine.Stop, engine.FlowError, OSError) as error:
        return 422, {"ok":False, "errors":[{"message":redact.text(str(error))[:400]}]}
