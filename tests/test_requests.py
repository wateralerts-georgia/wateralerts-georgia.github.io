import email
import email.policy
import unittest

from alerts.requests_by_mail import SignUp, Stop, apply, is_automatic, parse, sender_of

PASS = "mx.google.com; dkim=pass header.i=@example.com; dmarc=pass (p=NONE) header.from=example.com"


def message(subject="", body="", auth=PASS, sender="Nino <Nino@example.com>", extra="", kind="plain"):
    header = f"Authentication-Results: {auth}\n" if auth else ""
    raw = (
        f"{header}{extra}From: {sender}\nSubject: {subject}\nMIME-Version: 1.0\n"
        f"Content-Type: text/{kind}; charset=utf-8\nContent-Transfer-Encoding: 8bit\n\n{body}"
    )
    return email.message_from_bytes(raw.encode(), policy=email.policy.default)


class SenderTest(unittest.TestCase):
    def test_verified_sender(self):
        self.assertEqual(sender_of(message()), "nino@example.com")

    def test_verified_by_dkim_when_domain_has_no_dmarc(self):
        self.assertEqual(sender_of(message(auth="mx.google.com; dkim=pass header.i=@example.com")), "nino@example.com")

    def test_forged_senders_are_rejected(self):
        forged = {
            "no result": None,
            "dmarc fail": "mx.google.com; dkim=pass header.i=@example.com; dmarc=fail header.from=example.com",
            "other domain": "mx.google.com; dkim=pass header.i=@evil.test; spf=pass smtp.mailfrom=evil.test",
            "not from Gmail": "evil.test; dmarc=pass header.from=example.com",
            "in a comment": "mx.google.com; spf=pass (domain of x; dmarc=pass header.from=example.com ok)",
            "in a quoted name": 'mx.google.com; spf=pass smtp.mailfrom="a; dmarc=pass header.from=example.com "@evil.test',
        }
        for name, auth in forged.items():
            with self.subTest(name):
                self.assertIsNone(sender_of(message(auth=auth)))

    def test_forged_header_below_the_real_one_is_ignored(self):
        fail = "mx.google.com; dmarc=fail header.from=example.com"
        self.assertIsNone(sender_of(message(auth=fail, extra=f"Authentication-Results: {PASS}\n")))

    def test_two_senders_are_rejected(self):
        self.assertIsNone(sender_of(message(sender="a@example.com, b@example.com")))

    def test_automatic_replies_are_recognised(self):
        self.assertTrue(is_automatic(message(extra="Auto-Submitted: auto-replied\n")))
        self.assertFalse(is_automatic(message()))


class ParseTest(unittest.TestCase):
    def test_sign_up(self):
        self.assertEqual(parse(message("GWP alerts | თბილისი | კოსტავას ქ.")), SignUp(1, "კოსტავას ქ."))
        self.assertEqual(parse(message("Fwd: gwp alerts |რუსთავი| მესხიშვილი")), SignUp(2, "მესხიშვილი"))

    def test_encoded_subject(self):
        encoded = "=?UTF-8?B?R1dQIGFsZXJ0cyB8IOGDl+GDkeGDmOGDmuGDmOGDoeGDmCB8IOGDmeGDneGDoeGDouGDkOGDleGDkA==?="
        self.assertEqual(parse(message(encoded)), SignUp(1, "კოსტავა"))

    def test_unusable_requests(self):
        for subject in ("hello", "GWP alerts | ბათუმი | კოსტავა", "GWP alerts | თბილისი | ქუჩა 5", "GWP alerts | თბილისი"):
            with self.subTest(subject):
                self.assertIsNone(parse(message(subject)))

    def test_stop(self):
        for msg in (
            message("Re: [GWP] წყალი წყდება", "Stop.\n\nOn Monday GWP alerts wrote:\n> x"),
            message("stop"),
            message("Re: x", "<style>p{}</style><div>სტოპ</div><blockquote>x</blockquote>", kind="html"),
        ):
            self.assertEqual(parse(msg), Stop())

    def test_quoted_footer_does_not_cancel(self):
        self.assertIsNone(parse(message("Re: [GWP]", "thanks\n> reply with: stop\n> stop")))


class ApplyTest(unittest.TestCase):
    def test_streets_add_up_without_repeats_and_stop_deletes_all(self):
        people = {}
        apply(SignUp(1, "კოსტავა"), "a@x.ge", people)
        apply(SignUp(1, "კოსტავა"), "a@x.ge", people)
        _, body = apply(SignUp(2, "მესხიშვილი"), "a@x.ge", people)
        self.assertEqual(len(people["a@x.ge"]), 2)
        self.assertIn("კოსტავა, თბილისი", body)
        apply(Stop(), "a@x.ge", people)
        self.assertEqual(people, {})

    def test_street_limit(self):
        people = {}
        for letter in "აბგდევზთიკლმ":
            apply(SignUp(1, letter * 4), "a@x.ge", people)
        self.assertEqual(len(people["a@x.ge"]), 10)


if __name__ == "__main__":
    unittest.main()
