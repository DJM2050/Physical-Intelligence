# BARI PI — Local Vision Inference

> **Preferred proprietary integration:** use the model-neutral [ONNX Runtime vision provider](VISION_ONNX.md) with a separately approved model and dataset license. This guide covers only the experimental Ultralytics provider.

## Purpose and boundary

The optional `YOLODetectorProvider` connects a locally provisioned Ultralytics YOLO object-detection model to the existing BARI PI `InspectionFrame` and `Detection` contracts. It loads a local `.pt` or `.onnx` file, runs inference on one local image, normalizes pixel boxes to 0–1 coordinates, records a compact 16-hex-character SHA-256 prefix in the inspection model-version field, retains the full model-file digest separately, and can enforce an expected digest pinned through trusted configuration and returns a validated frame for the existing inspection evaluator.

This is an inference adapter, not a trained BARI defect model. No model weights or sample photos are bundled, no remote model/image URLs are accepted, and weights are never downloaded automatically. The detector class names must be mapped to BARI's domain labels (for example `cable_damage` → `damaged_cable`). An unrecognized class remains unclassified by the inspection rules; it must not be assumed safe.

## Licensing gate — approval required before BARI commercial use

This adapter currently uses the optional Ultralytics package. Ultralytics states that YOLO code, models, training pipelines and trained/fine-tuned models are covered by AGPL-3.0 unless the entire relevant project is released under AGPL-3.0 or an applicable Enterprise License is obtained. The vendor identifies internal business tools, private applications, commercial services, SaaS/APIs, embedded edge devices and robotics as use cases requiring its Enterprise route when the project is not fully open-sourced. The vendor's current Enterprise terms also distinguish development rights from production activation and restrict license scope; a generic purchase is not sufficient evidence that every BARI use case is covered.

BARI PI's package is currently declared MIT. Installing the optional Ultralytics extra does not change the package's declared license or grant BARI commercial rights. Do not install or use this provider in a proprietary BARI product, customer deployment, internal company tool or closed pilot until legal review confirms the applicable AGPL obligations or an executed vendor agreement covers the exact BARI project, business entity, use cases, deployment types and production scope. No vendor license has been purchased or verified in this repository.

Official references: [Ultralytics licensing overview](https://www.ultralytics.com/license) and [Enterprise Software License terms](https://www.ultralytics.com/legal/enterprise-software-license). This is a project risk notice, not legal advice.

## Install the experimental Ultralytics inference dependency

```bash
python -m pip install -e ".[api,dev,vision-ultralytics-experimental]"
```

## Run a local inspection

```python
from datetime import datetime, timezone
from bari_pi.core import Domain
from bari_pi.vision import evaluate_inspection
from bari_pi.vision_inference import YOLODetectorProvider

detector = YOLODetectorProvider(
    weights_path="/opt/bari-pi/models/approved-custom-detector.onnx",
    label_map={
        "cable_damage": "damaged_cable",
        "missing_component": "missing_hardware",
        "rack_hotspot": "hot_spot",
    },
    expected_sha256="replace-with-approved-64-character-sha256-digest",
    max_image_bytes=50 * 1024 * 1024,
)

frame = detector.inspect_image(
    "/var/lib/bari-pi/inspection/site-01-frame.jpg",
    domain=Domain.TELECOM,
    source_id="site-01",
    captured_at=datetime.now(timezone.utc),
    minimum_confidence=0.55,
    image_size=640,
)

# Deterministic BARI PI rules are a separate stage from model inference.
inspection = evaluate_inspection(frame, minimum_confidence=0.55)
print(inspection.risk, inspection.findings)
```

The adapter does not upload the image or write the inspection result to the API. An authorized application can serialize the frame metadata and send it to `POST /v1/inspections/evaluate`; image bytes remain under the local application's data-handling controls.

## Model and class preparation

- Use a model trained and validated for the target domain and camera conditions. Generic pretrained COCO weights do not establish telecom cable damage, facility thermal faults or robotics restricted-zone performance.
- Maintain a reviewed class mapping to BARI PI's rule labels. The adapter does not silently invent a mapping.
- Preserve the model file's provenance, training dataset lineage, evaluation metrics, approval record and release version outside the model hash.
- The adapter computes a full SHA-256 model digest (`model_sha256`) and can enforce an `expected_sha256` value pinned in trusted deployment configuration. The `InspectionFrame.model_version` field carries only a compact digest prefix to fit the shared frame contract. The approved digest must be obtained through a separate trusted release process; a hash match alone does not prove vendor signature, provenance, training quality or runtime approval.
- Treat PyTorch `.pt` checkpoints as executable/trusted artifacts. Only load model files from an approved source with verified provenance. Prefer an approved ONNX artifact where the deployment runtime and validation support it.
- Test precision, recall, false positives, false negatives, calibration, environmental robustness and class-specific failure modes before any operational use.

## Input and output limits

- Only local image files with supported image suffixes are accepted; HTTP/HTTPS URLs and remote sources are rejected.
- Default image size limit is 50 MiB; it can be configured up to 500 MiB.
- Default inference size is 640 and is bounded from 128 to 2048.
- A single image must return exactly one model result and at most 500 detections.
- Boxes are normalized using the model result's original image dimensions and validated by the existing BARI inspection contract.
- The adapter does not persist source images, render annotated copies, create work orders, dispatch missions or invoke equipment controls.

## Acceptance and limitations

Hosted CI tests the adapter with a deterministic fake model and synthetic image bytes. It verifies weight hashing, local-file checks, class mapping, normalized boxes and fail-closed malformed output handling. CI does not install Ultralytics, download weights, run GPU inference or validate a trained defect model.

Before a controlled pilot, the owner must supply approved domain-specific model weights and representative labeled datasets, complete independent model evaluation, validate camera/image handling and approve the inference runtime. No detection output is a safety signal or a certified condition assessment.
