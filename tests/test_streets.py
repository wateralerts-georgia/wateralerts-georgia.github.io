import unittest

from alerts.streets import clean, mentions, name_words

NOTICE = (
    "რ.ჩხიკვაძის ქ. N2-თან\nწყალმომარაგება შეუწყდება: ვაკის რაიონი,\n\n"
    "ნუცუბიძის III მ/რ, რამაზ ჩხიკვაძის N 2-6, ზურაბ მუზაშვილის N1 და წერეთლის ქუჩებს. "
    "აღმაშენებლის გამზირს, ვაჟა-ფშაველას, ი.ჭავჭავაძის, შალვა დადიანის, დიღმის მასივს"
)


class MentionsTest(unittest.TestCase):
    def assert_found(self, *names):
        for name in names:
            with self.subTest(name):
                self.assertTrue(mentions(NOTICE, name))

    def assert_not_found(self, *names):
        for name in names:
            with self.subTest(name):
                self.assertFalse(mentions(NOTICE, name))

    def test_any_case_ending(self):
        self.assert_found("ჩხიკვაძე", "ჩხიკვაძის", "ჩხიკვაძის ქუჩა 14", "მუზაშვილი", "ნუცუბიძე")

    def test_vowel_dropped_in_the_genitive(self):
        self.assert_found("წერეთელი", "აღმაშენებელი", "აღმაშენებლის გამზირი", "დიღომი")

    def test_first_name_written_out_shortened_or_missing(self):
        self.assert_found("რამაზ ჩხიკვაძე", "ილია ჭავჭავაძე", "აკაკი წერეთელი", "ვაჟა ფშაველა", "ვაჟა-ფშაველა")

    def test_different_first_name_is_a_different_street(self):
        self.assert_not_found("ცოტნე დადიანი")

    def test_part_of_a_longer_name_does_not_count(self):
        self.assert_not_found("მუზა", "ნუცა", "კოსტავა")

    def test_text_without_a_name_matches_nothing(self):
        self.assert_not_found("", "ქუჩა", "12", "Kostava", "ქ. 5", ".*")

    def test_clean_removes_everything_unexpected(self):
        self.assertEqual(clean(" კოსტავას <b>ქ. 5</b>\n"), "კოსტავას ქ. 5")
        self.assertEqual(name_words("კოსტავას ქუჩა 5"), ["კოსტავას"])


if __name__ == "__main__":
    unittest.main()
