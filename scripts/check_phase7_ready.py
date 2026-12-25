"""Inspect the local release services without loading models or storing private data."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from time import monotonic
from urllib.parse import urlsplit

import httpx

from maintidoc.config import DATA_ROOT, ollama_url, qdrant_url


MODELS = {'qwen3:4b', 'maintidoc-qwen3-vl:2b'}


def local_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost', '::1'}
            or parsed.username or parsed.query or parsed.fragment):
        raise ValueError('Le profil de démo exige une adresse HTTP sur localhost.')
    return value.rstrip('/')


def readiness(qdrant, web=None):
    checks = {}

    def probe(name, url, details=None):
        started = monotonic()
        try:
            response = httpx.get(url, timeout=3, trust_env=False, follow_redirects=False)
            response.raise_for_status()
            result = {'ok': True, **(details(response.json()) if details else {})}
        except httpx.HTTPStatusError as exc:
            result = {'ok': False, 'error': f'http_{exc.response.status_code}'}
        except (httpx.RequestError, ValueError, KeyError, TypeError) as exc:
            result = {'ok': False, 'error': type(exc).__name__}
        checks[name] = {**result, 'seconds': round(monotonic() - started, 3)}

    qdrant = local_url(qdrant)
    probe('qdrant', f'{qdrant}/readyz')
    ollama = local_url(ollama_url())
    probe('ollama', f'{ollama}/api/version', lambda body: {'version': body['version']})

    def model_info(body):
        installed = {item['name']: item for item in body['models'] if item['name'] in MODELS}
        return {'ok': installed.keys() == MODELS, 'missing': sorted(MODELS - installed.keys()),
                'installed': {name: {'digest': item['digest'], 'bytes': item['size']}
                              for name, item in installed.items()}}

    probe('ollama_models', f'{ollama}/api/tags', model_info)
    try:
        catalog = (DATA_ROOT / 'catalog.sqlite3').resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(catalog, uri=True, timeout=2)) as database:
            active = database.execute("SELECT count(*) FROM documents WHERE active=1 AND active_build IS NOT NULL").fetchone()[0]
        checks['catalog'] = {'ok': active > 0, 'active_documents': active}
    except sqlite3.Error as exc:
        checks['catalog'] = {'ok': False, 'error': type(exc).__name__}
    checks['tesseract'] = {'ok': shutil.which('tesseract') is not None}
    if web:
        probe('streamlit', f'{local_url(web)}/_stcore/health')
    return {'ready': all(check['ok'] for check in checks.values()), 'checks': checks}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qdrant', default=qdrant_url())
    parser.add_argument('--web')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = readiness(args.qdrant, args.web)
    data = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data + '\n')
    print(data)
    raise SystemExit(0 if report['ready'] else 1)
