import hmac
import json
import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .graph import next_question
from .retrieval import Embeddings

router = APIRouter(prefix='/api/internal/ai/adaptive', tags=['M1 adaptive practice'])


@router.on_event('startup')
async def warm_local_encoder():
    provider = Embeddings()
    if provider.directory:
        try:
            await provider.embed(['知识点'])
        except ValueError:
            # Requests still have the explicit lexical fallback if the model is unavailable.
            pass


class NextRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sessionId: str = Field(min_length=1, max_length=64)
    goal: dict
    candidates: list[dict] = Field(default_factory=list, max_length=100)
    history: list[dict] = Field(default_factory=list, max_length=100)
    recentResults: list[dict] = Field(default_factory=list, max_length=10)
    profileSnapshot: dict = Field(default_factory=dict)
    strategy: dict | None = None


@router.post('/next')
async def next_route(request: Request):
    expected = os.getenv('M1_INTERNAL_TOKEN', '')
    supplied = request.headers.get('X-M1-Internal-Token', '')
    if not expected or not hmac.compare_digest(expected, supplied):
        raise HTTPException(403, 'Internal authentication required')
    body = bytearray()
    async for block in request.stream():
        if len(body) + len(block) > 1_000_000:
            raise HTTPException(413, 'Context too large')
        body.extend(block)
    try:
        context = NextRequest.model_validate_json(body)
        for field in ('subject', 'gradeLevel', 'knowledgePoint'):
            if not isinstance(context.goal.get(field), str) or not 0 < len(context.goal[field]) <= 120:
                raise ValueError('Invalid goal')
        return await next_question(context.model_dump())
    except (ValidationError, ValueError, KeyError, TypeError):
        raise HTTPException(400, 'Invalid adaptive context') from None
