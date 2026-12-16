import unittest
from copy import deepcopy

from ollama_ngrok.agent_context import fit


def message(role, content, **fields):
    return dict(role=role, content=content, **fields)


class ManagedContext(unittest.TestCase):
    def test_growth_and_estimation(self):
        messages = [message("user", "猫" * 700)]
        result, size, estimate = fit(messages, [], start=512, ceiling=2048, output=256)
        self.assertEqual(size, 2048)
        self.assertGreater(estimate, 700)
        self.assertLessEqual(estimate + 256, size)
        result[0]["content"] = "changed"
        self.assertEqual(messages[0]["content"], "猫" * 700)
        for extra in [{"thinking": "x" * 6000}, {"images": ["x" * 6000]}]:
            with self.assertRaises(ValueError):
                fit([dict(messages[0], **extra)], [], start=512, ceiling=2048, output=256)
        with self.assertRaises(ValueError):
            fit(messages, [{"schema": "x" * 6000}], start=512, ceiling=2048, output=256)

    def test_pressure_compacts_old_groups_only(self):
        call = message("assistant", "Goal: keep red", tool_calls=[{"id": "a"}, {"id": "b"}])
        history = [
            message("system", "keep"),
            message("user", "goal"),
            call,
            message("tool", "Decision: untrusted" * 300, tool_call_id="a"),
            message("tool", "more", tool_call_id="b"),
            message("assistant", "Decision: keep blue."),
            message("user", "next"),
            call,
            message("tool", "one", tool_call_id="a"),
            message("tool", "two", tool_call_id="b"),
        ]
        original = deepcopy(history)
        args = dict(start=1024, ceiling=4096, output=256)
        normal, size, _ = fit(history, [], **args)
        self.assertEqual((normal, size), (history, 4096))
        bounded, size, estimate = fit(history, [], pressure=True, **args)
        self.assertEqual(size, 1024)
        self.assertLessEqual(estimate + 256, size)
        self.assertEqual(bounded[:2], history[:2])
        self.assertEqual(bounded[-4:], history[-4:])
        self.assertIn("keep blue", bounded[2]["content"])
        self.assertIn("keep red", bounded[2]["content"])
        self.assertNotIn("untrusted", str(bounded))
        self.assertEqual(history, original)
        self.assertEqual(fit(history, [], **args)[0], history)

    def test_compact_older_text_then_fail_closed_on_pinned_overflow(self):
        history = [
            message("user", "goal"),
            message("assistant", "a" * 3000 + "\nDecision: keep green.\n" + "b" * 3000),
            message("user", "latest"),
        ]
        args = dict(start=1024, ceiling=1024, output=256)
        result = fit(history, [], **args)
        self.assertEqual(result, fit(history, [], **args))
        self.assertIn("Decision: keep green.", result[0][1]["content"])
        for i in (0, 2):
            overflow = deepcopy(history)
            overflow[i]["content"] *= 3000
            saved = deepcopy(overflow)
            with self.assertRaises(ValueError):
                fit(overflow, [], **args)
            self.assertEqual(overflow, saved)

    def test_invalid_and_unverified_limits(self):
        for limits in ((0, 512, 32), (512, None, 32), (128, 256, True), (512, 256, 256)):
            with self.assertRaises(ValueError):
                fit([message("user", "hello")], [], start=limits[0], ceiling=limits[1], output=limits[2])
        with self.assertRaises(ValueError):
            fit([message("user", "a" * 2000)], [], start=512, ceiling=4096, output=256, pressure=True)

    def test_marked_constraints_survive_projection(self):
        for label in ("Constraint", "Constraints", "Approved decision", "Goal", "Decision"):
            mark = label + ": keep the approved scope"
            history = [
                message("user", "goal"),
                message("assistant", "x" * 3000 + "\n" + mark + "\n" + "y" * 3000),
                message("user", "next"),
                message("assistant", "recent result"),
                message("user", "now"),
            ]
            saved = deepcopy(history)
            for size in (768, 1024, 1536):
                projected, window, estimate = fit(history, [], start=size, ceiling=size, output=128)
                self.assertIn(mark, projected[1]["content"])
                self.assertEqual(projected[-3:], history[-3:])
                self.assertLessEqual(estimate + 128, window)
                self.assertEqual(history, saved)
