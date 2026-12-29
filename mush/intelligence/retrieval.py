"""Independent bounded lexical, code and optional local similarity searches."""
from collections import defaultdict
import math
import re
import time
import threading
from concurrent.futures import Future
import unicodedata

from mush import graph, recall

TERMS = (("resumed", "再開"), ("archive", "アーカイブ"), ("memory leak", "メモリリーク"), ("timeout", "タイムアウト"), ("encoding", "文字化け"),
         ("retry", "再試行"), ("throughput", "処理速度"), ("cache", "キャッシュ速度"), ("export", "文字化け"), ("retention", "保存期間"),
         ("authentication", "認証"), ("cache", "キャッシュ"), ("permission", "権限"), ("export", "エクスポート"))
GENERIC = {"policy", "applies", "rule", "rules", "handle", "still", "supposed", "inspect", "should", "which",
           "problem", "change", "file", "files", "code", "when", "please", "how", "what", "the", "for"}


def normalize(value):
    return unicodedata.normalize("NFKC", value).casefold()


def terms(text):
    return set(re.findall(r"\w{2,}", graph.words(normalize(text)))) - recall.STOP - GENERIC


# Only an explicit source path calls for this narrower vocabulary. A question about
# testing or CI without a path still needs the normal broad search.
PATH = re.compile(r"(?<![\w./:-])(?:[\w.-]+/)+[\w.-]+\.[a-zA-Z0-9]{1,12}(?![\w/])")
INCIDENTAL = set("""test tests testing run runs running check checks review read write plan task
    completed edit edits relevant investigate whether before after during earlier later newer latest work
    use existing coverage explain cite regression prove proves propose especially each change
    changes agent save state error fix support should updated update includes also into""".split())


def named_paths(text):
    paths = {}
    for m in PATH.finditer(text[:64000].replace("\\", "/")):
        path = m[0].removeprefix("./")
        if len(path) <= 512 and ".." not in path.split("/"):
            paths[path] = None
        if len(paths) == 32:
            break
    return list(paths)


def focus(query, paths):
    words = terms(PATH.sub(" ", query.replace("\\", "/"))) - INCIDENTAL
    words.update(normalize(path.split("/")[-1]) for path in paths)
    return words


def supports(words, body):
    text = normalize(body)
    tokens = terms(text)
    if any(word in text if "." in word else word in tokens for word in words):
        return True
    return bool({w[:6] for w in words if len(w) >= 6} & {t[:6] for t in tokens if len(t) >= 6})


def relevant(query, body):
    paths = named_paths(query)
    return supports(focus(query, paths), body) if paths else bool(terms(query) & terms(body))


def filter_memory(query, others, lessons, learned=()):
    paths = named_paths(query)
    words = focus(query, paths) if paths else terms(query)
    if paths:
        lessons = [x for x in lessons if x.id in learned or supports(words, x.text)]
    kept = []
    for row in others:
        body = str(row.get("summary")) + row.body
        if (supports(words, body) if paths else bool(words & terms(body))):
            kept.append(row)
    return kept, lessons


def exact_files(db, paths, areas, skip):
    """Match complete indexed identifiers only. Never open a user-supplied path."""
    if not paths:
        return []
    import json
    matches = db.execute("""WITH wanted AS (
          SELECT CAST(key AS INTEGER) AS pos, 'code:'||value AS id FROM json_each(?)
          UNION ALL
          SELECT CAST(q.key AS INTEGER), p.name||'/'||q.value FROM json_each(?) q
          CROSS JOIN part p WHERE p.name LIKE 'code:%'
        )
        SELECT n.id FROM wanted w JOIN node n ON n.id=w.id
        WHERE (n.area='' OR n.area IN (SELECT value FROM json_each(?)))
        AND n.state IN ('current','check') AND n.id NOT IN (SELECT value FROM json_each(?))
        GROUP BY n.id ORDER BY min(w.pos),n.id LIMIT 30""",
        (json.dumps(paths), json.dumps(paths), json.dumps(sorted(areas)), json.dumps(sorted(skip))))
    return [row[0][5:] for row in matches]


