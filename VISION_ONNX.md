# BARI PI — ONNX Runtime Vision Provider

## Recommended model-neutral inference path

BARI PI provides `ONNXDetectorProvider`, a detector adapter that executes a locally provisioned ONNX image model with ONNX Runtime and converts outputs into the shared `InspectionFrame` contract. ONNX Runtime is MIT-licensed according to the official Microsoft repository, which makes it a more suitable inference-runtime option for proprietary integrations than a provider whose runtime carries AGPL obligations. The license of each ONNX model, training framework, dataset, labels and supporting assets must still be checked independently.

Official runtime references: [ONNX Runtime repository and license](https://github.com/microsoft/onnxruntime) and [ONNX Runtime documentation](https://onnxruntime.ai/docs/).

## Install

```bash
python -m pip install -e ".[api,dev,vision-onnx]"
```

CPU execution is the default ONNX Runtime provider unless the integration changes session construction. Accelerator execution providers are not silently enabled by this adapter.

## Required model I/O contract

The model must expose one four-dimensional RGB image input in NCHW or NHWC layout. Static image dimensions are inferred from the model; dynamic spatial inputs default to 640 x 640 unless an explicit input size is supplied. The current preprocessor converts the local image to RGB, resizes directly to the model's width/height and scales float values into 0–1. It does not apply letterboxing, mean/std normalization or model-specific transforms. Train/export the model with this exact preprocessing, or extend the provider deliberately and test the change.

The output tensors must be named:

| Output | Shape | Contract |
|---|---|---|
| `boxes_xyxy_normalized` | `[N,4]` or `[1,N,4]` | Ordered `(x_min,y_min,x_max,y_max)` coordinates normalized to 0–1 against the original image coordinate frame |
| `scores` | `[N]` or `[1,N]` | Finite confidence values from 0–1 |
| `class_ids` | `[N]` or `[1,N]` | Non-negative integer class IDs |

The default names can be overridden with an explicit output-name mapping. The provider caps detections at 500 and rejects inconsistent counts, out-of-range boxes, unknown tensor names and non-finite outputs. Unmapped classes are named `unmapped_class_<id>` and pass through the existing inspection rules as UNKNOWN rather than being treated as safe.

## Example

```python
from datetime import datetime, timezone
from bari_pi.core import Domain
from bari_pi.onnx_inference import ONNXDetectorProvider
from bari_pi.vision import evaluate_inspection

detector = ONNXDetectorProvider(
    model_path="/opt/bari-pi/models/approved-detector.onnx",
    expected_sha256="replace-with-approved-64-character-sha256",
    label_map={
        0: "damaged_cable",
        1: "missing_hardware",
        2: "hot_spot",
    },
)
frame = detector.inspect_image(
    "/var/lib/bari-pi/inspection/site-01-frame.jpg",
    domain=Domain.TELECOM,
    source_id="site-01",
    captured_at=datetime.now(timezone.utc),
    minimum_confidence=0.55,
)
inspection = evaluate_inspection(frame, minimum_confidence=0.55)
```

The complete model SHA-256 is verified against `expected_sha256` when supplied. A short digest prefix is stored in the frame's model-version field to respect the shared contract's 64-character limit. Record and approve the expected full digest through a trusted release process; checksum matching does not establish model provenance or training quality.

## Security and deployment constraints

- Only local `.onnx` files and local image paths are accepted. The adapter does not download models or upload images.
- Model weights, datasets, class labels and training code have independent license and data-governance requirements.
- Use signed/provenance-tracked model releases, pin the expected digest, restrict filesystem permissions and keep images out of logs.
- Review image privacy, retention, camera placement, environmental robustness and class-wise false-negative risks before pilots.
- The provider emits inspection metadata; it does not create work orders, approve actions, dispatch missions or control equipment.
- CI uses a fake ONNX session and a synthetic image preprocessor. It validates the I/O contract and integration with the inspection rules, not a real detector model or GPU/NPU execution.

## Model acceptance

An ONNX export is not evidence of model fitness. Before operational use, test it against representative site imagery and independent labels; record class-wise precision/recall, confusion matrices, calibration, false-negative consequences, performance under varied lighting/occlusion/weather, drift, rollback and operator review. Do not call the vision capability operationally validated until those records exist.
