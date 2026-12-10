from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.chat import ChatStreamRequest
from app.services.chat_service import chat_event_stream, conversation_exists

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("/stream")
def stream_chat(request: ChatStreamRequest, db: Session = Depends(get_db)):
    """Stream a grounded answer as Server-Sent Events.

    Events (each `data: {json}`): sources, notice, token, cited, error, done.
    """
    if request.conversation_id is not None and not conversation_exists(db, request.conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")

    return StreamingResponse(
        chat_event_stream(request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
