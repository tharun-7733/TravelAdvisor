"""Persistent FAISS vector retrieval for destination-specific travel cost guidance."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
_STORE_DIR = Path(__file__).resolve().parent.parent / "vector_store" / "budget_faiss"


def _embed(texts: list[str]) -> np.ndarray:
    key = (os.getenv("OPENROUTER_API_KEY_2") or os.getenv("OPENROUTER_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("Configure an OpenRouter key to create budget guidance embeddings.")
    client = OpenAI(api_key=key, base_url="https://openrouter.ai/api/v1", timeout=20.0)
    response = client.embeddings.create(
        model=os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"), input=texts
    )
    vectors = np.asarray([item.embedding for item in response.data], dtype=np.float32)
    faiss.normalize_L2(vectors)
    return vectors


class BudgetFAISSStore:
    """Persist cost passages and cosine-search them by destination and trip needs."""

    def __init__(self, store_dir: Path | None = None):
        self.directory = store_dir or _STORE_DIR
        self.index_path = self.directory / "budget.index"
        self.meta_path = self.directory / "metadata.json"

    def search(self, destination: str, passages: list[dict[str, str]], query: str, top_k: int = 5) -> list[dict[str, str]]:
        records: list[dict[str, Any]] = []
        index = None
        if self.index_path.exists() and self.meta_path.exists():
            try:
                metadata = json.loads(self.meta_path.read_text(encoding="utf-8"))
                index = faiss.read_index(str(self.index_path))
                records = metadata["records"]
                if index.ntotal != len(records):
                    index, records = None, []
            except Exception:
                index, records = None, []

        known = {r["id"] for r in records}
        fresh = []
        for passage in passages:
            body = passage.get("text", "").strip()
            if not body:
                continue
            pid = hashlib.sha256(f"{destination.lower()}|{passage.get('topic')}|{body}".encode()).hexdigest()
            if pid not in known:
                fresh.append({"id": pid, "destination": destination.lower(), "topic": passage.get("topic", "costs"),
                              "text": body, "url": passage.get("url", "")})

        if fresh:
            vectors = _embed([r["text"] for r in fresh])
            if index is None or index.d != vectors.shape[1]:
                index, records = faiss.IndexFlatIP(vectors.shape[1]), []
            index.add(vectors)
            records.extend(fresh)
            self.directory.mkdir(parents=True, exist_ok=True)
            faiss.write_index(index, str(self.index_path))
            self.meta_path.write_text(json.dumps({"records": records}, ensure_ascii=False, indent=2), encoding="utf-8")

        if index is None or not records:
            return []
        vector = _embed([query])
        scores, ids = index.search(vector, min(index.ntotal, max(top_k * 8, 30)))
        hits = []
        for score, idx in zip(scores[0], ids[0]):
            if idx >= 0 and records[int(idx)]["destination"] == destination.lower():
                hits.append({**records[int(idx)], "score": float(score)})
        return sorted(hits, key=lambda item: item["score"], reverse=True)[:top_k]
