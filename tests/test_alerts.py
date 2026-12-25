import contextlib
import io
import json
import os
import smtplib
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import alerts.__main__ as app
from alerts import gwp
from alerts.mail import DailyLimitReached
from alerts.store import Store
from tests.test_requests import message

ME = "bot@example.com"


def outage(code="GWP-REQ-1", day=24, street="კოსტავას"):
    return {
        "code": code,
        "district": "ვაკე",
        "address": "X ქ.",
        "emailText": f"12/{day}/2026 22:00 დან 12/{day + 1}/2026 09:00 საათამდე შეუწყდება: {street} N1.",
    }


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class FixedClock:
    @staticmethod
    def now(tz):
        return datetime(2026, 12, 24, 12, tzinfo=tz)


class FakeInbox:
    def __init__(self, *messages):
        self.messages = [("INBOX", str(i).encode(), m) for i, m in enumerate(messages)]
        self.read = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def unread(self):
        return self.messages

    def mark_read(self, messages):
        self.read += messages


class FakeOutbox:
    def __init__(self, fail=None):
        self.sent = []
        self.fail = fail or {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def send(self, to, subject, body):
        if to in self.fail:
            raise self.fail[to]
        self.sent.append((to, subject, body))


class WithRemoteState(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        git("init", "-q", "--bare", "-b", "alerts-state", "remote.git", cwd=root)
        git("clone", "-q", "remote.git", "state", cwd=root)
        self.root, self.state = root, root / "state"
        git("checkout", "-q", "-B", "alerts-state", cwd=self.state)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("core.autocrlf", "false")):
            git("config", key, value, cwd=self.state)
        for name in ("subscribers.json", "sent.json"):
            (self.state / name).write_text("{}\n")
        git("add", "-A", cwd=self.state)
        git("commit", "-qm", "x", cwd=self.state)
        git("push", "-qu", "origin", "alerts-state", cwd=self.state)

    def pushed(self, name):
        out = subprocess.run(["git", "show", f"alerts-state:{name}"], cwd=self.root / "remote.git", capture_output=True, check=True)
        return json.loads(out.stdout)

    def run_app(self, inbox, outbox, outages):
        env = {"ALERTS_EMAIL": ME, "ALERTS_APP_PASSWORD": "ab cd", "STATE_DIR": str(self.state)}
        self.log = io.StringIO()
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(app, "datetime", FixedClock),
            mock.patch.object(app, "Inbox", lambda *_: inbox),
            mock.patch.object(app, "Outbox", lambda *_: outbox),
            mock.patch.object(app, "fetch_outages", lambda city: (outages if city == 1 else [], [])),
            contextlib.redirect_stdout(self.log),
        ):
            return app.main()


class EndToEndTest(WithRemoteState):
    def test_sign_up_alert_repeat_and_stop(self):
        outbox = FakeOutbox()
        sign_up = FakeInbox(message("GWP alerts | თბილისი | კოსტავა"), message("spam"))
        self.assertEqual(self.run_app(sign_up, outbox, [outage()]), 0)
        self.assertEqual([s[:10] for _, s, _ in outbox.sent], ["[GWP] გამო", "კოსტავა: წ"])
        self.assertEqual(len(sign_up.read), 2)
        self.assertIn("nino@example.com", self.pushed("subscribers.json"))

        self.run_app(FakeInbox(), outbox, [outage(), outage()])
        self.assertEqual(len(outbox.sent), 2, "the same outage must not alert twice")
        self.run_app(FakeInbox(), outbox, [outage(day=26), outage("GWP-REQ-2")])
        self.assertEqual(len(outbox.sent), 4, "a changed time and a new outage must alert")

        self.run_app(FakeInbox(message("Re: x", "stop")), outbox, [outage("GWP-REQ-3")])
        self.assertEqual(len(outbox.sent), 5, "only the goodbye is sent")
        self.assertEqual(self.pushed("subscribers.json"), {})
        history = subprocess.run(["git", "log", "-p", "alerts-state"], cwd=self.root / "remote.git", capture_output=True).stdout
        self.assertNotIn(b"nino", history)

    def test_people_already_told_hear_about_delays(self):
        def delayed(hour):
            text = f"აღდგენის დრო გადაიწია 25/12/2026 {hour}:00-მდე. შეუწყდება: გადავადება"
            return {**outage(), "emailText": text}

        outbox = FakeOutbox()
        self.run_app(FakeInbox(message("GWP alerts | თბილისი | კოსტავა")), outbox, [outage()])
        other = {**delayed(12), "code": "GWP-REQ-OTHER"}
        for hour in (12, 12, 16):
            self.run_app(FakeInbox(), outbox, [delayed(hour), other])
        self.assertEqual(
            [subject for _, subject, _ in outbox.sent[2:]],
            [f"ვაკე: აღდგენა გადაიდო, 25 დეკ, {hour}:00-მდე" for hour in (12, 16)],
        )

    def test_public_log_shows_no_address_or_street(self):
        refused = smtplib.SMTPRecipientsRefused({"nino@example.com": (550, b"no such user")})
        inbox = FakeInbox(message("GWP alerts | თბილისი | კოსტავა"))
        self.assertEqual(self.run_app(inbox, FakeOutbox({"nino@example.com": refused}), [outage()]), 1)
        self.assertNotIn("nino", self.log.getvalue())
        self.assertNotIn("კოსტავა", self.log.getvalue())

    def test_forged_sign_up_is_ignored(self):
        outbox = FakeOutbox()
        self.run_app(FakeInbox(message("GWP alerts | თბილისი | კოსტავა", auth=None)), outbox, [outage()])
        self.assertEqual((outbox.sent, self.pushed("subscribers.json")), ([], {}))

    def test_daily_limit_keeps_what_was_sent_and_retries_the_rest(self):
        store = Store(self.state)
        store.subscribers = {a: [{"city": 1, "street": "კოსტავა"}] for a in ("a@x.ge", "b@x.ge")}
        store.save()
        outbox = FakeOutbox({"b@x.ge": DailyLimitReached()})
        self.assertEqual(self.run_app(FakeInbox(), outbox, [outage()]), 1)
        outbox.fail = {}
        self.assertEqual(self.run_app(FakeInbox(), outbox, [outage()]), 0)
        self.assertEqual([to for to, _, _ in outbox.sent], ["a@x.ge", "b@x.ge"])


class FetchTest(unittest.TestCase):
    def test_cut_off_body_keeps_whole_rows(self):
        body = json.dumps([outage("a"), outage("b"), outage("c")], ensure_ascii=False)
        self.assertEqual([r["code"] for r in gwp.parse_rows(body[:-40], True)], ["a", "b"])

    def test_cut_off_city_list_falls_back_to_districts(self):
        def fake(endpoint, params):
            return {
                "ByCity": ([outage("a")], True),
                "DistrictsByCity": (["ვაკე"], False),
                "ByDistrict": ([outage("b")], False),
                "ByCityPlan": ([outage("c")], False),
            }[endpoint]

        with mock.patch.object(gwp, "fetch_list", fake):
            found, problems = gwp.fetch_outages(1)
        self.assertEqual(([o["code"] for o in found], problems), (["a", "b", "c"], []))

    def test_unreachable_gwp_is_reported(self):
        with mock.patch.object(gwp, "fetch_list", side_effect=gwp.FetchError("down")):
            self.assertEqual(gwp.fetch_outages(1), ([], ["down", "down"]))


if __name__ == "__main__":
    unittest.main()
