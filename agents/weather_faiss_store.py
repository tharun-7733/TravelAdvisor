"""Persistent FAISS vector store for Weather RAG embeddings (OpenRouter dense embeddings + IndexFlatIP)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
logger = logging.getLogger(__name__)

_DEFAULT_STORE_DIR = Path(__file__).resolve().parent.parent / "vector_store" / "weather_faiss"
_STORE_LOCK = threading.Lock()


def _store_dir() -> Path:
    custom = os.getenv("WEATHER_FAISS_DIR", "").strip()
    return Path(custom) if custom else _DEFAULT_STORE_DIR


def _embedding_model() -> str:
    return os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small").strip()


def _embedding_client() -> OpenAI:
    api_key = (os.getenv("OPENROUTER_API_KEY_2") or os.getenv("OPENROUTER_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY_2 or OPENROUTER_API_KEY is required for FAISS embeddings.")
    return OpenAI(api_key=api_key, base_url="https://openrouter.ai/api/v1", timeout=15.0)


def embed_texts(texts: list[str]) -> np.ndarray:
    """Generate L2-normalized float32 embeddings via OpenRouter for cosine-similarity FAISS search."""
    if not texts:
        return np.empty((0, 0), dtype=np.float32)

    client = _embedding_client()
    model = _embedding_model()
    resp = client.embeddings.create(model=model, input=texts)
    vectors = np.array([item.embedding for item in resp.data], dtype=np.float32)
    faiss.normalize_L2(vectors)
    return vectors


def _chunk_hash(text: str, provider: str, url: str) -> str:
    digest = hashlib.sha256(f"{provider}|{url}|{text}".encode("utf-8")).hexdigest()
    return digest[:20]


def _normalize_dest_key(destination: str) -> str:
    return " ".join((destination or "").lower().split())


class WeatherFAISSStore:
    """Thread-safe persistent FAISS IndexFlatIP store backed by weather.index + metadata.json."""

    def __init__(self, store_dir: Path | None = None):
        self.store_dir = store_dir or _store_dir()
        self.index_path = self.store_dir / "weather.index"
        self.meta_path = self.store_dir / "metadata.json"
        self.index: faiss.Index | None = None
        self.records: list[dict[str, Any]] = []
        self.model_name: str = _embedding_model()
        self._load()

    def _load(self) -> None:
        if not (self.index_path.exists() and self.meta_path.exists()):
            self.index = None
            self.records = []
            return
        try:
            payload = json.loads(self.meta_path.read_text(encoding="utf-8"))
            saved_model = payload.get("embedding_model")
            records = payload.get("records") or []
            if saved_model != self.model_name:
                logger.info("Embedding model changed (%s -> %s); resetting FAISS store.", saved_model, self.model_name)
                self.index = None
                self.records = []
                return
            index = faiss.read_index(str(self.index_path))
            if index.ntotal != len(records):
                logger.warning("FAISS index count (%d) != metadata count (%d); resetting store.", index.ntotal, len(records))
                self.index = None
                self.records = []
                return
            self.index = index
            self.records = records
        except Exception as exc:
            logger.warning("Could not load FAISS store from %s: %s", self.store_dir, exc)
            self.index = None
            self.records = []

    def _save(self) -> None:
        if self.index is None:
            return
        self.store_dir.mkdir(parents=True, exist_ok=True)
        tmp_index = self.store_dir / "weather.index.tmp"
        tmp_meta = self.store_dir / "metadata.json.tmp"
        faiss.write_index(self.index, str(tmp_index))
        tmp_meta.write_text(
            json.dumps(
                {
                    "embedding_model": self.model_name,
                    "dimension": int(self.index.d),
                    "total_vectors": int(self.index.ntotal),
                    "records": self.records,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        tmp_index.replace(self.index_path)
        tmp_meta.replace(self.meta_path)

    def upsert_and_search(
        self,
        destination: str,
        travel_dates: str,
        chunks: list[dict[str, Any]],
        query: str,
        top_k: int = 6,
    ) -> tuple[list[dict[str, Any]], int]:
        """Embed any new chunks, persist to FAISS on disk, and return top-K relevant chunks with cosine scores."""
        dest_key = _normalize_dest_key(destination)
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        with _STORE_LOCK:
            self._load()
            existing_keys = {
                (r.get("destination_key"), r.get("scope_key"), r.get("chunk_hash"))
                for r in self.records
            }

            to_embed: list[dict[str, Any]] = []
            for ch in chunks:
                scope_key = travel_dates if ch["kind"] == "meteorology" else "climate"
                c_hash = _chunk_hash(ch["text"], ch["provider"], ch["url"])
                dedup_key = (dest_key, scope_key, c_hash)
                if dedup_key not in existing_keys:
                    existing_keys.add(dedup_key)
                    to_embed.append({
                        "destination_key": dest_key,
                        "scope_key": scope_key,
                        "chunk_hash": c_hash,
                        "provider": ch["provider"],
                        "title": ch["title"],
                        "url": ch["url"],
                        "kind": ch["kind"],
                        "text": ch["text"],
                        "indexed_at": now_iso,
                    })

            if to_embed:
                vectors = embed_texts([item["text"] for item in to_embed])
                dim = int(vectors.shape[1])
                if self.index is None or self.index.d != dim:
                    self.index = faiss.IndexFlatIP(dim)
                    self.records = []
                start_id = len(self.records)
                self.index.add(vectors)
                for offset, item in enumerate(to_embed):
                    item["vector_id"] = start_id + offset
                    self.records.append(item)
                self._save()

            if self.index is None or self.index.ntotal == 0:
                return [], 0

            q_vec = embed_texts([query])
            if q_vec.shape[1] != self.index.d:
                raise RuntimeError(f"Query vector dim {q_vec.shape[1]} != FAISS index dim {self.index.d}")

            search_k = min(int(self.index.ntotal), max(top_k * 8, 40))
            scores, indices = self.index.search(q_vec, search_k)

            candidates: list[dict[str, Any]] = []
            for score, idx in zip(scores[0], indices[0]):
                if idx < 0 or idx >= len(self.records):
                    continue
                rec = self.records[int(idx)]
                if rec.get("destination_key") != dest_key:
                    continue
                if rec.get("kind") == "meteorology" and rec.get("scope_key") != travel_dates:
                    continue
                boosted = float(score) + (0.08 if rec.get("kind") == "meteorology" else 0.0)
                candidates.append({**rec, "score": round(boosted, 4)})

            candidates.sort(key=lambda r: r["score"], reverse=True)

            # Ensure representation across meteorology, travel_guide, and encyclopedia
            selected: list[dict[str, Any]] = []
            used_hashes: set[str] = set()
            for kind in ("meteorology", "travel_guide", "encyclopedia"):
                match = next((c for c in candidates if c.get("kind") == kind), None)
                if match and match["chunk_hash"] not in used_hashes:
                    selected.append(match)
                    used_hashes.add(match["chunk_hash"])

            for cand in candidates:
                if len(selected) >= top_k:
                    break
                if cand["chunk_hash"] not in used_hashes:
                    selected.append(cand)
                    used_hashes.add(cand["chunk_hash"])

            return selected, int(self.index.ntotal)
