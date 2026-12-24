"""Command-line interface for reproducible BARI PI detector evaluation."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

from .vision_eval import evaluate_manifest
from .vision_gates import apply_evaluation_gate


MAX_MANIFEST_BYTES = 25 * 1024 * 1024
MAX_GATE_CONFIG_BYTES = 64 * 1024


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bari-pi-eval-vision",
        description="Evaluate exported object detections against normalized ground-truth boxes.",
    )
    parser.add_argument("--input", required=True, type=Path, help="Versioned JSON evaluation manifest")
    parser.add_argument("--output", type=Path, help="Write the JSON report to this path (default: stdout)")
    parser.add_argument("--iou-threshold", type=float, default=0.50, help="One-to-one match threshold (0, 1]")
    parser.add_argument("--minimum-confidence", type=float, default=0.0, help="Exclude predictions below this confidence [0, 1]")
    parser.add_argument("--gate-config", type=Path, help="Optional JSON model-quality gate; a failed gate returns exit code 3 after writing the report")
    parser.add_argument("--model-artifact", type=Path, help="Optional local model file; stream SHA-256 and verify it matches the manifest fingerprint")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        input_path = args.input.expanduser()
        if not input_path.is_file():
            raise ValueError("input manifest must be an existing regular file")
        size = input_path.stat().st_size
        if size > MAX_MANIFEST_BYTES:
            raise ValueError(f"input manifest exceeds {MAX_MANIFEST_BYTES} bytes")
        document = json.loads(input_path.read_text(encoding="utf-8"))
        report = evaluate_manifest(
            document,
            iou_threshold=args.iou_threshold,
            minimum_confidence=args.minimum_confidence,
        )
        report_document = report.to_dict()
        artifact_verification = {"verified": False, "reason": "model artifact file was not supplied"}
        if args.model_artifact:
            artifact_path = args.model_artifact.expanduser()
            if not artifact_path.is_file():
                raise ValueError("model artifact must be an existing regular file")
            digest = hashlib.sha256()
            artifact_size = 0
            with artifact_path.open("rb") as model_file:
                while True:
                    chunk = model_file.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                    artifact_size += len(chunk)
            actual_hash = digest.hexdigest()
            expected_hash = report.model_artifact_sha256
            if expected_hash is None or actual_hash != expected_hash:
                raise ValueError("model artifact SHA-256 does not match the evaluation manifest")
            artifact_verification = {
                "verified": True,
                "sha256": actual_hash,
                "size_bytes": artifact_size,
            }
        report_document["model_artifact_verification"] = artifact_verification
        gate_passed = True
        if args.gate_config:
            gate_path = args.gate_config.expanduser()
            if not gate_path.is_file():
                raise ValueError("gate config must be an existing regular file")
            if gate_path.stat().st_size > MAX_GATE_CONFIG_BYTES:
                raise ValueError(f"gate config exceeds {MAX_GATE_CONFIG_BYTES} bytes")
            gate_config = json.loads(gate_path.read_text(encoding="utf-8"))
            gate_result = apply_evaluation_gate(report, gate_config)
            report_document["evaluation_gate"] = gate_result
            gate_passed = gate_result["gate_passed"]
        rendered = json.dumps(report_document, indent=2, sort_keys=True, allow_nan=False) + chr(10)
        if args.output:
            output_path = args.output.expanduser()
            output_path.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
        return 0 if gate_passed else 3
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"vision evaluation failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
