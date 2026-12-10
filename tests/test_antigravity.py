import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_watch import antigravity
from ai_watch.cli import collect
from ai_watch.common import Profile, UsageError
from ai_watch.render import render


def response(buckets):
    return {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": buckets},
        {"name": "Claude and GPT models", "buckets": [
            {"window": "5h", "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"}
        ]},
    ]}}}


class AntigravityTests(unittest.TestCase):
    profile = Profile("antigravity", "personal", Path("/example/.gemini/antigravity-cli"))

    def test_collect_active_subscription(self):
        data = response([{"window": "weekly", "remaining_fraction": 0.75,
                          "reset_time": "2026-01-01T00:00:00Z"},
                         {"window": "5h", "remaining_fraction": 0}])
        data["response"] = "private command output"
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(data).encode())
        with patch("ai_watch.antigravity.subprocess.run", return_value=completed) as run:
            account, = collect([self.profile], timeout=3)
        self.assertEqual(run.call_args.args, (["agy", "usage", "--json"],))
        self.assertEqual(run.call_args.kwargs["timeout"], 3)
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(account["provider"], "antigravity")
        self.assertEqual(account["name"], "personal")
        self.assertEqual(account["windows"], [
            {"name": "Gemini Models (weekly)", "used_percent": 25, "resets_at": 1767225600},
            {"name": "Gemini Models (5h)", "used_percent": 100, "resets_at": None},
            {"name": "Claude and GPT models (5h)", "used_percent": 0, "resets_at": None},
        ])
        self.assertIn("fetched_at", account)
        self.assertNotIn("private", json.dumps(account))

    def test_amount_without_a_total(self):
        data = response([{"name": "Requests Remaining", "remaining_amount": 0,
                          "reset_time": "2026-01-01T00:00:00Z"}])
        result = antigravity.parse_limits(data)
        self.assertEqual(result["notes"], ["Gemini Models (Requests): 0 remaining (resets 2026-01-01T00:00:00Z)"])
        self.assertEqual(len(result["windows"]), 1)

    def test_configured_plan_reaches_report_and_dashboard(self):
        profile = Profile("antigravity", "personal", self.profile.home, plan="Google AI Ultra")
        with patch("ai_watch.antigravity.fetch", return_value=antigravity.parse_limits(response([]))):
            account, = collect([profile], timeout=3)
        self.assertEqual(account["plan"], "Google AI Ultra")
        self.assertIn("Google AI Ultra", render({"generated_at": 0, "accounts": [account]}))

    def test_bad_data_never_means_zero_usage(self):
        cases = [None, {"status": "ERROR"}, {"status": "SUCCESS", "command": {}},
                 {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": []}}}]
        for fields in ({}, {"remaining_fraction": True}, {"remaining_fraction": 2},
                       {"remaining_fraction": -1}, {"remaining_fraction": "1"},
                       {"remaining_fraction": float("nan")}, {"remaining_amount": -2},
                       {"remaining_fraction": 1, "reset_time": "2026-01-01"}):
            cases.append(response([dict(fields, window="weekly")]))
        for case in cases:
            with self.subTest(case=case), self.assertRaises(UsageError):
                antigravity.parse_limits(case)

    def test_cli_failures_are_sanitized(self):
        cases = [(FileNotFoundError("private"), "put agy on PATH"),
                 (subprocess.TimeoutExpired("private", 5), "timed out"),
                 (subprocess.CalledProcessError(1, "private", stderr=b"private"), "check your Google login")]
        for error, message in cases:
            with self.subTest(error=error), patch("ai_watch.antigravity.subprocess.run", side_effect=error):
                result = antigravity.fetch(self.profile)
                self.assertIn(message, result["error"])
                self.assertNotIn("private", str(result))
        bad = subprocess.CompletedProcess([], 0, stdout=b"private")
        with patch("ai_watch.antigravity.subprocess.run", return_value=bad):
            self.assertEqual(antigravity.fetch(self.profile), {"error": "Antigravity CLI returned invalid JSON"})
