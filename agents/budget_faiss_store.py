"""Persistent FAISS vector retrieval for destination-specific travel cost guidance."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
_STORE_DIR = Path(__file__).resolve().parent.parent / "vector_store" / "budget_faiss"
_COST_TERMS = {
    "budget", "cheap", "cost", "costs", "dollar", "dollars", "eat", "eur",
    "euro", "euros", "fare", "fee", "fees", "food", "hostel", "hotel",
    "lodging", "meal", "meals", "mid-range", "night", "nightly", "price",
    "prices", "splurge", "stay", "taxi", "ticket", "tickets", "train",
    "transit", "transport", "usd",
}


def _normalize_destination(name: str) -> str:
    return " ".join((name or "").strip().casefold().split())


def _destination_matches(stored: str, target: str) -> bool:
    s = _normalize_destination(stored)
    t = _normalize_destination(target)
    if not s or not t:
        return False
    if s == t:
        return True
    return s.split(",")[0].strip() == t.split(",")[0].strip()


def _candidate_keys() -> list[str]:
    keys: list[str] = []
    for env_name in ("OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY"):
        val = (os.getenv(env_name) or "").strip()
        if val and val not in keys:
            keys.append(val)
    return keys


def _embed(texts: list[str]) -> np.ndarray:
    keys = _candidate_keys()
    if not keys:
        raise RuntimeError("Configure an OpenRouter key to create budget guidance embeddings.")
    model = os.getenv("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small")
    last_exc: Exception | None = None
    for key in keys:
        try:
            client = OpenAI(api_key=key, base_url="https://openrouter.ai/api/v1", timeout=20.0)
            response = client.embeddings.create(model=model, input=texts)
            vectors = np.asarray([item.embedding for item in response.data], dtype=np.float32)
            faiss.normalize_L2(vectors)
            return vectors
        except Exception as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def _lexical_fallback(destination: str, passages: list[dict[str, str]], query: str, top_k: int) -> list[dict[str, str]]:
    """Deterministic keyword-overlap fallback when embedding API calls fail."""
    query_tokens = set(re.findall(r"[a-z0-9]+", (query or "").casefold())) | _COST_TERMS
    scored: list[dict[str, Any]] = []
    for passage in passages:
        body = (passage.get("text") or "").strip()
        if not body:
            continue
        tokens = re.findall(r"[a-z0-9]+", body.casefold())
        if not tokens:
            continue
        token_set = set(tokens)
        overlap = len(query_tokens & token_set)
        has_numbers = 2.0 if re.search(r"[\$€£¥₹]\s*\d|\d+\s*(?:usd|eur|gbp|jpy|inr|night|meal)", body.casefold()) else 0.0
        score = min(0.99, (overlap / max(len(query_tokens), 1)) + (0.15 if has_numbers else 0.0))
        scored.append({
            "destination": _normalize_destination(destination),
            "topic": passage.get("topic", "costs"),
            "text": body,
            "url": passage.get("url", ""),
            "score": float(score),
            "retrieval_mode": "lexical",
        })
    return sorted(scored, key=lambda item: item["score"], reverse=True)[:top_k]


class BudgetFAISSStore:
    """Persist cost passages and cosine-search them by destination and trip needs."""

    def __init__(self, store_dir: Path | None = None):
        self.directory = store_dir or _STORE_DIR
        self.index_path = self.directory / "budget.index"
        self.meta_path = self.directory / "metadata.json"
        self.last_embedding_error: str | None = None

    def search(self, destination: str, passages: list[dict[str, str]], query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self.last_embedding_error = None
        norm_dest = _normalize_destination(destination)
        records: list[dict[str, Any]] = []
        index: faiss.Index | None = None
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
            topic = passage.get("topic", "costs")
            pid = hashlib.sha256(f"{norm_dest}|{topic}|{body}".encode()).hexdigest()
            if pid not in known:
                fresh.append({
                    "id": pid,
                    "destination": norm_dest,
                    "topic": topic,
                    "text": body,
                    "url": passage.get("url", ""),
                })

        try:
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
            scores, ids = index.search(vector, index.ntotal)
            hits: list[dict[str, Any]] = []
            for score, idx in zip(scores[0], ids[0]):
                if idx >= 0 and _destination_matches(records[int(idx)]["destination"], norm_dest):
                    hits.append({**records[int(idx)], "score": float(score), "retrieval_mode": "faiss"})
            if hits:
                return sorted(hits, key=lambda item: item["score"], reverse=True)[:top_k]
        except Exception as exc:
            self.last_embedding_error = str(exc)

        if passages:
            return _lexical_fallback(destination, passages, query, top_k)
        return []
