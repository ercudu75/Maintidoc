"""Local demonstration API for the trained textual evidence verifier."""
from pathlib import Path
from typing import Literal
import json
import os

from fastapi import FastAPI, HTTPException
import httpx
from pydantic import BaseModel, ConfigDict, Field
from jsonschema import ValidationError

from lab import read_json, validate_review

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = read_json(ROOT / "data" / "support_review.schema.json")
SYSTEM = (ROOT / "data" / "evidence_check.txt").read_text(encoding="utf-8")
MODEL = os.environ.get("MAINTIDOC_LAB_MODEL", "maintidoc-verifier-lora:1.5b")
OLLAMA_URL = os.environ.get("MAINTIDOC_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")

app = FastAPI(title="MaintiDoc - laboratoire de vérification LoRA")


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    document_id: str
    revision: str
    build_id: str
    page: int = Field(ge=1)
    type: Literal["text", "table"]
    content: str = Field(min_length=1, max_length=4000)


class ClaimInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_index: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=400)
    sources: list[Source] = Field(min_length=1, max_length=5)


class Span(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    quote: str = Field(min_length=1, max_length=4000)


class PredictionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=2000)
    claims: list[ClaimInput] = Field(min_length=1, max_length=3)
    source_spans: dict[str, Span] = Field(max_length=120)
    image_order: list[str] = Field(default_factory=list, max_length=0)


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_index: int = Field(ge=0)
    verdict: Literal["supported", "uncertain", "contradicted"]
    reason: str
    source_spans: list[str] = Field(default_factory=list, max_length=5)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checks: list[Check]


def ollama_chat(messages, model):
    import copy
    schema = copy.deepcopy(SCHEMA)
    payload = json.loads(messages[-1]["content"])
    span_ids = list(payload["source_spans"])
    if span_ids:
        schema["$defs"]["SupportCheck"]["properties"]["source_spans"]["items"]["enum"] = span_ids
    body = {"model": model, "messages": messages, "stream": False, "format": schema,
            "options": {"temperature": 0, "num_predict": 256, "num_ctx": 2048, "seed": 42}}
    if model.startswith("qwen3:"):
        body["think"] = False
    try:
        response = httpx.post(OLLAMA_URL + "/api/chat", json=body, timeout=180)
        response.raise_for_status()
        return response.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise RuntimeError(f"Échec du modèle Ollama ({type(exc).__name__}).") from exc


def available_models():
    try:
        reply = httpx.get(OLLAMA_URL + "/api/tags", timeout=8)
        reply.raise_for_status()
        return {entry["name"]: entry.get("digest") for entry in reply.json()["models"]}
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise RuntimeError("Ollama indisponible.") from exc


@app.get("/health")
def health():
    try:
        ready = MODEL in available_models()
    except RuntimeError:
        ready = False
    if not ready:
        raise HTTPException(status_code=503, detail="Modèle de laboratoire indisponible.")
    return {"status": "ready", "model": MODEL}


@app.post("/predict", response_model=Review)
def predict(request: PredictionInput):
    payload = request.model_dump()
    indices = [claim.claim_index for claim in request.claims]
    if len(indices) != len(set(indices)):
        raise HTTPException(status_code=422, detail="Identifiants d'affirmations dupliqués.")
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    try:
        raw = ollama_chat(messages, MODEL)
        return Review.model_validate(validate_review(raw, payload, SCHEMA))
    except (RuntimeError, ValueError, ValidationError, KeyError, TypeError) as exc:
        # The experiment fails closed on an unusable response.
        raise HTTPException(status_code=502, detail="Revue locale non valide ou indisponible.") from exc
