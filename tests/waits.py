"""Stand in for time.sleep in tests that count waits.

Readers that another test used keep waiting in their own threads for a few seconds.
Replacing time.sleep reaches them too, so only the calling thread is counted."""

import threading
from unittest.mock import MagicMock


def own():
    """Return a replacement for time.sleep, and a mock that sees only this thread's waits."""
    seen, here = MagicMock(), threading.current_thread()
    return (lambda seconds: seen(seconds) if threading.current_thread() is here else None), seen
