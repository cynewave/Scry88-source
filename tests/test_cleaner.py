"""Old windows are only ever deleted in the thread that made them."""

import gc
import os
import threading
import unittest
import weakref

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88.qt import W


class Cleaning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def closed_window(self, seen):
        """A window that only the garbage collector can delete."""
        window = W.QWidget()
        label = W.QLabel(window)
        label.window_again = window
        window.label = label
        weakref.finalize(window, lambda: seen.append(threading.current_thread()))

    def test_another_thread_never_deletes_a_window(self):
        gc.collect()
        seen = []
        self.closed_window(seen)
        kept = []
        worker = threading.Thread(target=lambda: kept.extend([] for _ in range(200000)))
        worker.start()
        worker.join()
        self.assertEqual(seen, [], "Deleted by a thread that was only busy")
        cleaner = self.app.cleaner
        for _ in range(15):
            kept.extend([] for _ in range(3000))
            cleaner.clean()
        self.assertEqual(seen, [threading.main_thread()])

    def test_nothing_to_do_costs_nothing(self):
        gc.collect()
        turns = self.app.cleaner.turns
        self.app.cleaner.clean()
        self.assertEqual(self.app.cleaner.turns, turns)
        self.assertTrue(self.app.cleaner.timer.isActive())
        self.assertFalse(gc.isenabled())


if __name__ == "__main__":
    unittest.main()
