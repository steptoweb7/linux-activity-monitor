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


class SiteLookup(unittest.TestCase):
    def setUp(self):
        import sqlite3
        tabs._cache.clear()
        self.root = tempfile.mkdtemp()
        prof = os.path.join(self.root, "Default")
        os.makedirs(prof)
        con = sqlite3.connect(os.path.join(prof, "History"))
        con.execute("CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_time INTEGER)")
        con.executemany("INSERT INTO urls(url,title,last_visit_time) VALUES(?,?,?)", [
            ("https://www.emag.ro/carcasa-pc/pd/D3VQ637BM/?ref=infinite_scroll&recid=abc123", "Carcase PC Corenia - eMAG.ro", 20),
            ("https://old.example.com/x", "Carcase PC Corenia - eMAG.ro", 10),
            ("https://www.netflix.com/watch/1", "Netflix", 5)])
        con.commit(); con.close()
        self.roots = {"chromium": [self.root]}

    def test_host_comes_from_browser_history_without_www_or_query(self):
        self.assertEqual(tabs.site_for_title(BRAVE, "Carcase PC Corenia - eMAG.ro", self.roots), "emag.ro")
        self.assertEqual(tabs.site_for_title(BRAVE, "Netflix", self.roots), "netflix.com")

    def test_unknown_title_or_missing_history_gives_none(self):
        self.assertIsNone(tabs.site_for_title(BRAVE, "Never visited", self.roots))
        self.assertIsNone(tabs.site_for_title(BRAVE, "Netflix", {"chromium": ["/nonexistent"]}))
        self.assertIsNone(tabs.site_for_title("org.kde.konsole", "Netflix", self.roots))

    def test_display_name_is_short_site_and_title(self):
        long_title = "Carcasa PC ATX Corenia Blade Concept Limited MOD Edition Open Air Metal CNC iluminare RGB"
        name = tabs.display_name("emag.ro", long_title)
        self.assertTrue(name.startswith("emag.ro \u00b7 Carcasa PC ATX"))
        self.assertLessEqual(len(name), tabs.DISPLAY_LEN)
        self.assertTrue(name.endswith("\u2026"))
        self.assertEqual(tabs.display_name("emag.ro", "Carcase PC Corenia - eMAG.ro"), "emag.ro \u00b7 Carcase PC Corenia")
        self.assertEqual(tabs.display_name(None, "Netflix"), "Netflix")
        self.assertEqual(tabs.display_name("netflix.com", "Netflix"), "netflix.com \u00b7 Netflix")


if __name__ == "__main__":
    unittest.main()
