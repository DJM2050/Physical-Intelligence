"""Optional local Ultralytics YOLO adapter for BARI PI inspection contracts.

No weights are downloaded. Callers must provision and trust a local model artifact.
This module performs inference only; BARI PI rules remain a separate step.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import math
import numbers
from pathlib import Path
import uuid
from typing import Any, Callable

from .core import Domain
from .vision import BoundingBox, Detection, InspectionFrame


class YOLODetectorProvider:
    """Run a local Ultralytics model and normalize boxes into an InspectionFrame."""

    ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
    ALLOWED_WEIGHT_SUFFIXES = {".pt", ".onnx"}

    def __init__(
        self,
        weights_path: str | Path,
        *,
        model_factory: Callable[[str], Any] | None = None,
        label_map: dict[str, str] | None = None,
        expected_sha256: str | None = None,
        max_image_bytes: int = 50 * 1024 * 1024,
    ):
        path = Path(weights_path).expanduser()
        if path.suffix.lower() not in self.ALLOWED_WEIGHT_SUFFIXES:
            raise ValueError("weights must be a local .pt or .onnx model file")
        try:
            self.weights_path = path.resolve(strict=True)
        except OSError as exc:
            raise ValueError("model weights file does not exist or cannot be resolved") from exc
        if not self.weights_path.is_file() or self.weights_path.stat().st_size <= 0:
            raise ValueError("model weights must be a non-empty regular file")
        if isinstance(max_image_bytes, bool) or not isinstance(max_image_bytes, int) or not 1 <= max_image_bytes <= 500 * 1024 * 1024:
            raise ValueError("max_image_bytes must be between 1 byte and 500 MiB")
        self.max_image_bytes = max_image_bytes
        normalized_map: dict[str, str] = {}
        for source_label, target_label in (label_map or {}).items():
            if (
                not isinstance(source_label, str) or not source_label.strip()
                or not isinstance(target_label, str) or not target_label.strip()
                or len(source_label) > 96 or len(target_label) > 96
            ):
                raise ValueError("label_map entries must contain non-empty labels up to 96 characters")
            normalized_map[source_label] = target_label
        self.label_map = normalized_map
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(character not in "0123456789abcdefABCDEF" for character in expected_sha256)
        ):
            raise ValueError("expected_sha256 must be a 64-character hexadecimal digest")
        digest = sha256()
        with self.weights_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        actual_sha256 = digest.hexdigest()
        if expected_sha256 is not None and actual_sha256.casefold() != expected_sha256.casefold():
            raise ValueError("model file SHA-256 does not match expected_sha256")
        self.model_sha256 = actual_sha256
        self.model_version = f"sha256:{actual_sha256[:16]}"

        if model_factory is None:
            try:
                from ultralytics import YOLO
            except ImportError as exc:
                raise RuntimeError(
                    "Install the optional vision extra to use local YOLO inference"
                ) from exc
            model_factory = YOLO
        self.model = model_factory(str(self.weights_path))

    @staticmethod
    def _to_list(value: Any) -> list:
        if hasattr(value, "cpu"):
            value = value.cpu()
        if hasattr(value, "tolist"):
            value = value.tolist()
        return list(value)

    @staticmethod
    def _resolve_label(names: Any, class_id: int) -> str:
        if isinstance(names, dict):
            label = names.get(class_id, names.get(str(class_id)))
        elif isinstance(names, (list, tuple)) and 0 <= class_id < len(names):
            label = names[class_id]
        else:
            label = None
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"model output contains an unknown class ID: {class_id}")
        return label.strip()

    def inspect_image(
        self,
        image_path: str | Path,
        *,
        domain: Domain,
        source_id: str,
        captured_at: datetime,
        minimum_confidence: float = 0.40,
        image_size: int = 640,
        device: str | None = None,
    ) -> InspectionFrame:
        """Infer one local image and return normalized, validated detector metadata."""
        if not isinstance(domain, Domain):
            raise ValueError("domain must be a BARI PI Domain")
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise ValueError("captured_at must include a timezone offset")
        if not math.isfinite(minimum_confidence) or not 0.0 <= minimum_confidence <= 1.0:
            raise ValueError("minimum_confidence must be finite and between 0 and 1")
        if isinstance(image_size, bool) or not isinstance(image_size, int) or not 128 <= image_size <= 2048:
            raise ValueError("image_size must be an integer between 128 and 2048")
        path = Path(image_path).expanduser()
        try:
            image = path.resolve(strict=True)
        except OSError as exc:
            raise ValueError("image file does not exist or cannot be resolved") from exc
        if not image.is_file() or image.suffix.lower() not in self.ALLOWED_IMAGE_SUFFIXES:
            raise ValueError("image must be a supported local image file")
        size_bytes = image.stat().st_size
        if size_bytes <= 0 or size_bytes > self.max_image_bytes:
            raise ValueError("image file is empty or exceeds the configured byte limit")

        options = {
            "source": str(image),
            "conf": float(minimum_confidence),
            "imgsz": image_size,
            "verbose": False,
            "save": False,
            "stream": False,
        }
        if device is not None:
            if not isinstance(device, str) or not device.strip() or len(device) > 32:
                raise ValueError("device must be a non-empty local inference device identifier")
            options["device"] = device
        predictions = self.model.predict(**options)
        if not isinstance(predictions, (list, tuple)) or len(predictions) != 1:
            raise ValueError("single-image inference must return exactly one result")
        result = predictions[0]
        try:
            image_height, image_width = result.orig_shape
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("model result is missing original image dimensions") from exc
        if (
            isinstance(image_width, bool) or isinstance(image_height, bool)
            or not isinstance(image_width, numbers.Integral)
            or not isinstance(image_height, numbers.Integral)
            or not 1 <= int(image_width) <= 20_000 or not 1 <= int(image_height) <= 20_000
        ):
            raise ValueError("model returned unsupported image dimensions")

        image_width = int(image_width)
        image_height = int(image_height)
        boxes = getattr(result, "boxes", None)
        detections: list[Detection] = []
        if boxes is not None:
            coordinates = self._to_list(boxes.xyxy)
            confidences = self._to_list(boxes.conf)
            classes = self._to_list(boxes.cls)
            if not (len(coordinates) == len(confidences) == len(classes)):
                raise ValueError("model returned inconsistent box, confidence and class counts")
            if len(coordinates) > 500:
                raise ValueError("model returned more than 500 detections for one image")
            names = getattr(result, "names", getattr(self.model, "names", {}))
            for xyxy, confidence, class_value in zip(coordinates, confidences, classes):
                if len(xyxy) != 4:
                    raise ValueError("model returned a malformed xyxy bounding box")
                try:
                    x_min, y_min, x_max, y_max = (float(value) for value in xyxy)
                    score = float(confidence)
                    class_numeric = float(class_value)
                    if not math.isfinite(class_numeric) or not class_numeric.is_integer():
                        raise ValueError("model returned a non-integer class ID")
                    class_number = int(class_numeric)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("model returned non-numeric detection output") from exc
                if not math.isfinite(score) or not all(
                    math.isfinite(value) for value in (x_min, y_min, x_max, y_max)
                ):
                    raise ValueError("model returned non-finite detection output")
                raw_label = self._resolve_label(names, class_number)
                label = self.label_map.get(raw_label, raw_label)
                detections.append(Detection(
                    label=label,
                    confidence=score,
                    bounding_box=BoundingBox(
                        x_min=x_min / image_width,
                        y_min=y_min / image_height,
                        x_max=x_max / image_width,
                        y_max=y_max / image_height,
                    ),
                ))

        frame = InspectionFrame(
            frame_id=str(uuid.uuid4()),
            domain=domain,
            source_id=source_id,
            captured_at=captured_at,
            image_width=image_width,
            image_height=image_height,
            model_id="ultralytics-yolo",
            model_version=self.model_version,
            detections=tuple(detections),
        )
        frame.validate()
        return frame
