import unittest
from datetime import datetime

from alerts import notice


def at(month, day, hour=12, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=notice.TBILISI)


def compose(text, now, type_="არაგეგმიური", streets=("კოსტავა",)):
    outage = {"district": "ვაკე", "type": type_, "emailText": text}
    return notice.compose(outage, notice.read(outage, now), "თბილისი", list(streets))


class SubjectTest(unittest.TestCase):
    def check(self, text, now, expected):
        self.assertEqual(compose(text, now)[0], f"კოსტავა: {expected}")

    def test_start_and_end(self):
        self.check("გამო 9/24/2026 01:00 დან 9/24/2026 13:00 საათამდე", at(9, 24, 1), "წყალი არ იქნება 24 სექ, 01:00–13:00")
        self.check("10/6/2026 22:50 დან 10/7/2026 10:00 საათამდე", at(10, 6, 22), "წყალი არ იქნება 6 ოქტ, 22:50 – 7 ოქტ, 10:00")

    def test_only_an_end(self):
        self.check("დაზიანების გამო 5/3/2026 06:00 საათამდე", at(5, 2, 21), "წყალი არ იქნება 3 მაი, 06:00-მდე")

    def test_only_a_start(self):
        text = "ელ.ენერგიის მიწოდება 3/28/2026 12:00-დან, აღდგენის დროს შეგატყობინებთ"
        subject, body = compose(text, at(3, 28, 13))
        self.assertEqual(subject, "კოსტავა: წყალი არ იქნება 28 მარ, 12:00-დან")
        self.assertIn("დასრულების დრო: GWP-ს ჯერ არ მიუთითებია", body)
        self.assertIn("მიზეზი: ელექტროენერგიის გათიშვა", body)

    def test_no_time_at_all(self):
        subject, body = compose("ქსელზე დაზიანებაა", at(3, 28))
        self.assertEqual(subject, "კოსტავა: წყალი გათიშულია")
        self.assertNotIn("?", subject + body)

    def test_delay_written_day_first(self):
        text = "აღდგენის დრო გადაიწია 06/02/2026 {}"
        self.check(text.format("10:00-მდე."), at(2, 6, 1), "აღდგენა გადაიდო, 6 თებ, 10:00-მდე")
        self.check(text.format("18:00 საათამდე"), at(2, 6, 9), "აღდგენა გადაიდო, 6 თებ, 18:00-მდე")

    def test_delay_without_a_date(self):
        self.check("აღდგენის დრო გადაიწია 16:00-მდე", at(6, 12, 14), "აღდგენა გადაიდო, 12 ივნ, 16:00-მდე")
        self.check("აღდგენის დრო გადაიწია 02:00-მდე", at(6, 12, 23), "აღდგენა გადაიდო, 13 ივნ, 02:00-მდე")

    def test_repaired_is_not_announced_as_a_cut(self):
        text = "დაზიანება აღდგენილია, წყალმომარაგება აღდგება ეტაპობრივად {}"
        self.check(text.format("08:00 საათამდე"), at(5, 3, 6), "წყალი აღდგება 3 მაი, 08:00-მდე")
        self.check(text.format("21/02 19:00 სათამდე"), at(2, 21, 17), "წყალი აღდგება 21 თებ, 19:00-მდე")
        self.check(text.format("04/01 18:00 საათამდე."), at(1, 4, 16), "წყალი აღდგება 4 იან, 18:00-მდე")

    def test_new_year(self):
        self.check("აღდგენის დრო გადაიწია 01/01 03:00-მდე", datetime(2026, 12, 31, 23, tzinfo=notice.TBILISI), "აღდგენა გადაიდო, 1 იან, 03:00-მდე")

    def test_impossible_times_do_not_crash(self):
        for text in ("45/99/2026 77:88 საათამდე", "99:99-მდე", ""):
            self.check(text, at(1, 1), "წყალი გათიშულია")


class BodyTest(unittest.TestCase):
    def test_facts_first_and_official_text_last(self):
        text = "დაზიანების გამო 9/24/2026 01:00 დან 9/24/2026 13:30 საათამდე:  \n\n კოსტავას"
        _, body = compose(text, at(9, 24, 1), type_="გეგმიური")
        self.assertEqual(
            body.splitlines()[:8],
            [
                "კოსტავა",
                "წყალი არ იქნება 24 სექ, 01:00–13:30",
                "",
                "ხანგრძლივობა: 12.5 საათი",
                "მიზეზი: ქსელის დაზიანება",
                "რაიონი: ვაკე, თბილისი",
                "",
                "GWP-ის სრული ტექსტი:",
            ],
        )

    def test_finished_outage(self):
        outage = {"emailText": "3/28/2026 22:00 დან 3/29/2026 10:00 საათამდე"}
        for now, over in ((at(3, 30, 13), True), (at(3, 29, 9), False)):
            self.assertEqual(notice.is_over(notice.read(outage, now), now), over)

    def test_fingerprint_follows_time_and_state_only(self):
        def mark(text):
            return notice.fingerprint({"emailText": text})

        self.assertEqual(mark("გადაიწია 16:00-მდე"), mark("დრო გადაიწია  16:00-მდე. ბოდიში"))
        self.assertEqual(len({mark("გადაიწია 16:00-მდე"), mark("გადაიწია 18:00-მდე"), mark("აღდგენილია 18:00-მდე")}), 3)


if __name__ == "__main__":
    unittest.main()
