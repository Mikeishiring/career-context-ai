"""SQLite-cached local ONNX semantic & hybrid RRF search over BOTH source chunks AND episodes.

- Stores compact float16 vectors in SQLite `embeddings_cache` (50% smaller than float32).
- Indexes both `source_chunks` and `episodes` so paraphrased queries rank episodes AND raw evidence accurately.
- Caches the ONNX session in-process so warm queries inside the localhost Studio UI run in ~30-80ms!
"""
from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path
from typing import Any

from .db import CareerVault, sha256_text
from .triage import group_page

MODEL_ID = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
MAX_TOKENS = 256
BATCH_SIZE = 32

_RUNTIME_CACHE: dict[str, tuple[Any, Any, Any, set[str]]] = {}


def runtime_deps_available() -> bool:
    """Fast O(1) spec check without paying numpy cold-import cost when optional deps are absent."""
    return all(importlib.util.find_spec(pkg) is not None for pkg in ("onnxruntime", "tokenizers", "numpy"))


def _load_runtime(model_dir: str | Path):
    mdir = str(Path(model_dir).expanduser().resolve())
    if mdir in _RUNTIME_CACHE:
        return _RUNTIME_CACHE[mdir]
    if not runtime_deps_available():
        raise RuntimeError(
            "Cached semantic search needs numpy, onnxruntime, and tokenizers (optional)."
        )
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        raise RuntimeError(
            "Cached semantic search needs numpy, onnxruntime, and tokenizers (optional)."
        ) from exc

    p = Path(mdir)
    model_path = p / "model.onnx"
    tok_path = p / "tokenizer.json"
    if not model_path.is_file() or not tok_path.is_file():
        raise FileNotFoundError(f"Expected model.onnx and tokenizer.json in {p}")
    tok = Tokenizer.from_file(str(tok_path))
    tok.enable_truncation(max_length=MAX_TOKENS)
    tok.enable_padding(pad_id=0, pad_token="[PAD]")
    sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    input_names = {i.name for i in sess.get_inputs()}
    bundle = (np, sess, tok, input_names)
    _RUNTIME_CACHE[mdir] = bundle
    return bundle


