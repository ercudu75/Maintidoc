"""Project-relative paths and validation for the explicit corpus allowlist."""
from __future__ import annotations
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_ROOT = Path(os.environ.get('MAINTIDOC_ROOT', Path(__file__).resolve().parents[2])).resolve()
DATA_ROOT = Path(os.environ.get('MAINTIDOC_DATA', PROJECT_ROOT / 'data')).resolve()
MANIFEST = PROJECT_ROOT / 'config' / 'corpus.json'
MODEL_LOCK = PROJECT_ROOT / 'config' / 'model-lock.json'
OLLAMA_MODEL = os.environ.get('MAINTIDOC_MODEL', 'qwen3:4b')


def qdrant_url() -> str:
    """Resolve at connection time so CLI, notebooks and tests share one setting.

    Embedded mode is an explicit offline/test option, never a fallback when the
    Docker service is unavailable.
    """
    value = os.environ.get('MAINTIDOC_QDRANT_URL', 'http://127.0.0.1:6333').strip()
    if value != ':local:' and not value.startswith(('http://', 'https://')):
        raise ValueError('MAINTIDOC_QDRANT_URL must be an HTTP(S) URL or :local:.')
    return value


def ollama_url() -> str:
    """Allow the native default or a configured host endpoint in Compose."""
    value = os.environ.get('MAINTIDOC_OLLAMA_URL', 'http://127.0.0.1:11434').strip()
    address = urlsplit(value)
    if (address.scheme not in {'http', 'https'} or not address.hostname
            or address.username is not None or address.password is not None
            or address.path not in {'', '/'} or address.query or address.fragment):
        raise ValueError('MAINTIDOC_OLLAMA_URL must be an HTTP(S) origin.')
    # Accessing port validates its numeric range before requesting any model.
    if address.port == 0:
        raise ValueError('MAINTIDOC_OLLAMA_URL must use a valid TCP port.')
    return value.rstrip('/')


def load_manifest(path: Path = MANIFEST) -> list[dict]:
    """Load only declared PDFs, resolving source paths against the project root."""
    items = json.loads(path.read_text(encoding='utf-8'))['documents']
    seen = set()
    for item in items:
        required = {'document_id', 'revision', 'source', 'equipment_family', 'allowed_groups'}
        if not required <= item.keys() or not all(isinstance(item[k], str) and item[k].strip() for k in required - {'allowed_groups'}):
            raise ValueError('Corpus entry is missing a nonempty identity/source field.')
        if item['document_id'] in seen:
            raise ValueError(f"Duplicate document ID: {item['document_id']}")
        seen.add(item['document_id'])
        if not isinstance(item['allowed_groups'], list) or not item['allowed_groups'] or not all(isinstance(g, str) and g.strip() for g in item['allowed_groups']):
            raise ValueError('Each corpus document needs at least one permitted group.')
        source = (PROJECT_ROOT / item['source']).resolve()
        if not source.is_relative_to(PROJECT_ROOT) or source.suffix.lower() != '.pdf' or not source.is_file():
            raise ValueError(f'Corpus source must be an existing PDF inside the project: {source}')
        item['source'] = str(source)
    return items
