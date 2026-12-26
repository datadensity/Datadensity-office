"""The migrations must produce exactly the schema the models describe."""

import asyncio

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models import MAIL_PG_EXTRAS
from app.db.session import create_engine
from tests.support import migrate


def _mapped(obj, name, type_, reflected, compare_to) -> bool:
    """The Postgres-only search extras of mail_chunks are not in the models (D-056)."""
    return name not in MAIL_PG_EXTRAS


@pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")
def test_migrations_match_models(settings):
    migrate(settings.database_url)

    async def diff():
        engine = create_engine(settings.database_url)
        async with engine.connect() as conn:
            result = await conn.run_sync(
                lambda c: compare_metadata(
                    MigrationContext.configure(
                        c, opts={"compare_type": True, "include_object": _mapped}
                    ),
                    Base.metadata,
                )
            )
        await engine.dispose()
        return result

    assert asyncio.run(diff()) == []
