"""Back up the local documentation library and verify a disposable Kiri restore."""
import argparse
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from time import monotonic, sleep
from zoneinfo import ZoneInfo

import httpx

from benchmark_phase6 import snapshot_catalog
from maintidoc.config import DATA_ROOT, PROJECT_ROOT
from maintidoc.storage import Store


SOURCE = 'http://127.0.0.1:6333'
PREFIX = 'maintidoc-phase07-recovery-'
DOCUMENT = 'SAN-MAN-001'


def docker(*arguments):
    return subprocess.check_output(['docker', '--context', 'kiri', *arguments],
                                   cwd=PROJECT_ROOT, text=True, timeout=120).strip()


def call(client, method, path, **options):
    response = client.request(method, path, **options)
    response.raise_for_status()
    data = response.json()
    if data.get('status') != 'ok':
        raise RuntimeError(f'Qdrant did not complete {method} {path}.')
    return data['result']


def fingerprint(points):
    encoded = json.dumps(sorted(points, key=lambda point: str(point['id'])),
                         sort_keys=True, ensure_ascii=True, separators=(',', ':'))
    return {'count': len(points), 'sha256': sha256(encoded.encode()).hexdigest()}


def vectors(client, collection):
    points, offset = [], None
    while True:
        options = {'limit': 256, 'with_payload': True, 'with_vector': True}
        if offset is not None:
            options['offset'] = offset
        page = call(client, 'POST', f'/collections/{collection}/points/scroll', json=options)
        points.extend(page['points'])
        offset = page['next_page_offset']
        if offset is None:
            return points


def collections(client):
    return {item['name'] for item in call(client, 'GET', '/collections')['collections']}


