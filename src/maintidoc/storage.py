"""Durable corpus catalog with Docker Qdrant or explicit embedded test indexes.

SQLite owns the active-build pointer. Files and vectors are staged first; publishing
that pointer is the only operation that makes a complete build searchable. Server
collections are isolated by a stable library namespace stored in SQLite.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from qdrant_client import QdrantClient, models
from .config import qdrant_url


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _collection(modality: str, encoder: dict) -> str:
    return f"{modality}_{hashlib.sha256(_json(encoder).encode()).hexdigest()[:24]}"


def _validate_vector(vector, dimensions: int) -> list[float]:
    values = [float(v) for v in vector]
    if len(values) != dimensions:
        raise ValueError(f"Embedding dimension mismatch: expected {dimensions}, got {len(values)}. Use the recorded encoder or reindex.")
    if not all(math.isfinite(v) for v in values) or not any(values):
        raise ValueError("Embedding must contain finite values and have nonzero norm.")
    return values


class Store:
    """Keep metadata/files locally and connect vectors to the configured backend."""

    def __init__(self, root: Path, *, url: str | None = None, catalog_only=False, timeout=5.0):
        self.root = Path(root).resolve()
        self._lock = threading.RLock()
        self._closed = False
        if catalog_only:
            # Exact document lookups need only the published catalog, opened read-only.
            self.qdrant = None
            catalog = (self.root / 'catalog.sqlite3').as_uri() + '?mode=ro'
            self.db = sqlite3.connect(catalog, uri=True, timeout=timeout)
            self.db.row_factory = sqlite3.Row
            return
        self.root.mkdir(parents=True, exist_ok=True)
        self.url = qdrant_url() if url is None else url
        self.embedded = self.url == ':local:'
        try:
            if self.embedded:
                self.qdrant = QdrantClient(path=str(self.root / "qdrant"), force_disable_check_same_thread=True)
            else:
                self.qdrant = QdrantClient(url=self.url, timeout=15)
                self.qdrant.get_collections()  # Fail early rather than report a working catalog with no vectors.
        except Exception as exc:
            if hasattr(self, 'qdrant'):
                self.qdrant.close()
            if not self.embedded:
                raise RuntimeError(f'Cannot connect to Qdrant at {self.url}. Run docker compose up -d --wait qdrant. {exc}') from exc
            raise RuntimeError(
                f"Cannot open vector store at {self.root / 'qdrant'}. Stop the other MaintiDoc UI/CLI process using this directory; verify its permissions. {exc}"
            ) from exc
        try:
            self.db = sqlite3.connect(self.root / "catalog.sqlite3", check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY, active_build TEXT, active INTEGER NOT NULL DEFAULT 0,
                    groups_json TEXT NOT NULL, policy_version INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    document_id TEXT NOT NULL, revision TEXT NOT NULL, source_hash TEXT NOT NULL,
                    PRIMARY KEY(document_id,revision)
                );
                CREATE TABLE IF NOT EXISTS builds (
                    build_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL, metadata_json TEXT NOT NULL, error TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(document_id)
                );
                CREATE TABLE IF NOT EXISTS elements (
                    build_id TEXT NOT NULL, element_id TEXT NOT NULL, data_json TEXT NOT NULL,
                    PRIMARY KEY(build_id,element_id),
                    FOREIGN KEY(build_id) REFERENCES builds(build_id)
                );
                CREATE TABLE IF NOT EXISTS library_settings (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
            """)
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO library_settings VALUES ('qdrant_namespace', ?)",
                                ('maintidoc_' + uuid.uuid4().hex,))
            self.namespace = self.db.execute("SELECT value FROM library_settings WHERE key='qdrant_namespace'").fetchone()[0]
        except Exception as exc:
            self.qdrant.close()
            raise RuntimeError(f"Cannot open metadata database at {self.root}: {exc}") from exc

    def collection_name(self, modality: str, encoder: dict) -> str:
        """A restored/moved catalog keeps its server collections; other libraries stay isolated."""
        name = _collection(modality, encoder)
        return name if self.embedded else f'{self.namespace}_{name}'

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self._lock:
            if not self._closed:
                if self.qdrant is not None:
                    self.qdrant.close()
                self.db.close()
                self._closed = True

    def start_build(self, spec: dict, source_hash: str, fingerprint: str, encoders: dict) -> str:
        """Reserve an immutable source revision and a new invisible staging build."""
        for key in ("document_id", "revision", "source", "equipment_family", "allowed_groups"):
            if key not in spec:
                raise ValueError(f"Missing corpus field: {key}")
        if not spec["document_id"] or not spec["revision"]:
            raise ValueError("Document ID and revision must be nonempty.")
        groups = self._groups(spec["allowed_groups"])
        for modality in ("text", "image"):
            descriptor = encoders[modality]
            if not all(k in descriptor for k in ("name", "revision", "dimensions", "normalized")) or int(descriptor["dimensions"]) < 1:
                raise ValueError(f"Incomplete encoder descriptor for {modality}")
        build_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        metadata = {**spec, "allowed_groups": groups, "source_hash": source_hash,
                    "fingerprint": fingerprint, "encoders": encoders, "counts": {}}
        with self._lock, self.db:
            previous = self.db.execute("SELECT source_hash FROM revisions WHERE document_id=? AND revision=?", (spec["document_id"], spec["revision"])).fetchone()
            if previous and previous[0] != source_hash:
                raise ValueError("This document revision already has different source bytes. Assign a new revision before updating.")
            self.db.execute("INSERT OR IGNORE INTO documents(document_id,groups_json) VALUES (?,?)", (spec["document_id"], _json(groups)))
            current = self.db.execute("SELECT active_build,policy_version FROM documents WHERE document_id=?", (spec["document_id"],)).fetchone()
            metadata["base_active_build"] = current["active_build"]
            metadata["base_policy_version"] = current["policy_version"]
            self.db.execute("INSERT OR IGNORE INTO revisions VALUES (?,?,?)", (spec["document_id"], spec["revision"], source_hash))
            self.db.execute("INSERT INTO builds VALUES (?,?,?,?,?,?,?)", (build_id, spec["document_id"], fingerprint, "staging", _json(metadata), None, now))
        return build_id

    def matching_build(self, document_id: str, fingerprint: str) -> dict | None:
        """Return only the currently published, enabled matching build."""
        with self._lock:
            row = self.db.execute("SELECT b.build_id FROM documents d JOIN builds b ON d.active_build=b.build_id WHERE d.document_id=? AND d.active=1 AND b.fingerprint=? AND b.status='ready'", (document_id, fingerprint)).fetchone()
            return self.get_build(row[0]) if row else None

    def get_build(self, build_id: str) -> dict:
        with self._lock:
            row = self.db.execute("SELECT * FROM builds WHERE build_id=?", (build_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown build: {build_id}")
            return {**json.loads(row["metadata_json"]), "build_id": row["build_id"],
                    "status": row["status"], "error": row["error"], "created_at": row["created_at"]}

    def publish(self, build_id: str, elements: list[dict], vectors: dict[str, list[list[float]]], source_pdf: Path, report: dict | None = None) -> None:
        """Persist originals/elements/vectors, then atomically activate the build.

        Failures leave staged artifacts for explicit cleanup and retain the old
        published build. Never mutate vectors or files of a published build.
        """
        with self._lock:
            build = self.get_build(build_id)
            if build["status"] != "staging":
                raise ValueError("Only a staging build can be published.")
            try:
                current = self.db.execute("SELECT active_build,policy_version FROM documents WHERE document_id=?", (build["document_id"],)).fetchone()
                if current["active_build"] != build["base_active_build"] or current["policy_version"] != build["base_policy_version"]:
                    raise ValueError("Document revision or permissions changed while this build was staging. Retry ingestion from the current state.")
                source_pdf = Path(source_pdf)
                if hashlib.sha256(source_pdf.read_bytes()).hexdigest() != build["source_hash"]:
                    raise ValueError("Source changed after ingestion began; retry with a consistent source snapshot.")
                ids = [e["id"] for e in elements]
                if len(ids) != len(set(ids)):
                    raise ValueError("Duplicate element IDs in build.")
                if not elements:
                    raise ValueError("No extractable evidence; OCR may be needed in Phase 2.")
                prepared = {}
                for modality in ("text", "image"):
                    selected = [e for e in elements if (e["type"] == "image") == (modality == "image")]
                    encoded = vectors.get(modality, [])
                    if len(selected) != len(encoded):
                        raise ValueError(f"{modality} vector count does not match extracted elements.")
                    dimensions = int(build["encoders"][modality]["dimensions"])
                    prepared[modality] = [(e, _validate_vector(v, dimensions)) for e, v in zip(selected, encoded)]
                folder = self.root / "builds" / build_id
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "assets").mkdir(exist_ok=True)
                if report is not None:
                    build["extraction_report"] = report
                    (folder / "extraction.json").write_text(_json(report), encoding="utf-8")
                shutil.copyfile(source_pdf, folder / "original.pdf")
                if hashlib.sha256((folder / "original.pdf").read_bytes()).hexdigest() != build["source_hash"]:
                    raise ValueError("Copied source checksum mismatch; source may have changed during copy.")
                persisted = {}
                for number, element in enumerate(elements):
                    if element["type"] not in ("text", "table", "image") or int(element["page"]) < 1:
                        raise ValueError("Invalid element type or one-based page.")
                    data = {**element, "document_id": build["document_id"], "revision": build["revision"], "build_id": build_id}
                    if element.get("asset"):
                        original = Path(element["asset"])
                        relative = Path("assets") / f"{number:06d}{original.suffix.lower()}"
                        shutil.copyfile(original, folder / relative)
                        data["asset"] = relative.as_posix()
                    persisted[element["id"]] = data
                for modality, candidates in prepared.items():
                    collection = self.collection_name(modality, build["encoders"][modality])
                    if not self.qdrant.collection_exists(collection):
                        self.qdrant.create_collection(collection_name=collection, vectors_config=models.VectorParams(size=int(build["encoders"][modality]["dimensions"]), distance=models.Distance.COSINE))
                    points = [models.PointStruct(id=str(uuid.uuid5(uuid.UUID(build_id), e["id"])), vector=v,
                              payload={"build_id": build_id, "element_id": e["id"]}) for e, v in candidates]
                    for offset in range(0, len(points), 128):
                        self.qdrant.upsert(collection_name=collection, points=points[offset:offset + 128], wait=True)
                build["counts"] = {kind: sum(e["type"] == kind for e in elements) for kind in ("text", "table", "image")}
                build["source_asset"] = "original.pdf"
                with self.db:
                    self.db.executemany("INSERT INTO elements VALUES (?,?,?)", [(build_id, k, _json(v)) for k, v in persisted.items()])
                    self.db.execute("UPDATE builds SET status='ready',metadata_json=? WHERE build_id=?", (_json(build), build_id))
                    self.db.execute("UPDATE documents SET active_build=?,active=1,groups_json=?,policy_version=policy_version+1 WHERE document_id=?", (build_id, _json(build["allowed_groups"]), build["document_id"]))
            except Exception as exc:
                self.fail_build(build_id, str(exc))
                raise

    def fail_build(self, build_id: str, error: str):
        with self._lock, self.db:
            self.db.execute("UPDATE builds SET status='failed',error=? WHERE build_id=? AND status='staging'", (str(error), build_id))

    def elements(self, build_id: str) -> list[dict]:
        with self._lock:
            self.get_build(build_id)
            return [json.loads(r[0]) for r in self.db.execute("SELECT data_json FROM elements WHERE build_id=? ORDER BY rowid", (build_id,))]

    def inventory(self) -> list[dict]:
        """Administrative inventory, including disabled and failed documents."""
        with self._lock:
            result = []
            for document in self.db.execute("SELECT * FROM documents ORDER BY document_id").fetchall():
                rows = self.db.execute("SELECT build_id FROM builds WHERE document_id=? ORDER BY created_at DESC", (document["document_id"],)).fetchall()
                build_id = document["active_build"] or (rows[0][0] if rows else None)
                data = self.get_build(build_id) if build_id else {"document_id": document["document_id"]}
                result.append({**data, "active_build": document["active_build"], "active": bool(document["active"]),
                               "allowed_groups": json.loads(document["groups_json"]), "build_count": len(rows), "policy_version": document["policy_version"]})
            return result

    def _authorized(self, groups: list[str], document_ids: list[str] | None) -> list[dict]:
        from .auth_boundary import authorize_groups
        authorize_groups(groups)
        permitted = set(self._groups(groups))
        if not permitted or document_ids == []:
            return []
        return [d for d in self.inventory() if d["active"] and d["status"] == "ready"
                and permitted.intersection(d["allowed_groups"])
                and (document_ids is None or d["document_id"] in document_ids)]

    def authorized_inventory(self, groups: list[str]) -> list[dict]:
        with self._lock:
            return self._authorized(groups, None)

    def search(self, vector: list[float], modality: str, groups: list[str], document_ids: list[str] | None = None, limit: int = 8) -> list[dict]:
        """Filter active permitted builds before vector ranking, never afterward."""
        if modality not in ("text", "image") or not 1 <= limit <= 100:
            raise ValueError("Search requires text/image modality and limit between 1 and 100.")
        with self._lock:
            allowed = self._authorized(groups, document_ids)
            if not allowed:
                return []
            profiles = {_json(b["encoders"][modality]) for b in allowed}
            if len(profiles) != 1:
                raise ValueError("Selected documents use different encoder profiles. Select one compatible scope or reindex with a shared encoder.")
            encoder = allowed[0]["encoders"][modality]
            values = _validate_vector(vector, int(encoder["dimensions"]))
            collection = self.collection_name(modality, encoder)
            if not self.qdrant.collection_exists(collection):
                raise RuntimeError("Published vector collection is missing. Run uv run maintidoc migrate-qdrant for existing embedded data, or restore/rebuild the affected library.")
            hits = self.qdrant.query_points(collection_name=collection, query=values, limit=limit,
                query_filter=models.Filter(must=[models.FieldCondition(key="build_id", match=models.MatchAny(any=[b["build_id"] for b in allowed]))]), with_payload=True).points
            result = []
            for rank, hit in enumerate(hits, 1):
                payload = hit.payload
                row = self.db.execute("SELECT data_json FROM elements WHERE build_id=? AND element_id=?", (payload["build_id"], payload["element_id"])).fetchone()
                if row is None:
                    raise RuntimeError("Vector/metadata inconsistency. Restore a consistent backup or reindex.")
                result.append({**json.loads(row[0]), "rank": rank, "score": float(hit.score), "score_type": "cosine"})
            return result

    def authorized_elements(self, groups: list[str], document_ids: list[str] | None = None) -> list[dict]:
        """Return only active permitted records before lexical ranking or evidence access."""
        with self._lock:
            return [{**element, 'equipment_family': build['equipment_family']}
                    for build in self._authorized(groups, document_ids)
                    for element in self.elements(build['build_id'])]

    def authorized_builds(self, groups: list[str], document_ids: list[str] | None = None) -> list[dict]:
        """Snapshot the current active, permitted index profiles for request planning."""
        with self._lock:
            return self._authorized(groups, document_ids)

    def deactivate(self, document_id: str):
        """Remove a document from retrieval without destroying revision history."""
        with self._lock, self.db:
            cursor = self.db.execute("UPDATE documents SET active=0,policy_version=policy_version+1 WHERE document_id=?", (document_id,))
            if cursor.rowcount != 1:
                raise KeyError(f"Unknown document: {document_id}")

    @staticmethod
    def _groups(groups):
        if not isinstance(groups, list) or any(not isinstance(g, str) or not g.strip() for g in groups):
            raise ValueError("Access groups must be a list of nonempty strings.")
        return sorted(set(groups))

    def set_groups(self, document_id: str, groups: list[str]):
        """Advance the policy epoch only for a real access-list change.

        Reusing an unchanged build calls this method too. A no-op must not make
        evidence stale while another client is generating an answer.
        """
        groups = self._groups(groups)
        encoded = _json(groups)
        with self._lock, self.db:
            cursor = self.db.execute("UPDATE documents SET groups_json=?,policy_version=policy_version+1 WHERE document_id=? AND groups_json<>?", (encoded, document_id, encoded))
            if cursor.rowcount == 0 and self.db.execute("SELECT 1 FROM documents WHERE document_id=?", (document_id,)).fetchone() is None:
                raise KeyError(f"Unknown document: {document_id}")

    def rollback(self, document_id: str, build_id: str):
        """Activate a complete historical build while preserving the current ACL."""
        with self._lock, self.db:
            build = self.get_build(build_id)
            if build["document_id"] != document_id or build["status"] != "ready":
                raise ValueError("Rollback requires a complete build belonging to this document.")
            if not self.asset_path(build_id, "original.pdf").is_file():
                raise RuntimeError("Historical source snapshot is missing; restore before rollback.")
            self.db.execute("UPDATE documents SET active_build=?,active=1,policy_version=policy_version+1 WHERE document_id=?", (build_id, document_id))

    def cleanup_failed(self) -> dict:
        """Remove uncommitted artifacts; retained audit rows explain failed builds.

        All staging builds are considered abandoned when this explicit command is
        run. Do not call it while a separate ingestion task is preparing a build.
        """
        with self._lock:
            rows = self.db.execute("SELECT build_id FROM builds WHERE status IN ('staging','failed')").fetchall()
            removed = []
            for row in rows:
                build = self.get_build(row[0])
                for modality in ("text", "image"):
                    collection = self.collection_name(modality, build["encoders"][modality])
                    if self.qdrant.collection_exists(collection):
                        self.qdrant.delete(collection_name=collection, points_selector=models.FilterSelector(filter=models.Filter(must=[models.FieldCondition(key="build_id", match=models.MatchValue(value=build["build_id"]))])), wait=True)
                folder = self.root / "builds" / build["build_id"]
                if folder.exists():
                    shutil.rmtree(folder)
                with self.db:
                    self.db.execute("DELETE FROM elements WHERE build_id=?", (build["build_id"],))
                    self.db.execute("UPDATE builds SET status='cleaned',error=COALESCE(error,'Abandoned staging build cleaned') WHERE build_id=?", (build["build_id"],))
                removed.append(build["build_id"])
            return {"removed_builds": removed, "count": len(removed)}

    def scope_token(self, groups: list[str], document_ids: list[str] | None = None) -> str:
        """Fingerprint visible revisions and policies for UI result invalidation."""
        with self._lock:
            visible = [(b["document_id"], b["build_id"], b["policy_version"], b["allowed_groups"]) for b in self._authorized(groups, document_ids)]
            return hashlib.sha256(_json({"groups": sorted(groups), "documents": document_ids, "visible": visible}).encode()).hexdigest()

    def asset_path(self, build_id: str, relative_path: str) -> Path:
        """Resolve stored references without permitting directory traversal.

        This is an administrative/local storage API. Callers opening evidence for
        users must first enforce the same active-build/group scope as search.
        """
        with self._lock:
            import os
            if os.environ.get('MAINTIDOC_IDENTITY_DB'):
                from .auth_boundary import CURRENT_PRINCIPAL, authorize_groups
                principal = CURRENT_PRINCIPAL.get()
                authorize_groups(principal.groups if principal else [])
                if not any(b['build_id']==build_id for b in self._authorized(principal.groups,None)):
                    raise ValueError('Source inaccessible.')
            self.get_build(build_id)
            base = (self.root / "builds" / build_id).resolve()
            target = (base / relative_path).resolve()
            if not target.is_relative_to(base):
                raise ValueError("Asset path escapes its build directory.")
            return target
