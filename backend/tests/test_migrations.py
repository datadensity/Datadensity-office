"""The migrations must produce exactly the schema the models describe."""

import asyncio

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.session import create_engine
from tests.support import migrate


def test_migrations_match_models(settings):
    migrate(settings.database_url)

    async def diff():
        engine = create_engine(settings.database_url)
        async with engine.connect() as conn:
            result = await conn.run_sync(
                lambda c: compare_metadata(
                    MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata
                )
            )
        await engine.dispose()
        return result

    assert asyncio.run(diff()) == []
