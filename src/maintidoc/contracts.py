"""Validated request/answer contracts shared by Streamlit, evaluation and Phase 3."""
from __future__ import annotations
import hashlib
import io
import json
import warnings
from typing import Literal, Annotated
from uuid import uuid4
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator
from .config import OLLAMA_MODEL


def validate_photo(value: bytes | None) -> bytes | None:
    """Decode bounded JPEG/PNG/WebP input; retain an in-memory normalized PNG only."""
    if value is None:
        return None
    if len(value) > 5 * 1024 * 1024:
        raise ValueError('Photo limit is 5 MB.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(value)) as image:
                if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                    raise ValueError('Photo must be a JPEG, PNG or WebP image.')
                if min(image.size) < 32 or image.width * image.height > 12_000_000:
                    raise ValueError('Photo must be at least 32 pixels per side and at most 12 megapixels.')
                image.load()
                image = image.convert('RGB')
                image.thumbnail((1600,1600))
                image.info.clear()
                out = io.BytesIO()
                image.save(out,format='PNG')
                return out.getvalue()
    except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError(f'Invalid or oversized photo: {exc}') from exc


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(default_factory=lambda: str(uuid4()))
    question: str = Field(min_length=3, max_length=2000)
    equipment: str | None = Field(default=None, max_length=100)
    document_ids: list[str] | None = None
    groups: list[str] = Field(default_factory=lambda:['san-demo'])
    photo: bytes | None = Field(default=None,exclude=True,repr=False)
    model: str = Field(default=OLLAMA_MODEL,min_length=1,max_length=128)
    vision_model: str | None = Field(default=None,max_length=128)
    rerank: bool = False
    cloud_text: bool = False
    cloud_vision: bool = False
    cloud_ocr: bool = False
    cloud_vision_review: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    @field_validator('question')
    @classmethod
    def question_not_blank(cls, value):
        if len(value.strip()) < 3:
            raise ValueError('Enter a meaningful question.')
        return value.strip()
    @field_validator('photo')
    @classmethod
    def photo_valid(cls,value):
        return validate_photo(value)
    def fingerprint(self,scope_token: str) -> str:
        payload=self.model_dump(exclude={'request_id'})
        if not self.cloud_text:
            payload.pop('cloud_text')  # Local bundles created before cloud mode remain valid.
        if not self.cloud_vision:
            payload.pop('cloud_vision')
        if not self.cloud_ocr:
            payload.pop('cloud_ocr')
        if self.cloud_vision_review is None:
            payload.pop('cloud_vision_review')
        payload.update(photo_sha256=hashlib.sha256(self.photo).hexdigest() if self.photo else None,scope=scope_token)
        return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()


class StrictRecord(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class Citation(StrictRecord):
    id: str
    document_id: str
    revision: str
    build_id: str
    page: int = Field(ge=1)


class Claim(StrictRecord):
    text: str = Field(min_length=1,max_length=400)
    citations: list[str] = Field(min_length=1,max_length=5)


class Answer(StrictRecord):
    request_id: str
    status: Literal['answered','needs_clarification','insufficient_evidence','error']
    answer: str = Field(min_length=1,max_length=1400)
    citations: list[Citation] = Field(default_factory=list,max_length=12)
    claims: list[Claim] = Field(default_factory=list,max_length=3)
    observations: list[Annotated[str,Field(max_length=180)]] = Field(default_factory=list,max_length=3)
    uncertainties: list[Annotated[str,Field(max_length=180)]] = Field(default_factory=list,max_length=5)
    clarification_question: str | None = Field(default=None,max_length=300)


class SupportCheck(StrictRecord):
    claim_index: int = Field(ge=0)
    verdict: Literal['supported','uncertain','contradicted']
    reason: str
    quotes: list[str] = Field(default_factory=list,max_length=5)
    source_spans: list[str] = Field(default_factory=list,max_length=5)


class GroundedAnswer(Answer):
    status: Literal['answered']
    citations: list[Citation] = Field(min_length=1,max_length=12)
    claims: list[Claim] = Field(min_length=1,max_length=3)


class ClarifyingAnswer(Answer):
    status: Literal['needs_clarification','insufficient_evidence','error']
    claims: list[Claim] = Field(default_factory=list,max_length=0)


ANSWER_FORMAT=TypeAdapter(GroundedAnswer | ClarifyingAnswer)


class SupportReview(StrictRecord):
    checks: list[SupportCheck]


class PhotoAssessment(StrictRecord):
    relevant_to_san: bool
    content_kind: Literal['storage_equipment','technical_diagram','unrelated','unclear']
    visible_colors: list[Literal['green','orange','red','blue','other']] = Field(max_length=5)
