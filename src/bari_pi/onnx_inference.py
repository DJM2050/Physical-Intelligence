"""Model-neutral ONNX Runtime detector adapter for BARI PI inspection contracts.

The provider expects a documented normalized-output contract so that the
inference runtime is decoupled from a particular model-training framework.
Model artifacts and datasets remain independently licensed and governed.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import math
from pathlib import Path
import uuid
from typing import Any, Callable

from .core import Domain
from .vision import BoundingBox, Detection, InspectionFrame


class ONNXDetectorProvider:
    """Execute a local ONNX model using the BARI normalized detector contract."""

    ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

    def __init__(
        self,
        model_path: str | Path,
        *,
        session_factory: Callable[[str], Any] | None = None,
        label_map: dict[int, str] | None = None,
        expected_sha256: str | None = None,
        output_names: dict[str, str] | None = None,
        input_size: tuple[int, int] | None = None,
        image_preprocessor: Callable[[Path, int, int, str], tuple[Any, int, int]] | None = None,
        max_image_bytes: int = 50 * 1024 * 1024,
    ):
        path = Path(model_path).expanduser()
        if path.suffix.lower() != ".onnx":
            raise ValueError("model_path must reference a local .onnx file")
        try:
            self.model_path = path.resolve(strict=True)
        except OSError as exc:
            raise ValueError("ONNX model file does not exist or cannot be resolved") from exc
        if not self.model_path.is_file() or self.model_path.stat().st_size <= 0:
            raise ValueError("ONNX model must be a non-empty regular file")
        if isinstance(max_image_bytes, bool) or not isinstance(max_image_bytes, int) or not 1 <= max_image_bytes <= 500 * 1024 * 1024:
            raise ValueError("max_image_bytes must be between 1 byte and 500 MiB")
        self.max_image_bytes = max_image_bytes
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(ch not in "0123456789abcdefABCDEF" for ch in expected_sha256)
        ):
            raise ValueError("expected_sha256 must be a 64-character hexadecimal digest")
        digest = sha256()
        with self.model_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        self.model_sha256 = digest.hexdigest()
        if expected_sha256 and self.model_sha256.casefold() != expected_sha256.casefold():
            raise ValueError("ONNX model SHA-256 does not match expected_sha256")

        if session_factory is None:
            try:
                import onnxruntime as ort
            except ImportError as exc:
                raise RuntimeError("Install the optional [vision-onnx] extra to run ONNX inference") from exc
            session_factory = ort.InferenceSession
        self.session = session_factory(str(self.model_path))
        inputs = self.session.get_inputs()
        if len(inputs) != 1:
            raise ValueError("the BARI ONNX detector contract requires exactly one model input")
        model_input = inputs[0]
        self.input_name = model_input.name
        self.input_layout, inferred_width, inferred_height = self._read_input_shape(model_input.shape)
        if input_size is None:
            self.input_width, self.input_height = inferred_width, inferred_height
        else:
            if (
                not isinstance(input_size, tuple) or len(input_size) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) or not 32 <= v <= 4096 for v in input_size)
            ):
                raise ValueError("input_size must be a (width, height) tuple with dimensions from 32 to 4096")
            self.input_width, self.input_height = input_size
            if inferred_width is not None and inferred_width != self.input_width:
                raise ValueError("input_size width conflicts with the static ONNX model input")
            if inferred_height is not None and inferred_height != self.input_height:
                raise ValueError("input_size height conflicts with the static ONNX model input")
        declared = {item.name for item in self.session.get_outputs()}
        names = output_names or {
            "boxes": "boxes_xyxy_normalized",
            "scores": "scores",
            "class_ids": "class_ids",
        }
        if set(names) != {"boxes", "scores", "class_ids"} or any(
            not isinstance(value, str) or not value.strip() for value in names.values()
        ):
            raise ValueError("output_names must map boxes, scores and class_ids to non-empty output names")
        if not set(names.values()).issubset(declared):
            raise ValueError("ONNX model is missing required BARI detector output tensors")
        self.output_names = names
        self.label_map: dict[int, str] = {}
        for class_id, label in (label_map or {}).items():
            if isinstance(class_id, bool) or not isinstance(class_id, int) or class_id < 0:
                raise ValueError("label_map keys must be non-negative integer class IDs")
            if not isinstance(label, str) or not label.strip() or len(label) > 96:
                raise ValueError("label_map values must be non-empty labels up to 96 characters")
            self.label_map[class_id] = label.strip()
        self.image_preprocessor = image_preprocessor or self._preprocess_image
        self.model_version = f"sha256:{self.model_sha256[:16]}"

    @staticmethod
    def _read_input_shape(shape: Any) -> tuple[str, int | None, int | None]:
        if not isinstance(shape, (list, tuple)) or len(shape) != 4:
            raise ValueError("model input must be a four-dimensional batched image tensor")
        if shape[0] not in (1, "1", None, "batch", "N"):
            raise ValueError("model input batch dimension must be one or dynamic")
        if shape[1] == 3:
            layout = "NCHW"
            height, width = shape[2], shape[3]
        elif shape[3] == 3:
            layout = "NHWC"
            height, width = shape[1], shape[2]
        else:
            raise ValueError("model input must expose three RGB channels in NCHW or NHWC layout")
        width_value = width if isinstance(width, int) and not isinstance(width, bool) and width > 0 else None
        height_value = height if isinstance(height, int) and not isinstance(height, bool) and height > 0 else None
        if width_value is not None and width_value > 4096 or height_value is not None and height_value > 4096:
            raise ValueError("static ONNX model dimensions cannot exceed 4096 pixels")
        if (width_value is None) != (height_value is None):
            raise ValueError("model must declare both static spatial dimensions or both dynamic dimensions")
        if width_value is None:
            width_value, height_value = 640, 640
        return layout, width_value, height_value

    @staticmethod
    def _preprocess_image(path: Path, width: int, height: int, layout: str) -> tuple[Any, int, int]:
        try:
            import numpy as np
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError("Install the optional [vision-onnx] extra for image preprocessing") from exc
        with Image.open(path) as source:
            original_width, original_height = source.size
            image = source.convert("RGB").resize((width, height), Image.Resampling.BILINEAR)
            pixels = np.asarray(image, dtype=np.float32) / 255.0
        if layout == "NCHW":
            tensor = np.transpose(pixels, (2, 0, 1))[None, ...]
        else:
            tensor = pixels[None, ...]
        return tensor, original_width, original_height

    @staticmethod
    def _to_list(value: Any) -> list:
        if hasattr(value, "detach"):
            value = value.detach()
        if hasattr(value, "cpu"):
            value = value.cpu()
        if hasattr(value, "tolist"):
            value = value.tolist()
        return value

    @staticmethod
    def _unbatch_rows(value: list) -> list:
        if (
            isinstance(value, list) and len(value) == 1
            and isinstance(value[0], list) and value[0]
            and isinstance(value[0][0], list)
        ):
            return value[0]
        return value

    @staticmethod
    def _flatten_numeric(value: list) -> list:
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
            value = value[0]
        if not isinstance(value, list):
            raise ValueError("model output tensor must be a list-like array")
        flattened = []
        for item in value:
            if isinstance(item, list):
                if len(item) != 1:
                    raise ValueError("model score and class ID outputs must be one-dimensional")
                item = item[0]
            flattened.append(item)
        return flattened

    def inspect_image(
        self,
        image_path: str | Path,
        *,
        domain: Domain,
        source_id: str,
        captured_at: datetime,
        minimum_confidence: float = 0.40,
    ) -> InspectionFrame:
        if not isinstance(domain, Domain):
            raise ValueError("domain must be a BARI PI Domain")
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise ValueError("captured_at must include a timezone offset")
        if not math.isfinite(minimum_confidence) or not 0.0 <= minimum_confidence <= 1.0:
            raise ValueError("minimum_confidence must be finite and between 0 and 1")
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
        tensor, original_width, original_height = self.image_preprocessor(
            image, self.input_width, self.input_height, self.input_layout
        )
        if (
            isinstance(original_width, bool) or isinstance(original_height, bool)
            or not isinstance(original_width, int) or not isinstance(original_height, int)
            or not 1 <= original_width <= 20_000 or not 1 <= original_height <= 20_000
        ):
            raise ValueError("image preprocessor returned invalid source image dimensions")

        names = [self.output_names["boxes"], self.output_names["scores"], self.output_names["class_ids"]]
        raw_outputs = self.session.run(names, {self.input_name: tensor})
        if not isinstance(raw_outputs, (list, tuple)) or len(raw_outputs) != 3:
            raise ValueError("ONNX session returned an invalid detector output structure")
        output_map = dict(zip(names, raw_outputs))
        boxes = self._unbatch_rows(self._to_list(output_map[self.output_names["boxes"]]))
        scores = self._flatten_numeric(self._to_list(output_map[self.output_names["scores"]]))
        class_ids = self._flatten_numeric(self._to_list(output_map[self.output_names["class_ids"]]))
        if not isinstance(boxes, list):
            raise ValueError("boxes output must be a list of normalized xyxy boxes")
        if not (len(boxes) == len(scores) == len(class_ids)) or len(boxes) > 500:
            raise ValueError("model output counts are inconsistent or exceed 500 detections")

        detections: list[Detection] = []
        for coordinates, confidence, class_value in zip(boxes, scores, class_ids):
            if not isinstance(coordinates, list) or len(coordinates) != 4:
                raise ValueError("boxes output must contain four normalized xyxy coordinates")
            try:
                x_min, y_min, x_max, y_max = (float(item) for item in coordinates)
                score = float(confidence)
                class_number_float = float(class_value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("ONNX detector output contains non-numeric values") from exc
            if not all(math.isfinite(item) for item in (x_min, y_min, x_max, y_max, score, class_number_float)):
                raise ValueError("ONNX detector output contains non-finite values")
            if not class_number_float.is_integer() or class_number_float < 0:
                raise ValueError("class_ids output must contain non-negative integer IDs")
            if not 0.0 <= x_min < x_max <= 1.0 or not 0.0 <= y_min < y_max <= 1.0:
                raise ValueError("boxes_xyxy_normalized coordinates must be ordered within 0 to 1")
            if not 0.0 <= score <= 1.0:
                raise ValueError("scores output values must be between 0 and 1")
            if score < minimum_confidence:
                continue
            class_number = int(class_number_float)
            label = self.label_map.get(class_number, f"unmapped_class_{class_number}")
            detections.append(Detection(
                label=label,
                confidence=score,
                bounding_box=BoundingBox(x_min=x_min, y_min=y_min, x_max=x_max, y_max=y_max),
            ))

        frame = InspectionFrame(
            frame_id=str(uuid.uuid4()),
            domain=domain,
            source_id=source_id,
            captured_at=captured_at,
            image_width=original_width,
            image_height=original_height,
            model_id="onnx-runtime-detector",
            model_version=self.model_version,
            detections=tuple(detections),
        )
        frame.validate()
        return frame
