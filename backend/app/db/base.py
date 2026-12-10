from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Import models so Alembic autogenerate detects all tables
from app.models.place import Place  # noqa: E402, F401
from app.models.conversation import Conversation, Message  # noqa: E402, F401
