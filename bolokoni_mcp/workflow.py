"""Workflow engine for bolokoni: execute sequences of desktop actions with
intelligence between steps.

A *sequence* is a JSON list of steps.  Each step is a dict:

    {
        "action": "click_element",      # bolokoni tool name (required)
        "args": {"name": "Download"},   # tool arguments (optional)
        "wait_for": {"name": "Download", "role": "button", "timeout": 15},
                                        # wait for an element before acting
        "if_element": {"name": "Confirm", "role": "button"},
                                        # skip step if element not present
        "repeat": 3,                    # repeat the step N times
        "pause": 0.5,                   # seconds to wait after the step
        "screenshot_after": true,       # take a screenshot after the step
        "on_error": "stop" | "continue" # default: stop
    }

The engine is platform-agnostic: it receives an ``executor`` callable that
invokes a bolokoni tool by name with arguments and returns its result.  No
desktop access happens here, so the engine can be unit-tested on any machine.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

Executor = Callable[[str, Dict[str, Any]], Any]


@dataclass
class StepResult:
    """Outcome of executing one step."""
    index: int
    action: str
    ok: bool
    output: Any = None
    error: Optional[str] = None
    skipped: bool = False


class SequenceError(Exception):
    """Raised when a sequence fails and on_error == 'stop'."""


def _element_present(executor: Executor, spec: Dict[str, Any], timeout: float) -> bool:
    """Wait (polling) for an element to appear, return True if found."""
    name = spec.get("name") or ""
    role = spec.get("role") or ""
    app = spec.get("app") or ""
    end = time.time() + max(1.0, min(60.0, float(timeout)))
    last_err = None
    while time.time() < end:
        try:
            out = executor("find_elements", {"name": name, "role": role, "app": app})
        except Exception as e:  # tool not available or call failed
            last_err = str(e)
            time.sleep(0.5)
            continue
        texts = []
        for c in out if isinstance(out, list) else []:
            if isinstance(c, dict) and c.get("type") == "text":
                texts.append(c.get("text", ""))
        haystack = "\n".join(texts)
        if name and name.lower() in haystack.lower():
            return True
        if not name and haystack.strip():
            return True
        time.sleep(0.5)
    return False


class SequenceEngine:
    """Execute a list of steps with an executor callable."""

    def __init__(self, executor: Executor):
        self.executor = executor
        self.results: List[StepResult] = []

    def run(self, sequence: List[Dict[str, Any]]) -> List[StepResult]:
        self.results = []
        stop = False
        for i, raw in enumerate(sequence):
            if stop:
                break
            step = dict(raw)
            action = step.get("action")
            if not action:
                self.results.append(StepResult(i, "", False, error="missing 'action'"))
                break

            # --- conditional: skip if element not present -------------------
            if spec := step.get("if_element"):
                present = _element_present(
                    self.executor, spec, float(step.get("if_timeout", 5))
                )
                if not present:
                    self.results.append(StepResult(i, action, True, skipped=True))
                    continue

            # --- wait for element before acting -----------------------------
            if wf := step.get("wait_for"):
                ok = _element_present(
                    self.executor, wf, float(wf.get("timeout", 15))
                )
                if not ok:
                    name = wf.get("name") or wf.get("window") or "element"
                    err = f"element not found: {name}"
                    self.results.append(StepResult(i, action, False, error=err))
                    if step.get("on_error", "stop") == "stop":
                        stop = True
                        break
                    continue

            # --- repeat ------------------------------------------------------
            repeat = max(1, min(int(step.get("repeat", 1)), 100))
            args = step.get("args") or {}
            last: Any = None
            for r in range(repeat):
                try:
                    last = self.executor(action, args)
                except Exception as e:  # noqa: BLE001
                    err = str(e)
                    self.results.append(StepResult(i, action, False, error=err))
                    if step.get("on_error", "stop") == "stop":
                        stop = True
                        break
                else:
                    self.results.append(StepResult(i, action, True, output=last))
                if r < repeat - 1:
                    time.sleep(float(step.get("repeat_pause", 0.3)))
            if stop:
                break

            # --- post-step pause --------------------------------------------
            pause = float(step.get("pause", 0.0))
            if pause:
                time.sleep(max(0.0, min(pause, 30.0)))

            # --- post-step screenshot ---------------------------------------
            if step.get("screenshot_after"):
                try:
                    last = self.executor("screenshot", {})
                except Exception as e:  # noqa: BLE001
                    pass  # screenshot failure must not break the sequence

        return self.results

    def summary(self) -> str:
        lines = []
        for r in self.results:
            if r.skipped:
                lines.append(f"{r.index}. [skipped] {r.action}")
            elif r.ok:
                lines.append(f"{r.index}. [ok] {r.action}")
            else:
                lines.append(f"{r.index}. [fail] {r.action}: {r.error}")
        return "\n".join(lines) or "(no steps executed)"
