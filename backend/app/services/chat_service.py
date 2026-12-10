"""Chat orchestration: conversation persistence + SSE formatting around the RAG pipeline."""
from __future__ import annotations

import asyncio
import json
from typing import AsyncGenerator, Optional

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.conversation import Conversation, Message
from app.rag.pipeline import HISTORY_LIMIT, clean_message, stream_rag_response
from app.schemas.chat import ChatStreamRequest


def conversation_exists(db: Session, conversation_id: int) -> bool:
    return db.query(Conversation.id).filter(Conversation.id == conversation_id).first() is not None


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _prepare_turn(conversation_id: Optional[int], message: str) -> tuple[int, list[dict]]:
    """Create/load the conversation, return (id, recent history), then save the user message."""
    db = SessionLocal()
    try:
        if conversation_id is None:
            conversation = Conversation(title=message[:60] or "New Conversation")
            db.add(conversation)
            db.flush()
        else:
            conversation = db.get(Conversation, conversation_id)

        recent = (
            db.query(Message)
            .filter(Message.conversation_id == conversation.id)
            .order_by(Message.id.desc())
            .limit(HISTORY_LIMIT)
            .all()
        )
        history = [{"role": m.role, "content": m.content} for m in reversed(recent)]

        db.add(Message(conversation_id=conversation.id, role="user", content=message))
        db.commit()
        return conversation.id, history
    finally:
        db.close()


def _save_assistant(conversation_id: int, content: str) -> None:
    db = SessionLocal()
    try:
        db.add(Message(conversation_id=conversation_id, role="assistant", content=content))
        db.commit()
    finally:
        db.close()


async def chat_event_stream(request: ChatStreamRequest) -> AsyncGenerator[str, None]:
    """SSE text stream. Uses its own DB sessions: a request-scoped session may be
    closed by FastAPI before a streaming response finishes."""
    message = clean_message(request.message)
    if not message:
        yield sse({"type": "error", "message": "Please type a question."})
        return

    conversation_id, history = await asyncio.to_thread(
        _prepare_turn, request.conversation_id, message
    )

    answer_parts: list[str] = []
    failed = False
    pipeline_db = SessionLocal()
    try:
        async for event in stream_rag_response(
            pipeline_db, message, history, ui_city=request.city, ui_category=request.category
        ):
            if event["type"] == "token":
                answer_parts.append(event["content"])
            elif event["type"] == "error":
                failed = True
            yield sse(event)
    finally:
        pipeline_db.close()

    answer = "".join(answer_parts).strip()
    if answer and not failed:
        await asyncio.to_thread(_save_assistant, conversation_id, answer)

    if not failed:
        yield sse({"type": "done", "conversation_id": conversation_id})
