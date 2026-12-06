import unittest
from collections import deque
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

from netsim.investigation_events import page
from tools.forward_investigation_events import forward


class CollectorForwardingTests(unittest.TestCase):
    def setUp(self):
        self.progress = []
        journal = deque({
            "id": ident, "time": ident, "observed_at": ident, "job": "web", "kind": "http",
            "source": "PC", "target": "Web", "scheduled": True, "ok": True, "first_packet": ident, "last_packet": ident,
        } for ident in range(1, 4))
        workload = SimpleNamespace(observations=journal, next_id=4, lab=SimpleNamespace(packet_counter=3))
        self.simulator = SimpleNamespace(
            investigation_events=Mock(side_effect=lambda run, token, **cursor: page(run, 2, workload, **cursor)),
            opener=Mock(),
        )

    @staticmethod
    def response(json_body=b"{}"):
        response = BytesIO(json_body)
        response.status = 200
        return response

    def send(self, **options):
        forward(self.simulator, "run", "invitation", 4318, progress=self.progress.append, **options)

    def test_acknowledged_checkpoint_survives_a_failed_later_page(self):
        offline = HTTPError("http://127.0.0.1:4318/v1/logs", 503, "unavailable", {}, BytesIO())
        opener = self.simulator.opener.open
        opener.side_effect = [self.response(), offline]
        with self.assertRaisesRegex(ValueError, "HTTP 503"):
            self.send(limit=1)
        self.assertEqual([row["cursor"]["next_after"] for row in self.progress], [1])
        self.assertEqual(opener.call_count, 2)
        request = opener.call_args_list[0].args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "http://127.0.0.1:4318/v1/logs")
        self.assertFalse(request.has_header("Authorization"))
        self.assertNotIn(b"invitation", request.data)
        opener.side_effect = [self.response(), self.response()]
        checkpoint = self.progress[-1]["cursor"]
        self.send(after=checkpoint["next_after"], through=checkpoint["through"], limit=1)
        self.assertEqual([row["cursor"]["next_after"] for row in self.progress], [1, 2, 3])

    def test_partial_success_advances_with_a_loss_count_without_retry(self):
        opener = self.simulator.opener.open
        opener.return_value = self.response(b'{"partialSuccess":{"rejectedLogRecords":"1","errorMessage":"invalid"}}')
        with self.assertRaisesRegex(ValueError, "rejected 1"):
            self.send(limit=2)
        opener.assert_called_once()
        self.assertEqual(len(self.progress), 1)
        self.assertEqual(self.progress[0]["cursor"]["next_after"], 2)
        self.assertEqual(self.progress[0]["records"], 2)
        self.assertEqual(self.progress[0]["rejected_records"], 1)
        self.assertTrue(self.progress[0]["collector_warning"])

    def test_empty_snapshot_skips_post_and_advisories_preserve_success(self):
        opener = self.simulator.opener.open
        self.send(after=3)
        opener.assert_not_called()
        self.assertEqual(self.progress[0]["records"], 0)
        opener.return_value = self.response(b'{"partialSuccess":{"errorMessage":"advisory"}}')
        self.send()
        self.assertTrue(self.progress[-1]["collector_warning"])
        self.assertEqual(self.progress[-1]["rejected_records"], 0)

    def test_invalid_acknowledgement_does_not_advance(self):
        opener = self.simulator.opener.open
        for body in (b"[]", b"", b'{"partialSuccess":{"rejectedLogRecords":4}}'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                opener.return_value = self.response(body)
                self.send()
        self.assertEqual(self.progress, [])
