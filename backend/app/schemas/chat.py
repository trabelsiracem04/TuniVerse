from typing import Optional

from pydantic import BaseModel, Field


class ChatStreamRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    conversation_id: Optional[int] = None
    # Active Explore filters (optional). Typed text in the message wins over these.
    category: Optional[str] = None
    city: Optional[str] = None


class ChatSourcePlace(BaseModel):
    id: int
    name: str
    city: str
    category: str
    cover_image: Optional[str] = None
    latitude: float
    longitude: float
    rate: float
