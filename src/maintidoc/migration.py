"""Copy embedded vector collections to the configured server without re-embedding."""
from pathlib import Path
from qdrant_client import QdrantClient, models
from .storage import Store


def migrate_qdrant(root: Path) -> dict:
    """Preserve point/build IDs and legacy files; rerunning upserts the same IDs.

    Stop embedded owners and ingestion before migration. Catalog rows and active
    pointers are untouched; only the library namespace is initialized if absent.
    """
    root = Path(root).resolve()
    if not (root / 'catalog.sqlite3').is_file() or not (root / 'qdrant/meta.json').is_file():
        raise ValueError(f'No existing embedded library at {root}; ingest a new library normally.')
    with Store(root) as target:
        if target.embedded:
            raise ValueError('Migration requires a server MAINTIDOC_QDRANT_URL, not :local:.')
        try:
            source = QdrantClient(path=str(root / 'qdrant'))
        except Exception as exc:
            raise RuntimeError('Stop the embedded Streamlit/notebook/CLI owner before migrating this library.') from exc
        report = []
        try:
            for entry in source.get_collections().collections:
                info = source.get_collection(entry.name)
                destination = f'{target.namespace}_{entry.name}'
                if not target.qdrant.collection_exists(destination):
                    target.qdrant.create_collection(destination, vectors_config=info.config.params.vectors)
                elif target.qdrant.get_collection(destination).config.params.vectors != info.config.params.vectors:
                    raise ValueError(f'Incompatible target collection: {destination}')
                offset = None
                copied = 0
                while True:
                    points, offset = source.scroll(entry.name, limit=128, offset=offset,
                                                   with_payload=True, with_vectors=True)
                    if points:
                        target.qdrant.upsert(destination, points=[models.PointStruct(
                            id=p.id, vector=p.vector, payload=p.payload) for p in points], wait=True)
                        # Verify IDs and payloads after every acknowledged batch.
                        stored = {str(p.id): p for p in target.qdrant.retrieve(
                            destination, ids=[p.id for p in points], with_payload=True)}
                        if any(str(p.id) not in stored or stored[str(p.id)].payload != p.payload for p in points):
                            raise RuntimeError(f'Migration verification failed for {destination}')
                        copied += len(points)
                    if offset is None:
                        break
                if copied != source.count(entry.name, exact=True).count:
                    raise RuntimeError('Source changed during migration; stop ingestion and retry.')
                report.append({'source': entry.name, 'destination': destination, 'copied': copied})
        finally:
            source.close()
        return {'library': str(root), 'namespace': target.namespace, 'url': target.url,
                'collections': report, 'copied': sum(c['copied'] for c in report)}
