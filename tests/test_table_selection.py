import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from activity_monitor import theme as T
from activity_monitor.model import Row
from activity_monitor.widgets import UsageTable

app = QApplication.instance() or QApplication([])


class ReadOnlyTableSelection(unittest.TestCase):
    def setUp(self):
        self.t = UsageTable("Top 5 tabs", clickable=False)
        self.t.resize(700, 400)
        rows = [Row("a", "Alpha", 3000, .5, "other", []), Row("", "Other tabs", 2000, .3, "other", []),
                Row("c", "Gamma", 1000, .2, "other", [])]
        self.t.set_rows(rows, T.LIGHT, {})
        self.c = self.t.canvas

    def click(self, i):
        QTest.mouseClick(self.c, Qt.LeftButton, Qt.NoModifier, QPoint(100, 26 + i * T.ROW_H + T.ROW_H // 2))

    def test_every_click_selects_the_row_under_the_mouse(self):
        for i, ident in ((0, "a"), (1, "Other tabs"), (2, "c"), (0, "a")):
            self.click(i)
            self.assertEqual(self.c.sel, ident)

    def test_selection_survives_a_refresh_and_has_no_focus_ring(self):
        self.click(1)
        self.t.set_rows([Row("a", "Alpha", 3100, .5, "other", []), Row("", "Other tabs", 2100, .3, "other", [])], T.LIGHT, {})
        self.assertEqual(self.c.sel, "Other tabs")
        self.assertFalse(self.c.kbd)

    def test_clickable_table_still_opens_the_item(self):
        t = UsageTable("Most used")
        t.resize(700, 400)
        t.set_rows([Row("a", "Alpha", 3000, 1.0, "other", [])], T.LIGHT, {})
        got = []
        t.open_item.connect(got.append)
        QTest.mouseClick(t.canvas, Qt.LeftButton, Qt.NoModifier, QPoint(100, 26 + T.ROW_H // 2))
        self.assertEqual(got, ["a"])


if __name__ == "__main__":
    unittest.main()
