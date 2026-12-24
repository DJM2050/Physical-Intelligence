import tempfile
import uuid
import unittest
from datetime import datetime, timedelta, timezone

from bari_pi.core import Domain, Observation
from bari_pi.outbox import DurableObservationOutbox, OutboxConflictError, OutboxFullError


class DurableObservationOutboxTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = self.temp_dir.name + "/edge-outbox.sqlite"
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.temp_dir.cleanup()

    def event(self, event_id="edge-event-01", value=42.0, asset_id=None):
        return Observation(
            event_id=event_id,
            domain=Domain.TELECOM,
            source_id="edge-site-01",
            metric="cabinet_temperature",
            value=value,
            unit="celsius",
            observed_at=self.now - timedelta(minutes=1),
            quality=0.98,
            asset_id=asset_id,
        )

    def test_event_survives_reopen_and_successful_flush_removes_it(self):
        outbox = DurableObservationOutbox(self.path)
        self.assertTrue(outbox.enqueue(self.event()))
        outbox.close()

        reopened = DurableObservationOutbox(self.path)
        self.assertEqual(reopened.status()["pending_count"], 1)
        delivered = []
        report = reopened.flush(
            delivered.append,
            now=datetime.now(timezone.utc) + timedelta(seconds=1),
        )
        self.assertEqual(report.attempted, 1)
        self.assertEqual(report.delivered, 1)
        self.assertEqual(report.pending, 0)
        self.assertEqual(delivered[0].event_id, "edge-event-01")
        reopened.close()

    def test_optional_asset_identity_survives_durable_outbox_round_trip(self):
        asset_id = str(uuid.uuid4())
        with DurableObservationOutbox(self.path) as outbox:
            self.assertTrue(outbox.enqueue(self.event(asset_id=asset_id)))
            delivered = []
            report = outbox.flush(
                delivered.append,
                now=datetime.now(timezone.utc) + timedelta(seconds=1),
            )
            self.assertEqual(report.delivered, 1)
            self.assertEqual(delivered[0].asset_id, asset_id)

    def test_legacy_outbox_rows_without_asset_id_remain_readable(self):
        with DurableObservationOutbox(self.path) as outbox:
            self.assertTrue(outbox.enqueue(self.event()))
            delivered = []
            outbox.flush(delivered.append, now=datetime.now(timezone.utc) + timedelta(seconds=1))
            self.assertIsNone(delivered[0].asset_id)

    def test_missing_parent_directory_is_created_for_file_backed_outbox(self):
        nested_path = self.temp_dir.name + "/var/lib/bari/edge/outbox.sqlite"
        with DurableObservationOutbox(nested_path) as outbox:
            self.assertTrue(outbox.enqueue(self.event("nested-path-event")))
            self.assertEqual(outbox.status()["pending_count"], 1)

    def test_enqueue_is_idempotent_and_rejects_changed_content(self):
        with DurableObservationOutbox(self.path) as outbox:
            self.assertTrue(outbox.enqueue(self.event()))
            self.assertFalse(outbox.enqueue(self.event()))
            with self.assertRaises(OutboxConflictError):
                outbox.enqueue(self.event(value=43.0))
            self.assertEqual(outbox.status()["pending_count"], 1)

    def test_retry_backoff_dead_letter_and_manual_requeue(self):
        with DurableObservationOutbox(self.path) as outbox:
            outbox.enqueue(self.event())
            first_attempt = datetime.now(timezone.utc) + timedelta(seconds=1)

            def failing_sink(_event):
                raise ConnectionError("do not persist exception message")

            first = outbox.flush(
                failing_sink,
                max_attempts=2,
                base_backoff_seconds=10,
                max_backoff_seconds=30,
                now=first_attempt,
            )
            self.assertEqual(first.retried, 1)
            self.assertEqual(first.dead_letter_count, 0)

            too_early = outbox.flush(
                failing_sink,
                max_attempts=2,
                base_backoff_seconds=10,
                max_backoff_seconds=30,
                now=first_attempt + timedelta(seconds=9),
            )
            self.assertEqual(too_early.attempted, 0)

            second = outbox.flush(
                failing_sink,
                max_attempts=2,
                base_backoff_seconds=10,
                max_backoff_seconds=30,
                now=first_attempt + timedelta(seconds=11),
            )
            self.assertEqual(second.dead_lettered, 1)
            self.assertEqual(second.dead_letter_count, 1)
            dead = outbox.list_dead_letters()
            self.assertEqual(dead[0]["event_id"], "edge-event-01")
            self.assertEqual(dead[0]["last_error_type"], "ConnectionError")
            self.assertNotIn("do not persist", str(dead))

            self.assertTrue(outbox.retry_dead_letter("edge-event-01"))
            self.assertEqual(outbox.status()["pending_count"], 1)
            delivered = []
            final = outbox.flush(
                delivered.append,
                now=datetime.now(timezone.utc) + timedelta(seconds=1),
            )
            self.assertEqual(final.delivered, 1)
            self.assertEqual(final.dead_letter_count, 0)
            self.assertEqual(delivered[0].event_id, "edge-event-01")

    def test_flush_is_bounded_and_validates_configuration(self):
        with DurableObservationOutbox(self.path) as outbox:
            outbox.enqueue(self.event("event-a"))
            outbox.enqueue(self.event("event-b"))
            now = datetime.now(timezone.utc) + timedelta(seconds=1)
            first = outbox.flush(lambda _event: None, batch_size=1, now=now)
            self.assertEqual(first.attempted, 1)
            self.assertEqual(first.pending, 1)
            with self.assertRaises(ValueError):
                outbox.flush(lambda _event: None, batch_size=0, now=now)
            with self.assertRaises(ValueError):
                outbox.flush(lambda _event: None, max_attempts=21, now=now)

    def test_outbox_capacity_fails_closed_until_dead_letter_is_discarded(self):
        with DurableObservationOutbox(self.path, max_events=1) as outbox:
            self.assertTrue(outbox.enqueue(self.event("capacity-1")))
            with self.assertRaises(OutboxFullError):
                outbox.enqueue(self.event("capacity-2"))
            report = outbox.flush(
                lambda _event: (_ for _ in ()).throw(ConnectionError()),
                max_attempts=1,
                now=datetime.now(timezone.utc) + timedelta(seconds=1),
            )
            self.assertEqual(report.dead_lettered, 1)
            self.assertTrue(outbox.status()["capacity_reached"])
            self.assertTrue(outbox.discard_dead_letter("capacity-1"))
            self.assertFalse(outbox.status()["capacity_reached"])
            self.assertTrue(outbox.enqueue(self.event("capacity-2")))

    def test_local_prometheus_metrics_expose_only_bounded_queue_aggregates(self):
        with DurableObservationOutbox(self.path, max_events=7) as outbox:
            outbox.enqueue(self.event("private-event-reference"))
            metrics = outbox.prometheus_metrics(
                now=datetime.now(timezone.utc) + timedelta(seconds=30)
            )
            self.assertIn("bari_pi_edge_outbox_pending_events 1", metrics)
            self.assertIn("bari_pi_edge_outbox_capacity_events 7", metrics)
            self.assertIn("bari_pi_edge_outbox_oldest_pending_age_seconds", metrics)
            self.assertNotIn("private-event-reference", metrics)
            dead = outbox.flush(
                lambda _event: (_ for _ in ()).throw(ConnectionError()),
                max_attempts=1,
                now=datetime.now(timezone.utc) + timedelta(seconds=31),
            )
            self.assertEqual(dead.dead_lettered, 1)
            metrics = outbox.prometheus_metrics()
            self.assertIn("bari_pi_edge_outbox_pending_events 0", metrics)
            self.assertIn("bari_pi_edge_outbox_dead_letter_events 1", metrics)

    def test_outbox_capacity_configuration_is_bounded(self):
        for invalid in (0, -1, 1_000_001, True, 2.5):
            with self.assertRaises(ValueError):
                DurableObservationOutbox(self.path, max_events=invalid)

    def test_dead_letter_list_limit_is_bounded(self):
        with DurableObservationOutbox(self.path) as outbox:
            with self.assertRaises(ValueError):
                outbox.list_dead_letters(501)
            with self.assertRaises(ValueError):
                outbox.retry_dead_letter(" ")


if __name__ == "__main__":
    unittest.main()
