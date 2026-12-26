"""Voyage AI embeddings, for the mail memory's search by meaning (D-056).

POST https://api.voyageai.com/v1/embeddings with the model (voyage-4-lite by
default: $0.02 per million tokens, the first 200 million free), 512 dimensions
(migration 0013), and input_type "document" for stored text or "query" for a
question. Up to 1,000 texts a request; long texts are cut by Voyage itself.
"""

import asyncio
import logging
from collections.abc import Sequence

import httpx2 as httpx

from app.mail_memory.text import EMBEDDING_DIMENSIONS, EmbedError, EmbedKind

logger = logging.getLogger(__name__)

URL = "https://api.voyageai.com/v1/embeddings"
BATCH = 128  # texts per request: well under Voyage's limits on count and tokens
ATTEMPTS = 3


class VoyageEmbedder:
    def __init__(self, http: httpx.AsyncClient, *, api_key: str, model: str) -> None:
        self._http = http
        self._key = api_key
        self._model = model

    async def embed(self, texts: Sequence[str], kind: EmbedKind) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            out += await self._batch(list(texts[start : start + BATCH]), kind)
        return out

    async def _batch(self, texts: list[str], kind: EmbedKind) -> list[list[float]]:
        body = {
            "input": texts,
            "model": self._model,
            "input_type": kind,
            "output_dimension": EMBEDDING_DIMENSIONS,
            "truncation": True,
        }
        for attempt in range(ATTEMPTS):
            try:
                response = await self._http.post(
                    URL, json=body, headers={"Authorization": f"Bearer {self._key}"}, timeout=60
                )
            except httpx.HTTPError as exc:
                if attempt + 1 == ATTEMPTS:
                    raise EmbedError("Voyage AI could not be reached.", retryable=True) from exc
                await asyncio.sleep(2**attempt)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 == ATTEMPTS:
                    raise EmbedError("Voyage AI is busy; try again later.", retryable=True)
                await asyncio.sleep(2**attempt)
                continue
            if response.status_code in (401, 403):
                raise EmbedError("The Voyage AI key was refused.", retryable=False)
            if response.status_code != 200:
                detail = _detail(response)
                logger.warning("voyage refused", extra={"status": response.status_code})
                raise EmbedError(f"Voyage AI refused the request: {detail}", retryable=False)
            data = sorted(response.json()["data"], key=lambda d: d["index"])
            logger.info(
                "voyage embeddings",
                extra={"texts": len(texts), "tokens": response.json().get("usage", {})},
            )
            return [d["embedding"] for d in data]
        raise EmbedError("Voyage AI is busy; try again later.", retryable=True)  # pragma: no cover


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", ""))[:200]
    except ValueError:
        return response.text[:200]
