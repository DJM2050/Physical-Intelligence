import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bari_pi.core import Domain
from bari_pi.vision import BoundingBox
from bari_pi.vision_eval import (
    GroundTruthDetection,
    PredictedDetection,
    evaluate_detections,
    evaluate_manifest,
    intersection_over_union,
)
from bari_pi.vision_eval_cli import main
from bari_pi.vision_gates import apply_evaluation_gate, validate_gate_config


BOX = BoundingBox(0.1, 0.1, 0.5, 0.5)
OTHER = BoundingBox(0.55, 0.55, 0.9, 0.9)


class VisionEvaluationTests(unittest.TestCase):
    def truth(self, frame="frame-1", label="corrosion", box=BOX):
        return GroundTruthDetection(frame, label, box)

    def prediction(self, frame="frame-1", label="corrosion", confidence=0.9, box=BOX):
        return PredictedDetection(frame, label, confidence, box)

    def test_perfect_matches_produce_unit_metrics_and_ap(self):
        report = evaluate_detections(
            dataset_id="validation-split",
            domain=Domain.TELECOM,
            model_id="detector",
            model_version="1.2.0",
            ground_truth=[self.truth(), self.truth("frame-2")],
            predictions=[self.prediction(), self.prediction("frame-2", confidence=0.8)],
        )
        self.assertEqual(report.true_positives, 2)
        self.assertEqual(report.false_positives, 0)
        self.assertEqual(report.false_negatives, 0)
        self.assertEqual(report.micro_precision, 1.0)
        self.assertEqual(report.micro_recall, 1.0)
        self.assertEqual(report.micro_f1, 1.0)
        self.assertEqual(report.macro_average_precision, 1.0)
        self.assertEqual(report.per_class[0].average_precision, 1.0)

    def test_one_to_one_matching_prevents_duplicate_true_positives(self):
        report = evaluate_detections(
            dataset_id="dedup",
            domain=Domain.FACILITIES,
            model_id="detector",
            model_version="1",
            ground_truth=[self.truth()],
            predictions=[
                self.prediction(confidence=0.99),
                self.prediction(confidence=0.75),
            ],
        )
        self.assertEqual(report.true_positives, 1)
        self.assertEqual(report.false_positives, 1)
        self.assertEqual(report.false_negatives, 0)
        self.assertEqual(report.micro_precision, 0.5)
        self.assertEqual(report.micro_recall, 1.0)
        self.assertEqual(report.micro_f1, 2 / 3)

    def test_class_mismatch_is_one_false_positive_and_one_false_negative(self):
        report = evaluate_detections(
            dataset_id="class-mismatch",
            domain=Domain.ROBOTICS,
            model_id="detector",
            model_version="1",
            ground_truth=[self.truth(label="obstacle")],
            predictions=[self.prediction(label="person_in_restricted_zone")],
        )
        self.assertEqual(report.true_positives, 0)
        self.assertEqual(report.false_positives, 1)
        self.assertEqual(report.false_negatives, 1)
        self.assertEqual(report.micro_precision, 0.0)
        self.assertEqual(report.micro_recall, 0.0)
        self.assertEqual(report.micro_f1, 0.0)
        self.assertEqual({item.label for item in report.per_class}, {"obstacle", "person_in_restricted_zone"})

    def test_confidence_filtering_and_false_positive_ap(self):
        report = evaluate_detections(
            dataset_id="thresholded",
            domain=Domain.TELECOM,
            model_id="detector",
            model_version="1",
            ground_truth=[self.truth()],
            predictions=[
                self.prediction(confidence=0.95),
                self.prediction(frame="other-frame", confidence=0.99),
                self.prediction(confidence=0.20),
            ],
            minimum_confidence=0.40,
        )
        self.assertEqual(report.raw_prediction_count, 3)
        self.assertEqual(report.evaluated_prediction_count, 2)
        self.assertEqual(report.filtered_prediction_count, 1)
        self.assertEqual(report.true_positives, 1)
        self.assertEqual(report.false_positives, 1)
        self.assertAlmostEqual(report.per_class[0].average_precision, 0.5, places=2)

    def test_iou_exact_disjoint_and_partial(self):
        self.assertEqual(intersection_over_union(BOX, BOX), 1.0)
        self.assertEqual(intersection_over_union(BOX, OTHER), 0.0)
        self.assertGreater(intersection_over_union(BOX, BoundingBox(0.2, 0.2, 0.6, 0.6)), 0.0)

    def test_empty_dataset_and_no_ground_truth_are_explicit(self):
        empty = evaluate_detections(
            dataset_id="empty", domain=Domain.ROBOTICS, model_id="m", model_version="1",
            ground_truth=[], predictions=[],
        )
        self.assertEqual(empty.per_class, ())
        self.assertIsNone(empty.micro_recall)
        self.assertIsNone(empty.micro_f1)
        self.assertIsNone(empty.macro_average_precision)

        prediction_only = evaluate_detections(
            dataset_id="prediction-only", domain=Domain.ROBOTICS, model_id="m", model_version="1",
            ground_truth=[], predictions=[self.prediction()],
        )
        self.assertEqual(prediction_only.false_positives, 1)
        self.assertIsNone(prediction_only.micro_recall)
        self.assertIsNone(prediction_only.per_class[0].average_precision)

    def test_rejects_invalid_thresholds_bounds_and_unbounded_input(self):
        base = dict(
            dataset_id="d", domain=Domain.TELECOM, model_id="m", model_version="1",
            ground_truth=[], predictions=[],
        )
        for kwargs in (
            {"iou_threshold": 0.0},
            {"iou_threshold": 1.1},
            {"minimum_confidence": float("nan")},
            {"minimum_confidence": True},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                evaluate_detections(**base, **kwargs)
        with self.assertRaises(ValueError):
            evaluate_detections(**{**base, "ground_truth": [self.truth()] * 100_001})
        with self.assertRaises(ValueError):
            evaluate_detections(**{**base, "domain": "telecom"})

    def test_rejects_boolean_or_non_finite_box_values_and_bad_confidence(self):
        invalid_box = BoundingBox(True, 0.1, 0.5, 0.5)
        with self.assertRaises(ValueError):
            evaluate_detections(
                dataset_id="d", domain=Domain.TELECOM, model_id="m", model_version="1",
                ground_truth=[self.truth(box=invalid_box)], predictions=[],
            )
        with self.assertRaises(ValueError):
            evaluate_detections(
                dataset_id="d", domain=Domain.TELECOM, model_id="m", model_version="1",
                ground_truth=[], predictions=[self.prediction(confidence=float("inf"))],
            )

    def test_versioned_manifest_is_validated_and_scored(self):
        manifest = {
            "schema_version": 1,
            "dataset_id": "manifest-01",
            "domain": "telecom",
            "model_id": "manifest-model",
            "model_version": "2",
            "model_artifact_sha256": "b" * 64,
            "ground_truth": [{
                "frame_id": "frame-1", "label": "corrosion",
                "bounding_box": {"x_min": 0.1, "y_min": 0.1, "x_max": 0.5, "y_max": 0.5},
            }],
            "predictions": [{
                "frame_id": "frame-1", "label": "corrosion", "confidence": 0.9,
                "bounding_box": {"x_min": 0.1, "y_min": 0.1, "x_max": 0.5, "y_max": 0.5},
            }],
        }
        report = evaluate_manifest(manifest)
        self.assertEqual(report.dataset_id, "manifest-01")
        self.assertEqual(report.domain, "telecom")
        self.assertEqual(report.model_artifact_sha256, "b" * 64)
        self.assertEqual(report.micro_f1, 1.0)
        with self.assertRaises(ValueError):
            evaluate_manifest({**manifest, "unexpected": "field"})
        with self.assertRaises(ValueError):
            evaluate_manifest({**manifest, "schema_version": True})
        with self.assertRaises(ValueError):
            evaluate_manifest({**manifest, "model_artifact_sha256": "not-a-digest"})
        with self.assertRaises(ValueError):
            evaluate_manifest({**manifest, "predictions": [{
                "frame_id": "frame-1", "label": "corrosion", "confidence": float("nan"),
                "bounding_box": {"x_min": 0.1, "y_min": 0.1, "x_max": 0.5, "y_max": 0.5},
            }]})

    def test_cli_evaluates_example_manifest_and_writes_report(self):
        root = Path(__file__).resolve().parents[1]
        example = root / "examples" / "vision-evaluation" / "telecom-mini.json"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.json"
            with patch("sys.argv", [
                "bari-pi-eval-vision", "--input", str(example), "--output", str(output),
                "--iou-threshold", "0.5", "--minimum-confidence", "0.4",
            ]):
                self.assertEqual(main(), 0)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["dataset_id"], "synthetic-telecom-inspection-v1")
            self.assertEqual(report["true_positives"], 3)
            self.assertEqual(report["false_positives"], 1)
            self.assertEqual(report["false_negatives"], 0)
            self.assertEqual(report["filtered_prediction_count"], 1)
            self.assertFalse(report["model_artifact_verification"]["verified"])

    def test_quality_gate_passes_global_and_per_class_requirements(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "examples" / "vision-evaluation" / "telecom-mini.json").read_text(encoding="utf-8"))
        report = evaluate_manifest(manifest, minimum_confidence=0.4)
        gate_path = root / "examples" / "vision-evaluation" / "telecom-mini.gate.json"
        gate = json.loads(gate_path.read_text(encoding="utf-8"))
        result = apply_evaluation_gate(report, gate)
        self.assertTrue(result["gate_passed"], result)
        self.assertEqual(result["failure_count"], 0)
        self.assertGreaterEqual(result["constraints_checked"], 10)

    def test_quality_gate_fails_when_global_or_class_threshold_is_not_met(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "examples" / "vision-evaluation" / "telecom-mini.json").read_text(encoding="utf-8"))
        report = evaluate_manifest(manifest, minimum_confidence=0.4)
        result = apply_evaluation_gate(report, {
            "schema_version": 1,
            "minimum_micro_precision": 0.90,
            "per_class": {"unseen_class": {"minimum_recall": 0.8}},
        })
        self.assertFalse(result["gate_passed"])
        self.assertEqual(result["failure_count"], 2)
        self.assertTrue(all(item["observed"] is None or item["observed"] < item["minimum"] for item in result["results"] if not item["passed"]))

    def test_quality_gate_fails_closed_for_no_ground_truth_or_missing_classes(self):
        empty = evaluate_detections(
            dataset_id="empty", domain=Domain.ROBOTICS, model_id="m", model_version="1",
            ground_truth=[], predictions=[],
        )
        no_support = apply_evaluation_gate(empty, {
            "schema_version": 1,
            "minimum_micro_recall": 0.0,
            "minimum_macro_average_precision": 0.0,
            "minimum_support_per_class": 1,
            "per_class": {"obstacle": {"minimum_average_precision": 0.0}},
        })
        self.assertFalse(no_support["gate_passed"])
        self.assertEqual(no_support["failure_count"], 4)
        self.assertTrue(any(item["metric"] == "class_support" and not item["passed"] for item in no_support["results"]))

    def test_quality_gate_configuration_is_strict_and_bounded(self):
        invalid_configs = [
            {"schema_version": True, "minimum_micro_precision": 0.5},
            {"schema_version": 1},
            {"schema_version": 1, "unexpected": 0.5, "minimum_micro_precision": 0.5},
            {"schema_version": 1, "minimum_micro_precision": True},
            {"schema_version": 1, "minimum_micro_precision": float("nan")},
            {"schema_version": 1, "minimum_support_per_class": True},
            {"schema_version": 1, "per_class": {" corrosion ": {"minimum_f1": 0.5}, "corrosion": {"minimum_f1": 0.6}}},
            {"schema_version": 1, "per_class": {"corrosion": {"unknown_metric": 0.5}}},
        ]
        for config in invalid_configs:
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_gate_config(config)

    def test_cli_writes_report_and_returns_three_when_quality_gate_fails(self):
        root = Path(__file__).resolve().parents[1]
        example = root / "examples" / "vision-evaluation" / "telecom-mini.json"
        with tempfile.TemporaryDirectory() as tmp:
            gate_path = Path(tmp) / "failing-gate.json"
            gate_path.write_text(json.dumps({
                "schema_version": 1,
                "minimum_micro_precision": 0.99
            }), encoding="utf-8")
            output = Path(tmp) / "failed-report.json"
            with patch("sys.argv", [
                "bari-pi-eval-vision", "--input", str(example),
                "--gate-config", str(gate_path), "--output", str(output),
                "--minimum-confidence", "0.4",
            ]):
                self.assertEqual(main(), 3)
            self.assertTrue(output.is_file())
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertFalse(report["evaluation_gate"]["gate_passed"])
            self.assertEqual(report["evaluation_gate"]["failure_count"], 1)

    def test_cli_quality_gate_passes_and_invalid_gate_is_processing_error(self):
        root = Path(__file__).resolve().parents[1]
        example = root / "examples" / "vision-evaluation" / "telecom-mini.json"
        passing_gate = root / "examples" / "vision-evaluation" / "telecom-mini.gate.json"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "passing-report.json"
            with patch("sys.argv", [
                "bari-pi-eval-vision", "--input", str(example),
                "--gate-config", str(passing_gate), "--output", str(output),
                "--minimum-confidence", "0.4",
            ]):
                self.assertEqual(main(), 0)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(report["evaluation_gate"]["gate_passed"])

            invalid_gate = Path(tmp) / "invalid-gate.json"
            invalid_gate.write_text('{"schema_version": 1, "unknown": true}', encoding="utf-8")
            with patch("sys.argv", [
                "bari-pi-eval-vision", "--input", str(example),
                "--gate-config", str(invalid_gate), "--output", str(Path(tmp) / "invalid.json"),
            ]):
                self.assertEqual(main(), 2)

    def test_cli_verifies_model_artifact_bytes_and_rejects_mismatch(self):
        root = Path(__file__).resolve().parents[1]
        example = root / "examples" / "vision-evaluation" / "telecom-mini.json"
        manifest = json.loads(example.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            model_path = Path(tmp) / "detector.onnx"
            model_bytes = b"synthetic model bytes for provenance verification"
            model_path.write_bytes(model_bytes)
            manifest["model_artifact_sha256"] = hashlib.sha256(model_bytes).hexdigest()
            manifest_path = Path(tmp) / "manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            output = Path(tmp) / "verified.json"
            with patch("sys.argv", [
                "bari-pi-eval-vision", "--input", str(manifest_path),
                "--model-artifact", str(model_path), "--output", str(output),
            ]):
                self.assertEqual(main(), 0)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(report["model_artifact_verification"]["verified"])
            self.assertEqual(report["model_artifact_verification"]["sha256"], manifest["model_artifact_sha256"])
            self.assertEqual(report["model_artifact_verification"]["size_bytes"], len(model_bytes))

            model_path.write_bytes(b"different model bytes")
            with patch("sys.argv", [
                "bari-pi-eval-vision", "--input", str(manifest_path),
                "--model-artifact", str(model_path), "--output", str(Path(tmp) / "mismatch.json"),
            ]):
                self.assertEqual(main(), 2)
            self.assertFalse((Path(tmp) / "mismatch.json").exists())

    def test_cli_rejects_oversized_and_invalid_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text("{invalid", encoding="utf-8")
            with patch("sys.argv", ["bari-pi-eval-vision", "--input", str(path)]):
                self.assertEqual(main(), 2)


if __name__ == "__main__":
    unittest.main()
