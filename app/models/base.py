from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    # Without fixed names, PostgreSQL invents them and migrations cannot refer to them.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )

    # Every datetime column stores a timezone (timestamptz).
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012 (SQLAlchemy's own API)

    # Fetch database-generated values, such as updated_at, in the same statement that writes
    # them. Otherwise reading one later triggers a hidden query, which async code cannot run.
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012


def text_enum(enum_class: type[StrEnum], *, name: str, length: int) -> Enum:
    """Store an enum as text with a CHECK constraint listing the allowed values.

    A native PostgreSQL enum type also works, but removing a value from one is difficult.
    """
    return Enum(
        enum_class,
        name=name,
        length=length,
        native_enum=False,
        create_constraint=True,
        # By default SQLAlchemy stores the member name (ADMIN). We store its value (admin).
        values_callable=lambda members: [member.value for member in members],
    )
