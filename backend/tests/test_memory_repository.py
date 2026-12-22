import asyncio
from uuid import uuid4

import pytest

from app.core.errors import ConflictError, NotFoundError
from app.models.base import BaseRecord
from app.storage.memory import InMemoryRepository


class Note(BaseRecord):
    text: str


def run(coro):
    return asyncio.run(coro)


def test_create_get_list_scoped_by_org():
    repo = InMemoryRepository[Note]("note")
    org_a, org_b = uuid4(), uuid4()
    note = run(repo.create(Note(organization_id=org_a, text="hi")))

    assert run(repo.get(org_a, note.id)) == note
    assert run(repo.list(org_b)) == []
    with pytest.raises(NotFoundError):
        run(repo.get(org_b, note.id))


def test_duplicate_create_rejected():
    repo = InMemoryRepository[Note]("note")
    note = Note(organization_id=uuid4(), text="hi")
    run(repo.create(note))
    with pytest.raises(ConflictError):
        run(repo.create(note))


def test_update_bumps_version_and_rejects_stale_writes():
    repo = InMemoryRepository[Note]("note")
    note = run(repo.create(Note(organization_id=uuid4(), text="v1")))

    updated = run(repo.update(note.model_copy(update={"text": "v2"}), expected_version=1))
    assert updated.version == 2 and updated.text == "v2"

    with pytest.raises(ConflictError):
        run(repo.update(note.model_copy(update={"text": "stale"}), expected_version=1))
