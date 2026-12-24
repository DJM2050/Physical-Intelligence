import hashlib
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bari_pi.core import Domain
from bari_pi.vision import InspectionRisk, evaluate_inspection
from bari_pi.onnx_inference import ONNXDetectorProvider


class Input:
    name = "image_tensor"
    shape = [1, 3, 64, 64]


class Output:
    def __init__(self, name):
        self.name = name


class FakeSession:
    def __init__(self, path, outputs=None):
        self.path = path
        self.outputs = outputs or [
            [[0.05, 0.20, 0.55, 0.70]],
            [0.96],
            [0],
        ]
        self.run_names = None
        self.feed = None

    def get_inputs(self):
        return [Input()]

    def get_outputs(self):
        return [Output("boxes_xyxy_normalized"), Output("scores"), Output("class_ids")]

    def run(self, names, feed):
        self.run_names = names
        self.feed = feed
        return self.outputs


class ONNXDetectorProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.model_path = Path(self.temp_dir.name) / "detector.onnx"
        self.image_path = Path(self.temp_dir.name) / "frame.jpg"
        self.model_path.write_bytes(b"synthetic-onnx-artifact")
        self.image_path.write_bytes(b"synthetic-image-bytes")
        self.session = FakeSession(str(self.model_path))
        self.captured_at = datetime.now(timezone.utc)

    def tearDown(self):
        self.temp_dir.cleanup()

    def preprocessor(self, path, width, height, layout):
        self.assertEqual(path, self.image_path.resolve())
        self.assertEqual((width, height, layout), (64, 64, "NCHW"))
        return "synthetic-tensor", 200, 100

    def provider(self, **kwargs):
        return ONNXDetectorProvider(
            self.model_path,
            session_factory=lambda path: self.session,
            label_map={0: "damaged_cable"},
            image_preprocessor=self.preprocessor,
            **kwargs,
        )

    def test_local_onnx_inference_maps_to_shared_inspection_contract(self):
        provider = self.provider()
        frame = provider.inspect_image(
            self.image_path,
            domain=Domain.TELECOM,
            source_id="site-onnx-01",
            captured_at=self.captured_at,
            minimum_confidence=0.5,
        )
        frame.validate()
        self.assertEqual(frame.model_id, "onnx-runtime-detector")
        self.assertEqual(frame.model_version, f"sha256:{provider.model_sha256[:16]}")
        self.assertEqual(frame.image_width, 200)
        self.assertEqual(frame.image_height, 100)
        self.assertEqual(len(frame.detections), 1)
        detection = frame.detections[0]
        self.assertEqual(detection.label, "damaged_cable")
        self.assertAlmostEqual(detection.bounding_box.x_min, 0.05)
        self.assertAlmostEqual(detection.bounding_box.y_max, 0.70)
        self.assertEqual(self.session.run_names, [
            "boxes_xyxy_normalized", "scores", "class_ids"
        ])
        self.assertEqual(self.session.feed["image_tensor"], "synthetic-tensor")
        inspection = evaluate_inspection(frame, minimum_confidence=0.5)
        self.assertEqual(inspection.risk, InspectionRisk.CRITICAL)

    def test_unmapped_class_is_not_assumed_safe(self):
        self.session.outputs = [
            [[0.1, 0.1, 0.5, 0.5]], [0.9], [5]
        ]
        frame = self.provider().inspect_image(
            self.image_path, domain=Domain.TELECOM, source_id="site-onnx-02",
            captured_at=self.captured_at,
        )
        self.assertEqual(frame.detections[0].label, "unmapped_class_5")
        inspection = evaluate_inspection(frame)
        self.assertEqual(inspection.risk, InspectionRisk.UNKNOWN)

    def test_model_checksum_and_output_shapes_are_enforced(self):
        expected = hashlib.sha256(self.model_path.read_bytes()).hexdigest()
        provider = self.provider(expected_sha256=expected)
        self.assertEqual(provider.model_sha256, expected)
        with self.assertRaises(ValueError):
            self.provider(expected_sha256="0" * 64)
        with self.assertRaises(ValueError):
            self.session.outputs = [
                [[1.2, 0.1, 0.5, 0.5]], [0.9], [0]
            ]
            self.provider().inspect_image(
                self.image_path, domain=Domain.TELECOM, source_id="site-onnx-03",
                captured_at=self.captured_at,
            )

    def test_low_confidence_detections_are_filtered_and_batch_dimension_is_supported(self):
        self.session.outputs = [
            [[
                [0.05, 0.05, 0.25, 0.25],
                [0.20, 0.20, 0.80, 0.80],
            ]],
            [[0.95, 0.10]],
            [[0, 0]],
        ]
        frame = self.provider().inspect_image(
            self.image_path, domain=Domain.TELECOM, source_id="site-onnx-04",
            captured_at=self.captured_at, minimum_confidence=0.5,
        )
        self.assertEqual(len(frame.detections), 1)
        self.assertAlmostEqual(frame.detections[0].confidence, 0.95)

    def test_invalid_paths_times_and_model_output_contract_fail_closed(self):
        with self.assertRaises(ValueError):
            ONNXDetectorProvider(self.image_path, session_factory=lambda _p: self.session)
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                "https://example.invalid/frame.jpg", domain=Domain.TELECOM,
                source_id="site-onnx-05", captured_at=self.captured_at,
            )
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                self.image_path, domain=Domain.TELECOM, source_id="site-onnx-05",
                captured_at=datetime.now(),
            )
        self.session.outputs = [
            [[0.5, 0.5, 0.4, 0.8]], [0.95], [0]
        ]
        with self.assertRaises(ValueError):
            self.provider().inspect_image(
                self.image_path, domain=Domain.TELECOM, source_id="site-onnx-06",
                captured_at=self.captured_at,
            )


if __name__ == "__main__":
    unittest.main()
