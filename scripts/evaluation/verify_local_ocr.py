"""Offline OCR probe: explicit local models, existing parser, isolated outputs only.

Run with optional dependencies supplied by the isolated Python environment.
This command never reads application configuration or writes an index.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def deny_network(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise RuntimeError("Local OCR verification does not permit network access")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def output_directory(value: str) -> Path:
    path = Path(value).resolve()
    allowed = (ROOT / ".tmp/verification").resolve()
    if not path.is_relative_to(allowed) or path == allowed or path.exists():
        raise ValueError("Use a new output directory under .tmp/verification")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--pages", type=int, nargs="+", required=True)
    parser.add_argument("--det-model", type=Path, required=True)
    parser.add_argument("--rec-model", type=Path, required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = output_directory(args.output)
    paths = [args.source, args.det_model, args.rec_model]
    if not all(path.is_file() for path in paths) or min(args.pages) < 1:
        parser.error("Existing source/models and positive page numbers are required")
    is_pdf = args.source.suffix.lower() == ".pdf"
    if not is_pdf and sorted(set(args.pages)) != [1]:
        parser.error("Image inputs have exactly one page")

    sys.addaudithook(deny_network)
    sys.path.insert(0, str(ROOT / "apps/api"))
    import onnxruntime as ort
    import openvino as ov
    from rapidocr_onnxruntime import RapidOCR

    from app.infrastructure.ocr.rapidocr_engine import RapidOcrEngine

    ort.disable_telemetry_events()
    started = time.perf_counter()
    model = RapidOCR(
        intra_op_num_threads=2,
        inter_op_num_threads=1,
        det_model_path=str(args.det_model),
        rec_model_path=str(args.rec_model),
    )
    session = model.text_rec.session.session
    shape = session.get_inputs()[0].shape
    if shape[1:3] != [3, 48] or session.get_outputs()[0].shape[-1] != len(
        model.text_rec.postprocess_op.character
    ):
        raise ValueError(
            "Model is incompatible with existing OCR preprocessing/decoder"
        )

    class LocalInference:
        def __init__(self, path: Path):
            self.compiled = ov.Core().compile_model(
                str(path),
                "CPU",
                {
                    "INFERENCE_NUM_THREADS": 2,
                    "NUM_STREAMS": 1,
                    "INFERENCE_PRECISION_HINT": "f32",
                    "PERFORMANCE_HINT": "LATENCY",
                },
            )

        def __call__(self, value):
            results = self.compiled([value])
            return [results[key] for key in self.compiled.outputs]

    model.text_det.infer = LocalInference(args.det_model)
    model.text_rec.session = LocalInference(args.rec_model)
    receipt = {
        "status": "isolated_unverified_ocr",
        "initialization_seconds": time.perf_counter() - started,
        "source_sha256": file_hash(args.source),
        "models": {path.name: file_hash(path) for path in paths[1:]},
        "engine_sha256": file_hash(
            ROOT / "apps/api/app/infrastructure/ocr/rapidocr_engine.py"
        ),
        "runtime": {"openvino": ov.__version__, "onnxruntime": ort.__version__},
        "settings": {"device": "CPU", "precision": "f32", "threads": 2, "dpi": 300},
        "pages": [],
    }
    output.mkdir(parents=True)
    failed = False
    for page in sorted(set(args.pages)):
        captured = []

        def capture(image):
            raw = model(image)
            captured.append(raw)
            return raw

        started = time.perf_counter()
        row = {"page": page}
        try:
            result = RapidOcrEngine(ocr=capture).recognize(
                str(args.source),
                content_type="application/pdf" if is_pdf else "image/png",
                pages={page},
            )
            if len(result.pages) != 1 or len(captured) != 1:
                raise ValueError("Requested page was not processed exactly once")
            row.update(
                result=result.model_dump(), raw=captured, status="recognized_unverified"
            )
        except Exception as error:
            failed = True
            row.update(
                status="failed", error_type=type(error).__name__, error=str(error)
            )
        row["seconds"] = time.perf_counter() - started
        (output / f"page-{page}.json").write_text(
            json.dumps(row, ensure_ascii=False, indent=2, default=lambda x: x.tolist()),
            encoding="utf-8",
        )
        receipt["pages"].append({k: row[k] for k in ("page", "status", "seconds")})
        print(json.dumps(receipt["pages"][-1]), flush=True)
    if file_hash(args.source) != receipt["source_sha256"]:
        failed = True
        receipt["status"] = "source_changed_during_verification"
    (output / "receipt.json").write_text(
        json.dumps(receipt, indent=2), encoding="utf-8"
    )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
