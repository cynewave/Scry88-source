import threading
import time
import unittest

from scry88 import lock


class Desk:
    """A lock service that can answer, fail or be restarted."""

    def __init__(self, answer):
        self.answer = answer
        self.starts = self.closed = 0

    def start(self):
        if self.answer is LookupError:
            raise LookupError
        self.starts += 1

        def check():
            if isinstance(self.answer, Exception) or self.answer is LookupError:
                raise TimeoutError
            return self.answer

        def close():
            self.closed += 1

        return close, check


class LockState(unittest.TestCase):
    def ask(self, item, now):
        item.poll(now)
        return item.state()

    def test_lost_answer_is_not_unlocked(self):
        desk = Desk(True)
        item = lock.Lock([desk.start])
        self.assertIsNone(item.state())
        self.assertTrue(self.ask(item, 0))
        desk.answer = TimeoutError()
        self.assertIsNone(self.ask(item, 1))
        desk.answer = True
        self.assertIsNone(self.ask(item, 1.5), "waits before asking again")
        self.assertTrue(self.ask(item, 3))
        self.assertEqual((desk.starts, desk.closed), (2, 1))
        desk.answer = False
        self.assertIs(self.ask(item, 4), False)

    def test_retries_slow_down_but_never_stop(self):
        desk = Desk(False)
        item = lock.Lock([desk.start])
        self.ask(item, 0)
        desk.answer = TimeoutError()
        for now in range(1, 121):
            self.assertIsNone(self.ask(item, now))
        self.assertIn(desk.starts, range(10, 20))
        desk.answer = False
        self.assertIs(self.ask(item, 200), False)

    def test_services_that_disagree(self):
        a, b, missing = Desk(False), Desk(False), Desk(LookupError)
        item = lock.Lock([a.start, b.start, missing.start])
        self.assertIs(self.ask(item, 0), False)
        b.answer = True
        self.assertTrue(self.ask(item, 1))
        b.answer = TimeoutError()
        self.assertIsNone(self.ask(item, 2), "the one that said locked is gone")
        a.answer = True
        self.assertTrue(self.ask(item, 3))
        a.answer = b.answer = False
        self.assertIs(self.ask(item, 20), False)

    def test_suspend_invalidates_previous_unlock(self):
        from unittest.mock import patch

        item = lock.Lock([Desk(False).start])
        self.assertIs(self.ask(item, 0), False)
        with patch.object(lock, "suspend_time", return_value=item.slept + 1):
            self.assertIsNone(item.state())
            self.assertIs(self.ask(item, 1), False)

    def test_session_service_alone_must_have_seen_a_lock(self):
        from unittest.mock import patch

        login, saver = Desk(False), Desk(LookupError)
        with patch.object(lock, "login", login.start):
            item = lock.Lock([lock.login, saver.start])
        for now in range(3):
            self.assertIsNone(self.ask(item, now), "Some desktops never report their lock there")
            self.assertFalse(item.known)
        login.answer = True
        self.assertTrue(self.ask(item, 4))
        login.answer = False
        self.assertIs(self.ask(item, 5), False)
        self.assertTrue(item.known)
        saver = Desk(False)
        with patch.object(lock, "login", login.start):
            item = lock.Lock([lock.login, saver.start])
        self.assertIs(self.ask(item, 0), False)

    def test_no_service_at_all(self):
        item = lock.Lock([Desk(LookupError).start])
        self.assertIsNone(self.ask(item, 0))
        self.assertTrue(item.ready)
        self.assertFalse(item.known)

    def test_a_stuck_service_blocks_nobody(self):
        held = threading.Event()
        self.addCleanup(held.set)
        answers = iter([False])

        def check():
            for answer in answers:
                return answer
            held.wait()

        item = lock.Lock([lambda: (lambda: None, check)])
        item.poll(0)
        self.assertIs(item.state(), False)
        item.begin()
        begun = time.monotonic()
        item.asked -= lock.FRESH + 1
        self.assertIsNone(item.state(), "an old answer proves nothing")
        self.assertLess(time.monotonic() - begun, 0.2)
        item.end()


if __name__ == "__main__":
    unittest.main()
