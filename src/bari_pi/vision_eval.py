"""Offline detector evaluation for BARI Physical Intelligence.

Consumes normalized predictions and ground-truth boxes exported by a detector
pipeline. It does not load images, run inference or infer physical safety.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import re
from typing import Any, Sequence

from .core import Domain
from .vision import BoundingBox


MAX_GROUND_TRUTH = 100_000
MAX_PREDICTIONS = 200_000
MAX_FRAME_ID = 128
MAX_LABEL = 96


@dataclass(frozen=True)
class GroundTruthDetection:
    frame_id: str
    label: str
    bounding_box: BoundingBox


@dataclass(frozen=True)
class PredictedDetection:
    frame_id: str
    label: str
    confidence: float
    bounding_box: BoundingBox


@dataclass(frozen=True)
class VisionClassMetrics:
    label: str
    support: int
    predictions: int
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float | None
    f1: float | None
    average_precision: float | None


@dataclass(frozen=True)
class VisionEvaluationReport:
    schema_version: int
    dataset_id: str
    domain: str
    model_id: str
    model_version: str
    model_artifact_sha256: str | None
    iou_threshold: float
    minimum_confidence: float
    frame_count: int
    ground_truth_count: int
    raw_prediction_count: int
    evaluated_prediction_count: int
    filtered_prediction_count: int
    true_positives: int
    false_positives: int
    false_negatives: int
    micro_precision: float
    micro_recall: float | None
    micro_f1: float | None
    macro_average_precision: float | None
    classes_with_ground_truth: int
    per_class: tuple[VisionClassMetrics, ...]
    interpretation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _valid_text(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{field} must be a non-empty string up to {maximum} characters")
    return value.strip()


def _valid_box(box: BoundingBox) -> None:
    if not isinstance(box, BoundingBox):
        raise ValueError("bounding_box must be a BoundingBox")
    for coordinate in (box.x_min, box.y_min, box.x_max, box.y_max):
        if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)):
            raise ValueError("bounding-box coordinates must be numeric, not boolean")
        if not math.isfinite(float(coordinate)):
            raise ValueError("bounding-box coordinates must be finite")
    box.validate()


def _valid_threshold(value: Any, field: str, *, allow_zero: bool) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite number")
    number = float(value)
    lower_valid = number >= 0.0 if allow_zero else number > 0.0
    if not lower_valid or number > 1.0:
        lower = "0" if allow_zero else "greater than 0"
        raise ValueError(f"{field} must be {lower} and at most 1")
    return number


def intersection_over_union(first: BoundingBox, second: BoundingBox) -> float:
    """Return IoU for two validated normalized boxes."""
    _valid_box(first)
    _valid_box(second)
    left = max(first.x_min, second.x_min)
    top = max(first.y_min, second.y_min)
    right = min(first.x_max, second.x_max)
    bottom = min(first.y_max, second.y_max)
    intersection_width = max(0.0, right - left)
    intersection_height = max(0.0, bottom - top)
    intersection = intersection_width * intersection_height
    first_area = (first.x_max - first.x_min) * (first.y_max - first.y_min)
    second_area = (second.x_max - second.x_min) * (second.y_max - second.y_min)
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def _average_precision(recall_values: list[float], precision_values: list[float]) -> float:
    """101-point interpolated AP, deterministic for the supplied confidence ranking."""
    interpolated = []
    for recall_threshold in (index / 100 for index in range(101)):
        candidates = [
            precision
            for recall, precision in zip(recall_values, precision_values)
            if recall >= recall_threshold
        ]
        interpolated.append(max(candidates, default=0.0))
    return sum(interpolated) / len(interpolated)


def evaluate_detections(
    *,
    dataset_id: str,
    domain: Domain,
    model_id: str,
    model_version: str,
    ground_truth: Sequence[GroundTruthDetection],
    predictions: Sequence[PredictedDetection],
    model_artifact_sha256: str | None = None,
    iou_threshold: float = 0.50,
    minimum_confidence: float = 0.0,
) -> VisionEvaluationReport:
    """Compute deterministic class metrics using one-to-one greedy IoU matching."""
    dataset_id = _valid_text(dataset_id, "dataset_id", 128)
    model_id = _valid_text(model_id, "model_id", 128)
    model_version = _valid_text(model_version, "model_version", 64)
    if model_artifact_sha256 is not None:
        model_artifact_sha256 = _valid_text(model_artifact_sha256, "model_artifact_sha256", 64).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", model_artifact_sha256):
            raise ValueError("model_artifact_sha256 must be a 64-character SHA-256 hex digest")
    if not isinstance(domain, Domain):
        raise ValueError("domain must be a supported BARI domain")
    iou_threshold = _valid_threshold(iou_threshold, "iou_threshold", allow_zero=False)
    minimum_confidence = _valid_threshold(minimum_confidence, "minimum_confidence", allow_zero=True)

    if not isinstance(ground_truth, Sequence) or isinstance(ground_truth, (str, bytes)):
        raise ValueError("ground_truth must be a sequence")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")
    if len(ground_truth) > MAX_GROUND_TRUTH or len(predictions) > MAX_PREDICTIONS:
        raise ValueError("evaluation input exceeds the configured detection limits")

    normalized_truth: list[GroundTruthDetection] = []
    normalized_predictions: list[PredictedDetection] = []
    frame_ids: set[str] = set()

    for item in ground_truth:
        if not isinstance(item, GroundTruthDetection):
            raise ValueError("ground_truth entries must be GroundTruthDetection values")
        frame_id = _valid_text(item.frame_id, "ground_truth.frame_id", MAX_FRAME_ID)
        label = _valid_text(item.label, "ground_truth.label", MAX_LABEL)
        _valid_box(item.bounding_box)
        normalized_truth.append(GroundTruthDetection(frame_id, label, item.bounding_box))
        frame_ids.add(frame_id)

    for item in predictions:
        if not isinstance(item, PredictedDetection):
            raise ValueError("predictions entries must be PredictedDetection values")
        frame_id = _valid_text(item.frame_id, "prediction.frame_id", MAX_FRAME_ID)
        label = _valid_text(item.label, "prediction.label", MAX_LABEL)
        confidence = _valid_threshold(item.confidence, "prediction.confidence", allow_zero=True)
        _valid_box(item.bounding_box)
        normalized_predictions.append(PredictedDetection(frame_id, label, confidence, item.bounding_box))
        frame_ids.add(frame_id)

    accepted_predictions = [
        (index, prediction)
        for index, prediction in enumerate(normalized_predictions)
        if prediction.confidence >= minimum_confidence
    ]
    classes = sorted(
        {item.label for item in normalized_truth}
        | {prediction.label for _index, prediction in accepted_predictions}
    )

    per_class: list[VisionClassMetrics] = []
    total_tp = total_fp = total_fn = 0
    ap_values: list[float] = []

    for label in classes:
        truth_by_frame: dict[str, list[GroundTruthDetection]] = {}
        for item in normalized_truth:
            if item.label == label:
                truth_by_frame.setdefault(item.frame_id, []).append(item)

        class_predictions = [
            (index, prediction)
            for index, prediction in accepted_predictions
            if prediction.label == label
        ]
        class_predictions.sort(key=lambda item: (-item[1].confidence, item[1].frame_id, item[0]))

        matched_by_frame: dict[str, set[int]] = {}
        true_positive_flags: list[int] = []
        false_positive_flags: list[int] = []
        for _index, prediction in class_predictions:
            candidates = truth_by_frame.get(prediction.frame_id, [])
            already_matched = matched_by_frame.setdefault(prediction.frame_id, set())
            best_index = -1
            best_iou = -1.0
            for candidate_index, candidate in enumerate(candidates):
                if candidate_index in already_matched:
                    continue
                score = intersection_over_union(prediction.bounding_box, candidate.bounding_box)
                if score > best_iou:
                    best_iou = score
                    best_index = candidate_index
            if best_index >= 0 and best_iou >= iou_threshold:
                already_matched.add(best_index)
                true_positive_flags.append(1)
                false_positive_flags.append(0)
            else:
                true_positive_flags.append(0)
                false_positive_flags.append(1)

        support = sum(len(values) for values in truth_by_frame.values())
        tp = sum(true_positive_flags)
        fp = sum(false_positive_flags)
        fn = support - tp
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / support if support else None
        f1 = (2 * precision * recall / (precision + recall)) if recall is not None and precision + recall else (
            0.0 if recall is not None else None
        )

        ap = None
        if support:
            cumulative_tp = cumulative_fp = 0
            recalls: list[float] = []
            precisions: list[float] = []
            for tp_flag, fp_flag in zip(true_positive_flags, false_positive_flags):
                cumulative_tp += tp_flag
                cumulative_fp += fp_flag
                recalls.append(cumulative_tp / support)
                precisions.append(cumulative_tp / (cumulative_tp + cumulative_fp))
            ap = _average_precision(recalls, precisions)
            ap_values.append(ap)

        per_class.append(VisionClassMetrics(
            label=label,
            support=support,
            predictions=len(class_predictions),
            true_positives=tp,
            false_positives=fp,
            false_negatives=fn,
            precision=precision,
            recall=recall,
            f1=f1,
            average_precision=ap,
        ))
        total_tp += tp
        total_fp += fp
        total_fn += fn

    micro_precision = total_tp / (total_tp + total_fp) if total_tp + total_fp else 0.0
    micro_recall = total_tp / (total_tp + total_fn) if total_tp + total_fn else None
    micro_f1 = (
        2 * micro_precision * micro_recall / (micro_precision + micro_recall)
        if micro_recall is not None and micro_precision + micro_recall
        else (0.0 if micro_recall is not None else None)
    )
    return VisionEvaluationReport(
        schema_version=1,
        dataset_id=dataset_id,
        domain=domain.value,
        model_id=model_id,
        model_version=model_version,
        model_artifact_sha256=model_artifact_sha256,
        iou_threshold=iou_threshold,
        minimum_confidence=minimum_confidence,
        frame_count=len(frame_ids),
        ground_truth_count=len(normalized_truth),
        raw_prediction_count=len(normalized_predictions),
        evaluated_prediction_count=len(accepted_predictions),
        filtered_prediction_count=len(normalized_predictions) - len(accepted_predictions),
        true_positives=total_tp,
        false_positives=total_fp,
        false_negatives=total_fn,
        micro_precision=micro_precision,
        micro_recall=micro_recall,
        micro_f1=micro_f1,
        macro_average_precision=sum(ap_values) / len(ap_values) if ap_values else None,
        classes_with_ground_truth=len(ap_values),
        per_class=tuple(per_class),
        interpretation=(
            "Offline detector-output evaluation using one-to-one greedy IoU matching and 101-point "
            "interpolated AP. It evaluates only the supplied labeled split and predictions; it does "
            "not establish generalization, calibrated confidence, operational readiness or physical safety."
        ),
    )


def evaluation_manifest_from_dict(document: Any) -> tuple[str, Domain, str, str, str, list[GroundTruthDetection], list[PredictedDetection]]:
    """Validate the bounded, versioned JSON evaluation manifest."""
    if not isinstance(document, dict):
        raise ValueError("manifest must be a JSON object")
    allowed = {"schema_version", "dataset_id", "domain", "model_id", "model_version", "model_artifact_sha256", "ground_truth", "predictions"}
    required = allowed
    if set(document) != required:
        missing = sorted(required - set(document))
        unknown = sorted(set(document) - allowed)
        raise ValueError(f"manifest keys are invalid; missing={missing}, unknown={unknown}")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise ValueError("schema_version must be integer 1")
    try:
        domain = Domain(document["domain"])
    except (TypeError, ValueError) as exc:
        raise ValueError("domain must be a supported BARI domain") from exc
    dataset_id = _valid_text(document["dataset_id"], "dataset_id", 128)
    model_id = _valid_text(document["model_id"], "model_id", 128)
    model_version = _valid_text(document["model_version"], "model_version", 64)
    model_artifact_sha256 = _valid_text(document["model_artifact_sha256"], "model_artifact_sha256", 64).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", model_artifact_sha256):
        raise ValueError("model_artifact_sha256 must be a 64-character SHA-256 hex digest")
    if not isinstance(document["ground_truth"], list) or not isinstance(document["predictions"], list):
        raise ValueError("ground_truth and predictions must be JSON arrays")
    if len(document["ground_truth"]) > MAX_GROUND_TRUTH or len(document["predictions"]) > MAX_PREDICTIONS:
        raise ValueError("manifest exceeds the configured detection limits")

    def parse_box(data: Any) -> BoundingBox:
        if not isinstance(data, dict) or set(data) != {"x_min", "y_min", "x_max", "y_max"}:
            raise ValueError("bounding_box must contain exactly x_min, y_min, x_max and y_max")
        box = BoundingBox(**data)
        _valid_box(box)
        return box

    truth: list[GroundTruthDetection] = []
    for item in document["ground_truth"]:
        if not isinstance(item, dict) or set(item) != {"frame_id", "label", "bounding_box"}:
            raise ValueError("ground-truth entries must contain exactly frame_id, label and bounding_box")
        truth.append(GroundTruthDetection(
            frame_id=_valid_text(item["frame_id"], "ground_truth.frame_id", MAX_FRAME_ID),
            label=_valid_text(item["label"], "ground_truth.label", MAX_LABEL),
            bounding_box=parse_box(item["bounding_box"]),
        ))

    predictions: list[PredictedDetection] = []
    for item in document["predictions"]:
        if not isinstance(item, dict) or set(item) != {"frame_id", "label", "confidence", "bounding_box"}:
            raise ValueError("prediction entries must contain exactly frame_id, label, confidence and bounding_box")
        confidence = _valid_threshold(item["confidence"], "prediction.confidence", allow_zero=True)
        predictions.append(PredictedDetection(
            frame_id=_valid_text(item["frame_id"], "prediction.frame_id", MAX_FRAME_ID),
            label=_valid_text(item["label"], "prediction.label", MAX_LABEL),
            confidence=confidence,
            bounding_box=parse_box(item["bounding_box"]),
        ))
    return dataset_id, domain, model_id, model_version, model_artifact_sha256, truth, predictions


def evaluate_manifest(
    document: Any,
    *,
    iou_threshold: float = 0.50,
    minimum_confidence: float = 0.0,
) -> VisionEvaluationReport:
    dataset_id, domain, model_id, model_version, model_artifact_sha256, truth, predictions = evaluation_manifest_from_dict(document)
    return evaluate_detections(
        dataset_id=dataset_id,
        domain=domain,
        model_id=model_id,
        model_version=model_version,
        model_artifact_sha256=model_artifact_sha256,
        ground_truth=truth,
        predictions=predictions,
        iou_threshold=iou_threshold,
        minimum_confidence=minimum_confidence,
    )
