import hashlib
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bari_pi.core import Domain
from bari_pi.vision import InspectionRisk, evaluate_inspection
from bari_pi.vision_inference import YOLODetectorProvider


class FakeBoxes:
    xyxy = [[10.0, 20.0, 110.0, 70.0]]
    conf = [0.95]
    cls = [0.0]


class FakeResult:
    orig_shape = (100, 200)
    boxes = FakeBoxes()
    names = {0: "cable_damage"}


class FakeModel:
    names = {0: "cable_damage"}

    def __init__(self):
        self.options = None

    def predict(self, **options):
        self.options = options
        return [FakeResult()]


class YOLODetectorProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.weights = root / "custom.onnx"
        self.image = root / "frame.jpg"
        self.weights.write_bytes(b"trusted test model artifact")
        self.image.write_bytes(b"synthetic image bytes")
        self.fake_model = FakeModel()

    def tearDown(self):
        self.temp_dir.cleanup()

    def provider(self, **kwargs):
        return YOLODetectorProvider(
            self.weights,
            model_factory=lambda path: self.fake_model,
            label_map={"cable_damage": "damaged_cable"},
            **kwargs,
        )

    def test_local_model_inference_maps_normalized_boxes_to_bari_contract(self):
        provider = self.provider()
        captured = datetime.now(timezone.utc)
        frame = provider.inspect_image(
            self.image,
            domain=Domain.TELECOM,
            source_id="site-inference-01",
            captured_at=captured,
            minimum_confidence=0.6,
            image_size=640,
        )
        frame.validate()
        self.assertEqual(frame.domain, Domain.TELECOM)
        self.assertEqual(frame.image_width, 200)
        self.assertEqual(frame.image_height, 100)
        self.assertEqual(frame.model_id, "ultralytics-yolo")
        full_digest = hashlib.sha256(self.weights.read_bytes()).hexdigest()
        self.assertEqual(provider.model_sha256, full_digest)
        self.assertEqual(frame.model_version, f"sha256:{full_digest[:16]}")
        self.assertEqual(len(frame.detections), 1)
        detection = frame.detections[0]
        self.assertEqual(detection.label, "damaged_cable")
        self.assertAlmostEqual(detection.bounding_box.x_min, 0.05)
        self.assertAlmostEqual(detection.bounding_box.y_min, 0.20)
        self.assertAlmostEqual(detection.bounding_box.x_max, 0.55)
        self.assertAlmostEqual(detection.bounding_box.y_max, 0.70)
        self.assertEqual(self.fake_model.options["source"], str(self.image.resolve()))
        self.assertFalse(self.fake_model.options["save"])
        self.assertFalse(self.fake_model.options["verbose"])

        evaluated = evaluate_inspection(frame, minimum_confidence=0.6)
        self.assertEqual(evaluated.risk, InspectionRisk.CRITICAL)
        self.assertEqual(evaluated.findings[0].label, "damaged_cable")

    def test_expected_model_hash_is_verified_before_loading(self):
        expected = hashlib.sha256(self.weights.read_bytes()).hexdigest()
        provider = YOLODetectorProvider(
            self.weights,
            model_factory=lambda _path: self.fake_model,
            expected_sha256=expected,
        )
        self.assertEqual(provider.model_sha256, expected)
        with self.assertRaises(ValueError):
            YOLODetectorProvider(
                self.weights,
                model_factory=lambda _path: self.fake_model,
                expected_sha256="0" * 64,
            )
        with self.assertRaises(ValueError):
            YOLODetectorProvider(
                self.weights,
                model_factory=lambda _path: self.fake_model,
                expected_sha256="not-a-hash",
            )

    def test_model_and_image_inputs_must_be_local_supported_files(self):
        with self.assertRaises(ValueError):
            YOLODetectorProvider("https://example.invalid/model.pt", model_factory=lambda _p: self.fake_model)
        with self.assertRaises(ValueError):
            YOLODetectorProvider(self.image, model_factory=lambda _p: self.fake_model)
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                "https://example.invalid/image.jpg",
                domain=Domain.TELECOM,
                source_id="site-1",
                captured_at=datetime.now(timezone.utc),
            )

    def test_size_confidence_and_timestamp_validation_fail_closed(self):
        with self.assertRaises(ValueError):
            self.provider(max_image_bytes=5).inspect_image(
                self.image, domain=Domain.TELECOM, source_id="site-1",
                captured_at=datetime.now(timezone.utc),
            )
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                self.image, domain=Domain.TELECOM, source_id="site-1",
                captured_at=datetime.now(),
            )
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                self.image, domain=Domain.TELECOM, source_id="site-1",
                captured_at=datetime.now(timezone.utc), minimum_confidence=float("nan"),
            )

    def test_malformed_model_output_is_rejected(self):
        class BadBoxes:
            xyxy = [[-1.0, 20.0, 110.0, 70.0]]
            conf = [0.95]
            cls = [0.0]

        class BadResult:
            orig_shape = (100, 200)
            boxes = BadBoxes()
            names = {0: "cable_damage"}

        self.fake_model.predict = lambda **_options: [BadResult()]
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                self.image, domain=Domain.TELECOM, source_id="site-1",
                captured_at=datetime.now(timezone.utc),
            )


if __name__ == "__main__":
    unittest.main()
