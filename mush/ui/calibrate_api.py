"""The Calibration page (plans/core.md, E): the proposals that wait, the changes and their effect.

| Request | What it does |
|---|---|
| GET /api/calibration | the proposals, the changes, the findings of the detectors now |
| POST /api/calibration/run {script} | detect and propose (one model call unless script) |
| POST /api/calibration/decide {id, yes, reason, means} | the person's yes or no; a yes applies the edit |
| POST /api/calibration/undo {id} | put back the old value or text of an applied change |
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mush import calibrate, detect


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": "calibration", "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    return 200, {"ok": True, **calibrate.state(ws), "findings": [f.as_dict() for f in detect.findings(ws)],
                 "model": bool(calibrate.real_call(ws))}


def act(path: Path, action: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    try:
        if action == "run":
            call = None if payload.get("script") else calibrate.real_call(ws)
            new, _ = calibrate.run(ws, call)
            status, body = report(path)
            return status, {**body, "new": len(new)}
        if action == "decide":
            record = calibrate.decide(ws, str(payload.get("id") or ""), payload.get("yes") is True,
                                      str(payload.get("reason") or ""), str(payload.get("means") or ""))
            status, body = report(path)
            return status, {**body, "record": {k: v for k, v in record.items() if k != "undo"}}
        if action == "undo":
            calibrate.undo(ws, str(payload.get("id") or ""))
            return report(path)
    except calibrate.CalibrationError as error:
        return 422, _err(str(error))
    return 404, _err(f"no action '{action}'")
