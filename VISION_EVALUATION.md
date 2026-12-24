# BARI PI — Offline Vision Model Evaluation

## Purpose and boundary

The evaluation harness measures exported object-detector predictions against a reviewed ground-truth annotation split. It calculates per-class precision, recall, F1 and 101-point interpolated average precision at one configured intersection-over-union (IoU) threshold, plus micro metrics and macro AP.

It consumes normalized bounding boxes and prediction confidence values. It does not load images, run inference, train or fine-tune a model, perform confidence calibration, infer a physical condition or authorize an operational response. The report describes only the supplied dataset split and model/version identifier.

## Install and run

```bash
python -m pip install -e .
bari-pi-eval-vision \
  --input examples/vision-evaluation/telecom-mini.json \
  --iou-threshold 0.50 \
  --minimum-confidence 0.40 \
  --gate-config examples/vision-evaluation/telecom-mini.gate.json \
  --output /tmp/bari-pi-vision-report.json
```

The report is deterministic for the same input and arguments. Omit `--output` to write JSON to standard output. Invalid or oversized input/gate configuration returns exit code 2 and writes a bounded error message to standard error. A valid evaluation with no gate, or a passing gate, returns 0. A valid evaluation that fails a configured quality gate returns 3 **after writing the complete report**, including the failed gate results. Gate failure is a review signal; it never deploys, rolls back, promotes or otherwise changes a model.

A synthetic example is provided at `examples/vision-evaluation/telecom-mini.json`. It is a pipeline fixture, not a real site dataset and not evidence of model quality.

## Manifest schema

The manifest is versioned and rejects unknown or missing keys:

```json
{
  "schema_version": 1,
  "dataset_id": "site-validation-split-v1",
  "domain": "telecom",
  "model_id": "inspection-detector",
  "model_version": "1.2.3",
  "model_artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "ground_truth": [
    {
      "frame_id": "frame-001",
      "label": "corrosion",
      "bounding_box": {
        "x_min": 0.12,
        "y_min": 0.10,
        "x_max": 0.48,
        "y_max": 0.72
      }
    }
  ],
  "predictions": [
    {
      "frame_id": "frame-001",
      "label": "corrosion",
      "confidence": 0.94,
      "bounding_box": {
        "x_min": 0.13,
        "y_min": 0.11,
        "x_max": 0.47,
        "y_max": 0.71
      }
    }
  ]
}
```

The manifest's required `model_artifact_sha256` field is a 64-character SHA-256 fingerprint for the exact detector binary used to generate predictions. The field is provenance metadata, not a digital signature. With `--model-artifact`, the CLI streams the local file in 1 MiB chunks, computes SHA-256, verifies exact equality with the manifest and records the verified digest and byte size in the report. A mismatch returns exit code 2 and does not write a report. Without `--model-artifact`, the report clearly marks `model_artifact_verification.verified` as false. The model file is not copied into the report or uploaded by the CLI.

Bounding boxes must be finite, normalized to 0–1 and have positive width/height. Frame IDs and class labels are exact-match keys. Ground-truth records do not contain confidence. Predictions include one finite confidence in the range 0–1. The CLI caps the input file at 25 MiB; the evaluator also caps ground truth at 100,000 boxes and predictions at 200,000 boxes.

## Matching and metrics

- Predictions below `minimum_confidence` are excluded and counted as filtered predictions.
- Remaining predictions are processed in descending confidence order, then deterministic frame/order tie-breaks.
- Each prediction can match at most one unmatched ground-truth box with the same class and frame.
- The highest-IoU unmatched candidate is selected; a match requires IoU greater than or equal to the configured threshold.
- A matched prediction is a true positive; an unmatched prediction is a false positive. Unmatched ground truth is a false negative.
- Per-class AP is computed using 101 recall points and precision interpolation. Classes with no ground-truth examples report AP and recall as null, not zero.
- Macro AP averages classes that have ground-truth support. Micro precision/recall/F1 aggregate all true/false positives and false negatives.

AP is reported at the one IoU threshold in the report; it is not COCO mAP@[.50:.95]. This implementation does not calculate a confusion matrix across near-miss labels, calibration error, confidence reliability, tracking metrics, segmentation quality or image-level classification accuracy.

## Configurable release-quality gates

An optional gate file sets minimum requirements and fails closed when a required metric or class is absent. The sample gate at `examples/vision-evaluation/telecom-mini.gate.json` demonstrates:

- Global minimum micro precision, micro recall and macro AP.
- Minimum ground-truth support for every represented class.
- Class-specific minimum precision, recall, F1, average precision and support.

Run it with `--gate-config`. The complete gate result is embedded as `evaluation_gate` in the JSON report. Exit code 3 means the evaluation ran but one or more quality thresholds failed; exit code 2 is reserved for invalid/unreadable input or configuration. Gate configuration is versioned and bounded to 64 KiB, and only known fields are accepted.

Thresholds in the sample file are illustrative test values chosen for the synthetic CI manifest. They are not appropriate acceptance limits for a real telecom, robotics or facilities detector. Set production thresholds only from the approved validation protocol, class prevalence, hazard analysis and operational review. A gate pass is necessary only when your governance policy says so; it is never sufficient to approve or deploy a model.

## Evaluation protocol for real site datasets

1. Establish a written annotation guide per asset class and domain, including label definitions, ambiguous cases, occlusion and bounding-box policy.
2. Keep train/validation/test splits separated by site, asset and acquisition period where possible. Do not randomly split adjacent frames of the same physical inspection across train and test.
3. Have a qualified second reviewer adjudicate a sample of labels and record annotation provenance.
4. Freeze the dataset ID, split manifest, annotation version, model artifact hash, model version, runtime and inference configuration for every report.
5. Report class support, false positives and false negatives, not just a single macro score. Review performance across site, camera, lighting, weather, view angle and asset condition before considering deployment.
6. Choose confidence and IoU thresholds on validation data; evaluate once on the held-out test split. Keep uncertainty and out-of-distribution handling explicit.
7. Require human operational review and independent site procedures for any resulting inspection recommendation.

Do not commit customer imagery, facility layouts, employee images, site-security data, credentials or private annotations to this public repository. Use approved access-controlled storage and synthetic manifests for CI.

## Interpretation and governance

Strong AP on a single split does not establish real-world generalization. Confidence scores are not probabilities unless calibrated and validated for the target distribution. False negatives can be especially consequential in safety- or service-impacting categories, and low aggregate error can conceal poor performance for rare classes.

The existing BARI PI inspection rules convert supplied detections to explainable findings; this evaluator adds a reproducible measurement layer, not a safety case. The Ultralytics adapter remains license-gated for proprietary/commercial use. Only approved model weights, datasets and inference runtimes may be used for a BARI commercial deployment.
