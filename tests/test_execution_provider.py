"""Execution provider ownership, cancellation, cleanup and bounded state."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest

from netsim.execution_provider import (
    ProviderLifecycle, RuntimeBusy, RuntimeCancelled, RuntimeConflict, RuntimeUnavailable,
)
from netsim.model import LabError


class ProviderLifecycleTests(unittest.TestCase):
    def test_admission_status_and_bounded_terminal_state(self):
        lifecycle = ProviderLifecycle("test")
        self.assertIsNone(lifecycle.describe()["active"])
        with lifecycle.acquire() as first:
            self.assertEqual(lifecycle.describe()["active"]["phase"], "checking")
            with self.assertRaises(RuntimeBusy):
                with lifecycle.acquire():
                    pass
            lifecycle.running(first)
            self.assertEqual(lifecycle.describe()["active"]["phase"], "running")
        self.assertEqual(lifecycle.describe()["last"]["outcome"], "completed")
        with lifecycle.acquire() as second:
            self.assertNotEqual(second.id, first.id)
            with self.assertRaises(RuntimeConflict):
                lifecycle.cancel(first.id)
            self.assertFalse(second.cancel_event.is_set())
        self.assertEqual(lifecycle.describe()["last"]["id"], second.id)
        self.assertIsNone(lifecycle.describe()["active"])

    def test_cancellation_holds_slot_until_cleanup(self):
        lifecycle = ProviderLifecycle("test")
        ready, release = Event(), Event()
        def worker():
            with lifecycle.acquire() as job:
                lifecycle.running(job)
                ready.set()
                if not release.wait(3):
                    raise AssertionError("cleanup not released")
                job.check()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(worker)
            try:
                self.assertTrue(ready.wait(2))
                job_id = lifecycle.describe()["active"]["id"]
                self.assertEqual(lifecycle.cancel(job_id)["phase"], "cancelling")
                self.assertEqual(lifecycle.describe()["active"]["phase"], "cancelling")
                with self.assertRaises(RuntimeBusy):
                    with lifecycle.acquire():
                        pass
            finally:
                release.set()
            with self.assertRaises(RuntimeCancelled):
                future.result(timeout=3)
        self.assertEqual(lifecycle.describe()["last"]["outcome"], "cancelled")
        self.assertIsNone(lifecycle.describe()["active"])

    def test_cancel_before_running_and_invalid_identity(self):
        lifecycle = ProviderLifecycle("test")
        with self.assertRaises(RuntimeCancelled):
            with lifecycle.acquire() as job:
                for invalid in ("", "x"*32, 1, None):
                    with self.assertRaises(LabError):
                        lifecycle.cancel(invalid)
                lifecycle.cancel(job.id)
                lifecycle.running(job)
        self.assertEqual(lifecycle.describe()["last"]["outcome"], "cancelled")

    def test_exception_releases_slot_and_cancel_wins_over_failure(self):
        lifecycle = ProviderLifecycle("test")
        with self.assertRaisesRegex(ValueError, "test failure"):
            with lifecycle.acquire():
                raise ValueError("test failure")
        self.assertEqual(lifecycle.describe()["last"]["outcome"], "failed")
        with self.assertRaises(RuntimeCancelled):
            with lifecycle.acquire() as job:
                lifecycle.cancel(job.id)
                raise ValueError("worker failed while cancelling")
        self.assertEqual(lifecycle.describe()["last"]["outcome"], "cancelled")
        with lifecycle.acquire():
            pass

    def test_shutdown_waits_for_cleanup_and_refuses_new_jobs(self):
        lifecycle = ProviderLifecycle("test")
        with self.assertRaises(RuntimeCancelled):
            with lifecycle.acquire() as job:
                self.assertFalse(lifecycle.close(timeout=0))
                self.assertTrue(job.cancel_event.is_set())
                self.assertTrue(lifecycle.describe()["closed"])
                with self.assertRaises(RuntimeUnavailable):
                    with lifecycle.acquire():
                        pass
        self.assertTrue(lifecycle.close())
        self.assertIsNone(lifecycle.describe()["active"])


if __name__ == "__main__":
    unittest.main()