def _embed_batch(np, sess, tok, input_names: set[str], texts: list[str]):
    vecs = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i : i + BATCH_SIZE]
        encs = tok.encode_batch(batch)
        ids = np.array([e.ids for e in encs], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
        feeds: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in input_names:
            feeds["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
        out = sess.run(None, feeds)[0]
        cls = out[:, 0, :].astype(np.float32)
        norms = np.linalg.norm(cls, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        vecs.append(cls / norms)
    return np.vstack(vecs) if vecs else np.zeros((0, 384), dtype=np.float32)


def _episode_embed_text(ep: dict[str, Any]) -> str:
    parts = [
        ep["title"],
        ep["summary_l1"],
        ep["context_l1"],
        ep["contribution_l1"],
        " ".join(ep["decisions"]),
        ep["outcome_l1"],
        " ".join(ep["tags"]),
    ]
    return "\n".join(p for p in parts if p).strip()


def _cached_episodes(vault: CareerVault, hashes: list[str]) -> dict[str, Any]:
    rows = {}
    for start in range(0, len(hashes), 500):
        batch = hashes[start:start + 500]
        marks = ",".join("?" for _ in batch)
        for row in vault.conn.execute(
            f"""SELECT content_sha256, vector, dtype FROM embeddings_cache
                WHERE model_id=? AND content_sha256 IN ({marks})""",
            [MODEL_ID, *batch],
        ):
            rows[row["content_sha256"]] = row
    return rows


def _episode_vectors(vault: CareerVault, episodes: list[dict[str, Any]]):
    hashes = [sha256_text(_episode_embed_text(ep)) for ep in episodes]
    cached = _cached_episodes(vault, hashes)
    return ([cached[h] for h in hashes if h in cached],
            [ep for h, ep in zip(hashes, episodes) if h in cached])


def sync_embeddings(
    vault: CareerVault,
    model_dir: str | Path,
    *,
    _episodes: list[dict[str, Any]] | None = None,
    _source_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Persist bounded inference batches so interrupted indexing can resume by hash."""
    t0 = time.perf_counter()
    runtime = _load_runtime(model_dir)
    np = runtime[0]
    episodes = _episodes if _episodes is not None else vault.list_episodes()
    texts = (_episode_embed_text(ep) for ep in episodes)
    by_hash = {sha256_text(text): text for text in texts if text}
    cached = _cached_episodes(vault, list(by_hash))
    pending: list[tuple[str, str]] = []
    seen = set(by_hash)
    added = 0

    def flush() -> None:
        nonlocal added
        if not pending:
            return
        vectors = _embed_batch(*runtime, [text for _, text in pending])
        with vault.conn:
            vault.conn.executemany(
                """INSERT OR IGNORE INTO embeddings_cache(content_sha256, model_id, dim, dtype, vector, created_at)
                   VALUES (?,?,?,'float16',?,datetime('now'))""",
                ((key, MODEL_ID, len(vector), vector.astype(np.float16).tobytes())
                 for (key, _), vector in zip(pending, vectors)),
            )
        added += len(pending)
        pending.clear()

    for key, text in by_hash.items():
        if key not in cached:
            pending.append((key, text))
            if len(pending) >= BATCH_SIZE * 4:
                flush()

    # Triage needs only the requested page. A full sync or search covers all chunks.
    sql = """SELECT sc.chunk_sha256, sc.text FROM source_chunks sc
             LEFT JOIN embeddings_cache ec ON ec.content_sha256=sc.chunk_sha256 AND ec.model_id=?
             WHERE ec.content_sha256 IS NULL"""
    if _source_ids is not None:
        sql += " AND sc.source_id IN (SELECT value FROM json_each(?))"
        params = (MODEL_ID, json.dumps(_source_ids))
    else:
        params = (MODEL_ID,)
    for key, text in vault.conn.execute(sql, params):
        if key in seen or not text.strip():
            continue
        seen.add(key)
        pending.append((key, text))
        if len(pending) >= BATCH_SIZE * 4:
            flush()
    flush()
    count_sql = "SELECT COUNT(DISTINCT chunk_sha256) FROM source_chunks"
    if _source_ids is not None:
        count_sql += " WHERE source_id IN (SELECT value FROM json_each(?))"
    total = vault.conn.execute(count_sql, params[1:]).fetchone()[0] + len(episodes)
    return {
        "model": MODEL_ID, "dtype": "float16", "total_items": total,
        "newly_embedded": added, "cached": max(0, total - added),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def _decode_matrix(np, rows: list[Any]):
    if not rows:
        return None
    dtype = np.float16 if rows[0]["dtype"] == "float16" else np.float32
    return np.frombuffer(b"".join(r["vector"] for r in rows), dtype=dtype).reshape(len(rows), -1).astype(np.float32)


def hybrid_search(
    vault: CareerVault,
    query: str,
    model_dir: str | Path,
    *,
    channel: str | None = None,
    limit: int = 12,
    min_similarity: float = 0.45,
) -> dict[str, Any]:
    """Hybrid FTS5 + SQLite-cached float16 ONNX semantic search (RRF) over BOTH sources AND episodes."""
    t0 = time.perf_counter()
    np, sess, tok, input_names = _load_runtime(model_dir)
    episodes = vault.list_episodes()
    sync_stats = sync_embeddings(vault, model_dir, _episodes=episodes)
    t_sync = time.perf_counter()

    # 1. Lexical FTS5 candidates
    fts = vault.search(query, channel=channel, limit=limit * 3)

    # 2. Vectorized cosine similarity over cached source chunks AND episodes
    q_vec = _embed_batch(np, sess, tok, input_names, [QUERY_PREFIX + query])[0]

    # 2a. Source chunks
    sql = """
        SELECT sc.source_id, sc.text, ec.vector, ec.dtype,
               s.channel, s.title, s.event_date, s.sensitivity, s.url
        FROM source_chunks sc
        JOIN embeddings_cache ec ON ec.content_sha256 = sc.chunk_sha256 AND ec.model_id = ?
        JOIN sources s ON s.id = sc.source_id
    """
    params: list[Any] = [MODEL_ID]
    if channel:
        sql += " WHERE s.channel = ?"
        params.append(channel.lower())
    cursor = vault.conn.execute(sql, params)
    sem_by_source: dict[str, dict[str, Any]] = {}
    while rows := cursor.fetchmany(1024):
        mat = _decode_matrix(np, rows)
        sims = mat @ q_vec
        for row, sim in zip(rows, sims.tolist()):
            if sim < min_similarity:
                continue
            sid = row["source_id"]
            prev = sem_by_source.get(sid)
            if prev is None or sim > prev["similarity"]:
                sem_by_source[sid] = {
                    "source_id": sid,
                    "channel": row["channel"],
                    "title": row["title"],
                    "event_date": row["event_date"],
                    "sensitivity": row["sensitivity"],
                    "url": row["url"],
                    "snippet": row["text"][:260].replace("\n", " "),
                    "similarity": round(float(sim), 4),
                }
    sem_sources = sorted(sem_by_source.values(), key=lambda x: x["similarity"], reverse=True)

    # 2b. Episodes semantic ranking
    ep_rows, ep_objs = _episode_vectors(vault, episodes)
    sem_episodes: list[dict[str, Any]] = []
    if ep_rows:
        emat = _decode_matrix(np, ep_rows)
        esims = emat @ q_vec
        for ep, sim in zip(ep_objs, esims.tolist()):
            if sim < min_similarity:
                continue
            sem_episodes.append({
                "episode_id": ep["id"],
                "title": ep["title"],
                "period_label": ep["period_label"],
                "status": ep["status"],
                "role_id": ep["role_id"],
                "snippet": ep["summary_l1"][:220],
                "similarity": round(float(sim), 4),
            })
        sem_episodes.sort(key=lambda x: x["similarity"], reverse=True)

    # 3. Reciprocal Rank Fusion (k=60) for BOTH sources and episodes
    def fuse(fts_list: list[dict[str, Any]], sem_list: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
        scores: dict[str, float] = {}
        recs: dict[str, dict[str, Any]] = {}
        for rank, item in enumerate(fts_list, start=1):
            k = item[key]
            scores[k] = scores.get(k, 0.0) + 1.0 / (60 + rank)
            recs[k] = {**item, "methods": ["fts5"]}
        for rank, item in enumerate(sem_list, start=1):
            k = item[key]
            scores[k] = scores.get(k, 0.0) + 1.0 / (60 + rank)
            if k in recs:
                recs[k]["methods"].append("semantic")
                recs[k]["similarity"] = item["similarity"]
            else:
                recs[k] = {**item, "methods": ["semantic"]}
        out = sorted(recs.values(), key=lambda r: scores[r[key]], reverse=True)[:limit]
        for r in out:
            r["rrf_score"] = round(scores[r[key]], 5)
        return out

    fused_sources = fuse(fts["sources"], sem_sources, "source_id")
    fused_episodes = fuse(fts["episodes"], sem_episodes, "episode_id")

    t_end = time.perf_counter()
    return {
        "query": query,
        "method": "hybrid_fts5_plus_cached_float16_onnx_rrf",
        "sync": sync_stats,
        "query_ms": round((t_end - t_sync) * 1000, 1),
        "total_ms": round((t_end - t0) * 1000, 1),
        "sources": fused_sources,
        "episodes": fused_episodes,
    }


def semantic_triage_unlinked(
    vault: CareerVault,
    model_dir: str | Path,
    *,
    attach_threshold: float = 0.70,
    limit: int = 300,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Score a complete inbox page, including items without a cached match."""
    t0 = time.perf_counter()
    unlinked, next_cursor = vault.inbox_page(limit, cursor)
    episodes = vault.list_episodes()
    if episodes and unlinked:
        ids = [source["id"] for source in unlinked]
        sync_embeddings(vault, model_dir, _episodes=episodes, _source_ids=ids)
        ep_rows, ep_objs = _episode_vectors(vault, episodes)
    else:
        ep_rows = []
    if not ep_rows:
        return {
            "method": "semantic_float16_triage",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            **group_page(unlinked, {}, next_cursor),
        }
    np, _, _, _ = _load_runtime(model_dir)
    ep_mat = _decode_matrix(np, ep_rows)  # (E, D)
    # Bound the similarity matrix even for a page of very long digests.
    best: dict[str, tuple[float, int]] = {}
    for start in range(0, len(ids), 500):
        batch = ids[start:start + 500]
        placeholders = ",".join("?" for _ in batch)
        rows = vault.conn.execute(
            f"""SELECT sc.source_id, ec.vector, ec.dtype
                FROM source_chunks sc
                JOIN embeddings_cache ec ON ec.content_sha256 = sc.chunk_sha256 AND ec.model_id = ?
                WHERE sc.source_id IN ({placeholders})""",
            [MODEL_ID, *batch],
        )
        while chunks := rows.fetchmany(512):
            sims = _decode_matrix(np, chunks) @ ep_mat.T
            for row, scores in zip(chunks, sims):
                sid = row["source_id"]
                idx = int(np.argmax(scores))
                score = float(scores[idx])
                if sid not in best or score > best[sid][0]:
                    best[sid] = (score, idx)

    matches = {}
    for sid, (score, idx) in best.items():
        if score >= attach_threshold:
            ep = ep_objs[idx]
            matches[sid] = {
                "suggested_episode_id": ep["id"], "suggested_episode_title": ep["title"],
                "similarity": round(score, 4), "method": "semantic_float16",
            }
        else:
            matches[sid] = {"best_sim": round(score, 4)}
    return {
        "method": "semantic_float16_triage",
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "attach_threshold": attach_threshold,
        **group_page(unlinked, matches, next_cursor, score_key="similarity"),
    }
