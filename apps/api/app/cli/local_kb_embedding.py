"""Serve the deployment's installed knowledge-base embedding model on loopback."""

import argparse
import json
import os
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings


LOOPBACK = "127.0.0.1"


def local_endpoint(settings: Settings) -> tuple[int, Path] | None:
    destinations = [
        item
        for item in settings.model_access_destinations
        if item.destination_id == "local-kb-embedding"
    ]
    if not destinations:
        return None
    if len(destinations) != 1:
        raise ValueError("Expected one local knowledge-base embedding destination")
    destination = destinations[0]
    parts = urlsplit(destination.base_url)
    if (
        destination.network_mode != "intranet"
        or parts.scheme != "http"
        or parts.hostname != LOOPBACK
        or parts.port is None
        or parts.path
    ):
        raise ValueError(
            "Local knowledge-base embedding requires an intranet IPv4 loopback endpoint"
        )
    destination.check_ip(LOOPBACK)
    model_path = Path(settings.embedding_local_model_name).expanduser().resolve()
    if not settings.embedding_local_model_name or not model_path.is_dir():
        raise ValueError("LOCAL_EMBEDDING_PATH must point to an installed model directory")
    return parts.port, model_path


class EmbedRequest(BaseModel):
    model: str
    input: list[str] = Field(min_length=1, max_length=16)


def embedding_app(model_path: Path) -> FastAPI:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(4)
    model = SentenceTransformer(str(model_path), device="cpu", local_files_only=True)
    dimensions = model.get_sentence_embedding_dimension()
    lock = Lock()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def health():
        return {"status": "ok", "model": model_path.name, "dimensions": dimensions}

    @app.post("/api/embed")
    def embed(request: EmbedRequest):
        if request.model != model_path.name:
            raise HTTPException(404, "Unknown local embedding model")
        if any(not value.strip() or len(value.encode("utf-8")) > 12_288 for value in request.input):
            raise HTTPException(422, "Invalid embedding input")
        with lock:
            tokens = model.tokenizer(request.input, add_special_tokens=True, truncation=False)
            if any(len(ids) > model.max_seq_length for ids in tokens["input_ids"]):
                raise HTTPException(422, "Local model context exceeded")
            embeddings = model.encode(
                request.input,
                batch_size=16,
                normalize_embeddings=True,
                show_progress_bar=False,
            ).tolist()
        return {"model": request.model, "embeddings": embeddings}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Print the configured local endpoint without loading the model",
    )
    args = parser.parse_args()
    endpoint = local_endpoint(get_settings())
    if endpoint is None:
        if args.check:
            print("null")
            return
        parser.error("Local knowledge-base embedding destination is not configured")
    port, model_path = endpoint
    if args.check:
        print(json.dumps({"port": port, "model": model_path.name}))
        return

    import uvicorn

    uvicorn.run(embedding_app(model_path), host=LOOPBACK, port=port, access_log=False)


if __name__ == "__main__":
    main()