def families(query, files):
    query = query[:64000]
    words = normalize(query)
    groups = [("files", " ".join(files[:32]), 2.), ("errors", " ".join(re.findall(
        r"\b(?:[\w.]+(?:Error|Exception)|[A-Z][A-Z_-]*\d{2,}|[A-Z]+_[A-Z_]+)\b", query)[-24:]), 2.),
        ("symbols", " ".join(re.findall(r"\b(?:\w+_\w+|[a-z]+[A-Z]\w+|\w+\.\w+)\b", query)[-32:]), 1.8),
        ("acceptance", " ".join(s for s in query.splitlines() if re.search("must|accept|test|必須|条件", s, re.I))[:1500], 1.3),
        ("failure", " ".join(s for s in query.splitlines() if re.search("fail|exception|失敗", s, re.I))[-1500:], 1.3),
        ("intent", words, 1.), ("tail", " ".join(words.split()[-48:]) if len(words.split()) > 48 else "", 1.),
        ("aliases", " ".join(b for pair in TERMS for a, b in (pair, pair[::-1]) if a in words), .85)]
    seen = set()
    for name, text, weight in groups:
        key = frozenset(terms(text))
        if name == "files" and files or key and key not in seen:
            seen.add(key)
            yield name, text, weight


def fused(db, query, search, options, files, top, **kw):
    states = {}
    if db.execute("SELECT 1 FROM sqlite_temp_master WHERE name='dispositions'").fetchone():
        states = dict(db.execute("SELECT id,state FROM dispositions"))
        kw["skip"] = set(kw.get("skip") or ()) | {k for k, v in states.items() if v not in ("active", "check")}
    scores, hits, trace = defaultdict(float), {}, defaultdict(list)
    paths = named_paths(query)
    words = focus(query, paths) if paths else set()
    matched_paths = exact_files(db, paths, kw.get("areas") or (), kw.get("skip") or ())
    files = list(dict.fromkeys([*matched_paths, *files]))
    file_ids = {"code:" + f for f in files}
    if matched_paths:
        from mush.know import _hit
        for name in matched_paths[:30]:
            key = "code:" + name
            hits[key] = _hit(db.execute("SELECT * FROM node WHERE id=?", (key,)).fetchone())
            scores[key] = 2 / 61
            trace[key].append("exact requested path " + name)
    support = {}
    for family, text, weight in families(query, files):
        matches = terms(text)
        rows = search(db, text, files=files if family == "files" else [], top=30, scoped=True, **kw)
        for rank, h in enumerate(rows, 1):
            matched = sorted(matches & terms(" ".join([h.path, h.title, h.text, h.head, h.snippet])))
            direct = h.id in file_ids
            if words and not direct:
                if h.id not in support:
                    support[h.id] = supports(words, " ".join([h.path, h.title, h.text, h.head, h.snippet]))
                if not support[h.id]:
                    continue
            if not (direct or matched or (family == "files" and h.score >= rows[0].score * .2)):
                continue
            hits.setdefault(h.id, h)
            scores[h.id] += weight / (60 + rank)
            trace[h.id].append(f"{family} #{rank} " + " ".join(matched[:6]))
    if options.get("semantic") and _adapter:
        try:
            for rank, (h, sim) in enumerate(similar(db, query, kw), 1):
                hits.setdefault(h.id, h)
                scores[h.id] += sim / (60 + rank)
                trace[h.id].append(f"local similarity #{rank} {sim:.2f}")
        except Exception:
            pass  # Optional accelerator. Lexical results remain independently usable.
    from mush.know import PAST, history
    for h in hits.values():
        if states.get(h.id) == "check":
            h.state, h.why_state = "check", "Reconfirm this revision"
        h.score = scores[h.id] * (1.15 if h.kind in ("decision", "rule", "fact") else 1) * (.65 if h.state == "check" else 1) * (PAST if not kw.get("old") and history(h) else 1)
        h.why = trace[h.id] + h.why
    return sorted(hits.values(), key=lambda h: (-h.score, h.id))[:top]


