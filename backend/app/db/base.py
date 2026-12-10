from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# NOTE: models are registered in app/models/__init__.py (imported by alembic/env.py).
# Do not import models here: models import Base from this module, which would be circular.
