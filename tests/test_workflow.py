"""Unit tests for bolokoni's workflow engine: no desktop, no permissions.

Run with:  python3 tests/test_workflow.py
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bolokoni_mcp.workflow import SequenceEngine, StepResult, _element_present


class FakeExecutor:
    """Returns canned responses for tool calls."""

    def __init__(self, responses=None, fail_on=None):
        self.responses = responses or {}
        self.fail_on = fail_on or set()
        self.calls = []

    def __call__(self, name, args):
        self.calls.append((name, args))
        if name in self.fail_on:
            raise RuntimeError(f"simulated failure for {name}")
        resp = self.responses.get(name, {"type": "text", "text": "ok"})
        return resp if isinstance(resp, list) else [resp]


def find_elements_response(found=True):
    """A find_elements result, as bolokoni returns it (list of content blocks)."""
    text = "button \"Download\" at (100,200)" if found else "No matching element."
    return [{"type": "text", "text": text}]


class TestElementPresent(unittest.TestCase):
    def test_element_found(self):
        exec_ = FakeExecutor(responses={"find_elements": find_elements_response(True)})
        self.assertTrue(_element_present(exec_, {"name": "Download"}, 5))

    def test_element_not_found(self):
        exec_ = FakeExecutor(responses={"find_elements": find_elements_response(False)})
        self.assertFalse(_element_present(exec_, {"name": "Download"}, 1))

    def test_empty_query_any_text_matches(self):
        exec_ = FakeExecutor(
            responses={"find_elements": [{"type": "text", "text": "some UI"}]}
        )
        self.assertTrue(_element_present(exec_, {}, 1))


class TestSequenceEngine(unittest.TestCase):
    def test_basic_sequence(self):
        exec_ = FakeExecutor(
            responses={
                "click": [{"type": "text", "text": "clicked"}],
                "type_text": [{"type": "text", "text": "typed"}],
            }
        )
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"x": 10, "y": 20}},
            {"action": "type_text", "args": {"text": "hello"}},
        ])
        self.assertEqual(len(eng.results), 2)
        self.assertTrue(all(r.ok for r in eng.results))
        self.assertEqual(exec_.calls[0], ("click", {"x": 10, "y": 20}))

    def test_wait_for_element(self):
        exec_ = FakeExecutor(
            responses={"find_elements": find_elements_response(True), "click": [{"type": "text", "text": "ok"}]}
        )
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"name": "Download"},
             "wait_for": {"name": "Download", "role": "button", "timeout": 5}},
        ])
        self.assertTrue(eng.results[0].ok)
        # find_elements was called (polling) before click
        self.assertTrue(any(c[0] == "find_elements" for c in exec_.calls))

    def test_wait_for_missing_stops(self):
        exec_ = FakeExecutor(
            responses={"find_elements": find_elements_response(False), "click": [{"type": "text", "text": "ok"}]}
        )
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"name": "Ghost"},
             "wait_for": {"name": "Ghost", "timeout": 1}},
        ])
        self.assertFalse(eng.results[0].ok)
        self.assertIn("not found", eng.results[0].error)

    def test_if_element_skips(self):
        exec_ = FakeExecutor(
            responses={"find_elements": find_elements_response(False), "click": [{"type": "text", "text": "ok"}]}
        )
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"name": "Missing"},
             "if_element": {"name": "Missing"}},
        ])
        self.assertTrue(eng.results[0].skipped)
        # click was never attempted
        self.assertFalse(any(c[0] == "click" for c in exec_.calls))

    def test_if_element_executes(self):
        exec_ = FakeExecutor(
            responses={"find_elements": find_elements_response(True), "click": [{"type": "text", "text": "ok"}]}
        )
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"name": "Present"},
             "if_element": {"name": "Present"}},
        ])
        self.assertTrue(eng.results[0].ok)

    def test_on_error_continue(self):
        exec_ = FakeExecutor(
            fail_on={"click"},
            responses={"type_text": [{"type": "text", "text": "ok"}]},
        )
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"x": 1}, "on_error": "continue"},
            {"action": "type_text", "args": {"text": "hi"}},
        ])
        self.assertEqual(len(eng.results), 2)
        self.assertFalse(eng.results[0].ok)
        self.assertTrue(eng.results[1].ok)

    def test_on_error_stop(self):
        exec_ = FakeExecutor(fail_on={"click"}, responses={"type_text": [{"type": "text", "text": "ok"}]})
        eng = SequenceEngine(exec_)
        eng.run([
            {"action": "click", "args": {"x": 1}, "on_error": "stop"},
            {"action": "type_text", "args": {"text": "hi"}},
        ])
        self.assertEqual(len(eng.results), 1)
        self.assertFalse(eng.results[0].ok)

    def test_repeat(self):
        exec_ = FakeExecutor(responses={"click": [{"type": "text", "text": "ok"}]})
        eng = SequenceEngine(exec_)
        eng.run([{"action": "click", "args": {"x": 1}, "repeat": 3}])
        self.assertEqual(len(eng.results), 3)
        self.assertTrue(all(r.ok for r in eng.results))

    def test_missing_action(self):
        eng = SequenceEngine(FakeExecutor())
        eng.run([{"args": {"x": 1}}])
        self.assertEqual(len(eng.results), 1)
        self.assertFalse(eng.results[0].ok)
        self.assertIn("missing 'action'", eng.results[0].error)

    def test_summary(self):
        exec_ = FakeExecutor(responses={"click": [{"type": "text", "text": "ok"}]})
        eng = SequenceEngine(exec_)
        eng.run([{"action": "click", "args": {"x": 1}}])
        self.assertIn("[ok] click", eng.summary())


if __name__ == "__main__":
    unittest.main()