_adapter = None
_worker = threading.BoundedSemaphore(1)


def _encode(adapter, text, deadline):
    """One bounded background encoder. A stuck adapter cannot accumulate queued work."""
    if time.monotonic() >= deadline or not _worker.acquire(blocking=False):
        raise TimeoutError("Local encoder unavailable")
    result = Future()

    def run():
        try:
            from itertools import islice
            values = list(islice(adapter.encode(text, deadline=deadline), 4097))
            if not 0 < len(values) <= 4096 or not all(math.isfinite(v) for v in values):
                raise ValueError("Invalid local vector")
        except Exception as error:
            _worker.release()
            result.set_exception(error)
        else:
            _worker.release()
            result.set_result(values)
    try:
        threading.Thread(target=run, name="mush-encoder", daemon=True).start()
    except Exception:
        _worker.release()
        raise
    return result.result(timeout=max(0, deadline - time.monotonic()))


def register_local(adapter):
    """Host-injected offline adapter. No provider or executable is selected by workspace data."""
    global _adapter
    _adapter = adapter


def similar(db, query, kw):
    import json
    from mush.know import _hit
    deadline = time.monotonic() + .08
    adapter = _adapter
    vector = _encode(adapter, query[:2048], deadline)
    if not 0 < len(vector) <= 4096:
        return []
    choices = []
    areas = json.dumps(sorted(kw.get("areas") or ()))
    skip = json.dumps(sorted(kw.get("skip") or ()))
    for r in db.execute("""SELECT n.*,v.data FROM vector v JOIN provenance p ON p.id=v.id AND p.rev=v.rev
                           JOIN node n ON n.id=v.id WHERE v.model=? AND n.state='current'
                           AND (coalesce(n.area,'')='' OR n.area IN (SELECT value FROM json_each(?)))
                           AND n.id NOT IN (SELECT value FROM json_each(?))
                           ORDER BY v.id LIMIT 2048""", (adapter.revision, areas, skip)):
        if time.monotonic() > deadline:
            break
        if r["id"] in (kw.get("skip") or ()) or r["area"] and r["area"] not in (kw.get("areas") or ()):
            continue
        other = json.loads(r["data"])
        norm = math.hypot(*vector) * math.hypot(*other)
        if norm and len(other) == len(vector):
            score = sum(a * b for a, b in zip(vector, other)) / norm
            if .75 <= score <= 1.000001:
                choices.append((_hit(r), score))
    return sorted(choices, key=lambda pair: (-pair[1], pair[0].id))[:30]


def index_pending(db, maximum=16, seconds=.5):
    """Explicit local incremental indexing. The caller owns adapter startup and shutdown."""
    if not _adapter:
        return 0
    from .ledger import store_vector
    until = time.monotonic()+seconds
    adapter = _adapter
    model = adapter.revision
    rows = db.execute("""SELECT p.id,p.rev,n.title,n.text FROM provenance p JOIN node n ON p.id=n.id
             LEFT JOIN vector v ON v.id=p.id AND v.rev=p.rev AND v.model=?
             LEFT JOIN dispositions d ON d.id=p.id
             WHERE n.state='current' AND v.id IS NULL AND coalesce(d.state,'active')='active' ORDER BY p.id LIMIT ?""", (model, min(128, max(0, maximum)))).fetchall()
    written = 0
    for r in rows:
        if time.monotonic() >= until:
            break
        try:
            vector = _encode(adapter, (r["title"]+"\n" + r["text"])[:16000], until)
        except Exception:
            break
        if time.monotonic() >= until:
            break
        store_vector(db, r["id"], r["rev"], model, vector)
        written += 1
    return written