def catalog_identity(path):
    with closing(sqlite3.connect(path.joinpath('catalog.sqlite3').as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        namespace = db.execute("SELECT value FROM library_settings WHERE key='qdrant_namespace'").fetchone()
        if not namespace or not re.fullmatch(r'maintidoc_[0-9a-f]+', namespace[0]):
            raise RuntimeError('The catalog has no valid Qdrant namespace.')
        digest = sha256('\n'.join(db.iterdump()).encode()).hexdigest()
        return namespace[0], digest


def save_snapshot(client, collection, directory):
    metadata = call(client, 'POST', f'/collections/{collection}/snapshots')
    name = metadata['name']
    if Path(name).name != name or not name.endswith('.snapshot'):
        raise RuntimeError('Invalid snapshot filename.')
    path = directory / f'{collection}.snapshot'
    digest = sha256()
    with client.stream('GET', f'/collections/{collection}/snapshots/{name}') as response:
        response.raise_for_status()
        with path.open('xb') as stream:
            for chunk in response.iter_bytes():
                digest.update(chunk)
                stream.write(chunk)
    checksum = digest.hexdigest()
    if metadata.get('checksum') and metadata['checksum'] != checksum:
        raise RuntimeError(f'Snapshot checksum changed for {collection}.')
    return {'sha256': checksum, 'bytes': path.stat().st_size, 'file': path.name}


def wait_ready(client):
    start = monotonic()
    for _ in range(80):
        try:
            if client.get('/readyz', timeout=1).is_success:
                return round(monotonic() - start, 3)
        except httpx.RequestError:
            pass
        sleep(.25)
    raise RuntimeError('Qdrant did not reach readiness.')


def search_probe(library, client_url, namespace, points_by_collection):
    """Search both modalities through the production Store with vectors from the backup."""
    with Store(library, url=client_url) as store:
        builds = store.authorized_builds(['san-demo'], [DOCUMENT])
        if len(builds) != 1 or store.namespace != namespace:
            raise RuntimeError('The recovered catalog does not match the demonstration corpus.')
        build = builds[0]
        result = {}
        for modality in ('text', 'image'):
            collection = store.collection_name(modality, build['encoders'][modality])
            element_type = 'table' if modality == 'text' else 'image'
            desired = {item['id'] for item in store.elements(build['build_id'])
                       if item['page'] == 5 and item['type'] == element_type}
            points = [point for point in points_by_collection[collection]
                      if point['payload'].get('build_id') == build['build_id']
                      and point['payload'].get('element_id') in desired]
            if not points:
                raise RuntimeError(f'No page-5 {modality} probe in the active collection.')
            point = min(points, key=lambda item: str(item['id']))
            hits = store.search(point['vector'], modality, ['san-demo'], [DOCUMENT], 8)
            pages = [{'id': hit['id'], 'page': hit['page'], 'build_id': hit['build_id']} for hit in hits]
            if not pages or pages[0]['page'] != 5:
                raise RuntimeError(f'The {modality} probe did not recover its page-5 reference.')
            if store.search(point['vector'], modality, ['san-other'], [DOCUMENT], 8):
                raise RuntimeError('Recovered documents escaped their access scope.')
            store.asset_path(build['build_id'], 'original.pdf').stat()
            result[modality] = pages
        return result


def run(backup, output, project, port):
    import os
    if os.environ.get('MAINTIDOC_IDENTITY_DB'):
        raise ValueError('Run this operator test from a separate local shell.')
    if not project.startswith(PREFIX) or not 1024 <= port < 65535 or {port, port + 1} & {6333, 6334}:
        raise ValueError('The recovery test needs its own Compose project and loopback ports.')
    target = f'http://127.0.0.1:{port}'
    engine = json.loads(docker('version', '--format', '{{json .Server}}'))
    if not any(component.get('Name') == 'Kiri' for component in engine.get('Components', [])):
        raise RuntimeError('The selected context is not Kiri.')
    published = docker('ps', '--filter', 'publish=6333', '--format', '{{.Names}}	{{.Ports}}')
    owners = [row.split('	', 1)[0] for row in published.splitlines() if '127.0.0.1:6333' in row]
    if len(owners) != 1:
        raise RuntimeError('Could not associate the local source port with a unique Kiri container.')
    backup.mkdir(parents=True)
    backup.chmod(0o700)
    output.parent.mkdir(parents=True, exist_ok=True)
    library = backup / 'library'
    namespace, catalog_digest = catalog_identity(DATA_ROOT)
    snapshot_catalog(DATA_ROOT, library)
    if catalog_identity(library) != (namespace, catalog_digest):
        raise RuntimeError('Catalog changed while taking the backup. Retry without ingestion.')
    revision = docker('inspect', '--format', '{{.Config.Image}}', owners[0])
    settings = {**os.environ, 'MAINTIDOC_QDRANT_HTTP_PORT': str(port), 'MAINTIDOC_QDRANT_GRPC_PORT': str(port + 1)}
    compose = ['docker', '--context', 'kiri', 'compose', '-p', project]
    def operate(*args):
        subprocess.run([*compose, *args], cwd=PROJECT_ROOT, env=settings, check=True, timeout=180)

    before = docker('ps', '-aq', '--filter', f'label=com.docker.compose.project={project}')
    existing_volume = docker('volume', 'ls', '-q', '--filter', f'label=com.docker.compose.project={project}')
    if before or existing_volume:
        raise RuntimeError('Use a fresh recovery project with an empty volume.')
    report = {'date': datetime.now(ZoneInfo('Africa/Casablanca')).isoformat(timespec='seconds'),
              'status': 'running', 'runtime': 'Kiri', 'qdrant_image': revision, 'project': project,
              'source_url': SOURCE, 'target_url': target, 'catalog_sha256': catalog_digest, 'snapshots': {}}
    with httpx.Client(base_url=SOURCE, timeout=30, trust_env=False) as source, httpx.Client(
            base_url=target, timeout=30, trust_env=False) as destination:
        selected = sorted(name for name in collections(source) if name.startswith(namespace + '_'))
        if not selected:
            raise RuntimeError('The source has no collections for the captured catalog.')
        initial = {name: vectors(source, name) for name in selected}
        source_probes = search_probe(library, SOURCE, namespace, initial)
        for name in selected:
            report['snapshots'][name] = {**save_snapshot(source, name, backup),
                                         'source': fingerprint(initial[name])}
        if catalog_identity(DATA_ROOT) != (namespace, catalog_digest) or any(
                fingerprint(vectors(source, name)) != report['snapshots'][name]['source'] for name in selected):
            raise RuntimeError('Source data changed while taking the backup. Retry without ingestion.')
        (backup / 'backup-manifest.json').write_text(json.dumps(report, indent=2) + '\n')
        start = monotonic()
        operate('up', '-d', '--wait', 'qdrant')
        wait_ready(destination)
        report['startup_seconds'] = round(monotonic() - start, 3)
        if collections(destination):
            raise RuntimeError('The target must be empty before recovery.')
        if source.get('/').json()['version'] != destination.get('/').json()['version']:
            raise RuntimeError('Recovery test expected the same Qdrant version on both sides.')
        start = monotonic()
        for name, snapshot in report['snapshots'].items():
            with (backup / snapshot['file']).open('rb') as stream:
                call(destination, 'POST', f'/collections/{name}/snapshots/upload',
                     params={'priority': 'snapshot', 'wait': 'true', 'checksum': snapshot['sha256']},
                     files={'snapshot': (snapshot['file'], stream, 'application/octet-stream')})
        report['restore_seconds'] = round(monotonic() - start, 3)
        for label in ('restored', 'restarted', 'recreated'):
            if label == 'restarted':
                start = monotonic()
                operate('restart', 'qdrant')
                wait_ready(destination)
                report['restart_seconds'] = round(monotonic() - start, 3)
            elif label == 'recreated':
                start = monotonic()
                operate('down')
                operate('up', '-d', '--wait', 'qdrant')
                wait_ready(destination)
                report['recreate_seconds'] = round(monotonic() - start, 3)
            current = {name: vectors(destination, name) for name in selected}
            for name in selected:
                summary = fingerprint(current[name])
                if summary != report['snapshots'][name]['source']:
                    raise RuntimeError(f'Point IDs, payloads or vectors differed: {name} ({label}).')
                report['snapshots'][name][label] = summary
            probes = search_probe(library, target, namespace, current)
            if any({hit['id'] for hit in probes[mode]} != {hit['id'] for hit in source_probes[mode]}
                   for mode in ('text', 'image')):
                raise RuntimeError(f'Recovered retrieval differs from source: {label}.')
            report[label] = {'readiness': True, 'denied_other_group': True,
                             'text_top': probes['text'][0], 'image_top': probes['image'][0]}
        report['source_unchanged'] = (
            catalog_identity(DATA_ROOT) == (namespace, catalog_digest)
            and all(fingerprint(vectors(source, name)) == report['snapshots'][name]['source'] for name in selected)
        )
        if not report['source_unchanged']:
            raise RuntimeError('Source was changed during the test.')
    report['status'] = 'passed'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup', type=Path, required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--port', type=int, default=16333)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.backup.resolve(), args.output.resolve(), args.project, args.port)
    except (ValueError, RuntimeError, httpx.HTTPError, subprocess.SubprocessError) as exc:
        print(f'Échec du contrôle Qdrant. {exc}', file=sys.stderr)
        raise SystemExit(1) from exc
