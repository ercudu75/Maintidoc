"""Coordinate extraction, embedding, and atomic publication without UI dependencies."""
from __future__ import annotations
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from .extraction import EXTRACTION_CONFIG, extract_pdf
from .storage import Store


def ingest(store: Store, spec: dict, encoders, force: bool = False) -> dict:
    """Build from a frozen PDF snapshot; a failed build never replaces the active one."""
    with tempfile.TemporaryDirectory(prefix='maintidoc-ingest-') as directory:
        scratch = Path(directory)
        source = scratch / 'source.pdf'
        shutil.copyfile(spec['source'], source)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        descriptors = encoders.descriptors()
        identity = {'document_id': spec['document_id'], 'revision': spec['revision'],
                    'equipment_family': spec['equipment_family'], 'sha256': digest,
                    'extraction': EXTRACTION_CONFIG, 'encoders': descriptors}
        fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        previous = store.matching_build(spec['document_id'], fingerprint)
        if previous and not force:
            store.set_groups(spec['document_id'], spec['allowed_groups'])
            return {'build_id': previous['build_id'], 'reused': True}
        build_id = store.start_build({**spec, 'source': Path(spec['source']).name,
                                      'extraction_config': EXTRACTION_CONFIG}, digest, fingerprint, descriptors)
        try:
            report = extract_pdf(source, spec['document_id'], spec['revision'], scratch / 'extracted')
            elements = report.pop('elements')
            vectors = {
                'text': encoders.encode_texts([e['text'] for e in elements if e['type'] != 'image']),
                'image': encoders.encode_images([Path(e['asset']) for e in elements if e['type'] == 'image']),
            }
            store.publish(build_id, elements, vectors, source, report=report)
        except Exception as exc:
            store.fail_build(build_id, str(exc))
            raise RuntimeError(f'Ingestion failed for {spec["document_id"]}; previous active build retained. {exc}') from exc
        return {'build_id': build_id, 'reused': False, 'extraction_report': report}


def search(store: Store, encoders, question: str, groups: list[str], document_ids=None,
           visual_query: str = '', limit: int = 8) -> dict:
    """Search authorized active builds and fuse page ranks across separate vector spaces."""
    if not question.strip():
        raise ValueError('Enter a nonempty question.')
    scope_before = store.scope_token(groups, document_ids)
    allowed = [row for row in store.inventory() if row['active']
               and set(groups).intersection(row['allowed_groups'])
               and (document_ids is None or row['document_id'] in document_ids)]
    if not allowed:
        return {'text_hits': [], 'image_hits': [], 'pages': []}
    expected = encoders.descriptors()
    for row in allowed:
        if row['encoders'] != expected:
            raise ValueError('Active index uses another encoder profile. Restore its model lock or reindex before searching.')
    text_hits = store.search(encoders.query(question, 'text'), 'text', groups, document_ids, limit)
    image_hits = (store.search(encoders.query(visual_query, 'image'), 'image', groups, document_ids, limit)
                  if visual_query.strip() else [])
    if store.scope_token(groups, document_ids) != scope_before:
        raise RuntimeError('Library revision or access scope changed during retrieval. Retry the search.')
    return {'text_hits': text_hits, 'image_hits': image_hits, 'pages': fuse_pages(text_hits, image_hits)}


def fuse_pages(*branches: list[dict], k: int = 60) -> list[dict]:
    """RRF combines ranks, with document and revision preventing page-number collisions."""
    pages = {}
    for hits in branches:
        seen = set()
        for rank, hit in enumerate(hits, 1):
            key = (hit['document_id'], hit['revision'], hit['page'], hit['build_id'])
            if key in seen:
                continue
            seen.add(key)
            page = pages.setdefault(key, dict(zip(('document_id','revision','page','build_id'), key), rrf=0.0))
            page['rrf'] += 1 / (k + rank)
    return sorted(pages.values(), key=lambda page: (-page['rrf'], page['document_id'], page['page']))


def evidence_for_pages(store: Store, pages: list[dict], max_chars=8500, max_images=1) -> tuple[list[dict],list[dict]]:
    """Retain the prototype's bounded page evidence for optional local generation."""
    evidence, images = [], []
    remaining = max_chars
    for page in pages:
        for item in store.elements(page['build_id']):
            if item['page'] != page['page']:
                continue
            ref = {key: page[key] for key in ('document_id','revision','build_id','page')}
            ref.update(id=item['id'], type=item['type'])
            if item['type'] == 'image' and len(images) < max_images:
                image = {**ref, 'bytes': store.asset_path(page['build_id'], item['asset']).read_bytes()}
                images.append(image)
                evidence.append({**ref, 'content': 'Original image extracted from the cited PDF.'})
            elif item['type'] != 'image' and remaining > 0:
                text = item['text'][:min(2700, remaining)]
                evidence.append({**ref, 'content': text})
                remaining -= len(text)
    return evidence, images
