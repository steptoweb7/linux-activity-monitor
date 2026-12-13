import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from activity_monitor import tabs
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine import Base, MIN, T0

BRAVE = "com.brave.Browser"


class TitleCleaning(unittest.TestCase):
    def test_browser_suffix_and_counters_removed(self):
        self.assertEqual(tabs.clean_title("Netflix - Brave", BRAVE), "Netflix")
        self.assertEqual(tabs.clean_title("(3) Inbox - Gmail - Brave", BRAVE), "Inbox - Gmail")
        self.assertEqual(tabs.clean_title("Docs — Mozilla Firefox", "firefox"), "Docs")
        self.assertEqual(tabs.clean_title("  ", BRAVE), None)
        self.assertEqual(tabs.clean_title(None, BRAVE), None)
        self.assertEqual(len(tabs.clean_title("x" * 500, BRAVE)), tabs.MAX_LEN)

    def test_only_browsers_are_tab_tracked(self):
        self.assertTrue(tabs.is_browser(BRAVE))
        self.assertTrue(tabs.is_browser("org.mozilla.firefox"))
        self.assertFalse(tabs.is_browser("org.kde.konsole"))
        self.assertFalse(tabs.is_browser("com.valvesoftware.Steam"))


class EngineTabs(Base):
    def title(self, text, seq=None, snapshot=False):
        self.eng.title_changed(text, seq=seq, snapshot=snapshot)

    def tab_minutes(self):
        self.eng.shutdown()
        rows = self.store.con.execute("SELECT domain,SUM(duration_ms) FROM intervals GROUP BY domain").fetchall()
        return {d: ms // MIN for d, ms in rows}

    def test_off_by_default_stores_no_titles(self):
        self.focus(BRAVE)
        self.title("Netflix - Brave")
        self.run_for(10 * MIN)
        self.assertEqual(self.tab_minutes(), {None: 10})

    def test_tab_switch_splits_time_by_title(self):
        self.eng.set_track_tabs(True)
        self.focus(BRAVE)
        self.title("Netflix - Brave")
        self.run_for(120 * MIN)
        self.title("Gmail - Brave")
        self.run_for(30 * MIN)
        self.title("Netflix - Brave")
        self.run_for(10 * MIN)
        self.assertEqual(self.tab_minutes(), {"Netflix": 130, "Gmail": 30})

    def test_non_browser_titles_are_ignored(self):
        self.eng.set_track_tabs(True)
        self.focus("org.kde.konsole")
        self.title("password manager - secret")
        self.run_for(5 * MIN)
        self.assertEqual(self.tab_minutes(), {None: 5})

    def test_title_does_not_leak_to_next_window(self):
        self.eng.set_track_tabs(True)
        self.focus(BRAVE)
        self.title("Netflix - Brave")
        self.run_for(5 * MIN)
        self.focus("org.kde.konsole")
        self.run_for(5 * MIN)
        self.focus(BRAVE)                       # title not re-sent yet: must not reuse the old one silently
        self.title("Gmail - Brave")
        self.run_for(5 * MIN)
        self.assertEqual(self.tab_minutes(), {"Netflix": 5, None: 5, "Gmail": 5})

    def test_top_tabs_ranks_and_reports_unlabelled(self):
        self.eng.set_track_tabs(True)
        self.focus(BRAVE)
        self.run_for(10 * MIN)                  # no title yet
        for t, m in (("A - Brave", 50), ("B - Brave", 20), ("C - Brave", 5), ("D - Brave", 4), ("E - Brave", 3),
                     ("F - Brave", 2)):
            self.title(t)
            self.run_for(m * MIN)
        self.eng.shutdown()
        v = tabs.top_tabs(self.store, BRAVE, 0, T0 * 2, limit=5, now_ms=T0 + 200 * MIN)
        self.assertEqual([r.name for r in v.rows], ["A", "B", "C", "D", "E"])
        self.assertEqual(v.rows[0].ms, 50 * MIN)
        self.assertEqual(v.other_ms, 2 * MIN)       # F
        self.assertEqual(v.unlabelled_ms, 10 * MIN)
        self.assertEqual(v.total_ms, 94 * MIN)


if __name__ == "__main__":
    unittest.main()
