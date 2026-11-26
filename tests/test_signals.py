"""The console closes cleanly on SIGINT and SIGTERM."""
import os
import signal
import time
import unittest

from cozmonaute.__main__ import interrupt_on_signals


class SignalTests(unittest.TestCase):
    def setUp(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, number, signal.getsignal(number))

    def test_both_signals_interrupt_even_when_ignored_at_start(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            signal.signal(number, signal.SIG_IGN)       # as in a background process of a shell
            interrupt_on_signals()
            with self.assertRaises(KeyboardInterrupt):
                os.kill(os.getpid(), number)
                time.sleep(1)       # the handler runs at once
            # A second signal does not interrupt the closing.
            os.kill(os.getpid(), number)
            self.assertEqual(signal.getsignal(number), signal.SIG_IGN)


if __name__ == '__main__':
    unittest.main()
