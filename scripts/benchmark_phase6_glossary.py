"""Compare the recorded Phase 6 runs with direct glossary lookup in each profile."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from benchmark_phase6 import PLAN, digest, load_json, PROJECT_ROOT, snapshot_catalog
from benchmark_phase6_cloud import PROFILES, SCENARIOS, OUTPUT as BEFORE, available_keys, run_case
from maintidoc.config import DATA_ROOT
from maintidoc.storage import Store
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_contracts import Principal


def benchmark(repeats, output):
    if os.environ.get('MAINTIDOC_IDENTITY_DB'):
        raise SystemExit('Use the standalone operator profile for the fictional benchmark.')
    before = load_json(BEFORE)
    plan = load_json(PLAN)
    cloud_plan = load_json(SCENARIOS)
    annotations = {row['id']: row for row in load_json(PROJECT_ROOT / plan['retrieval'])['cases']}
    cases = [next(row for row in plan['workflow'] if row['id'] == 'WWPN'), cloud_plan['additional_case']]
    keys = available_keys()
    if not all(key in keys for key in PROFILES['cloud_chain']):
        raise SystemExit('Both configured providers must be available under the local release policy.')
    rows = []
    with TemporaryDirectory(prefix='maintidoc-glossary-') as temp:
        root = Path(temp)
        library = root / 'library'
        snapshot_catalog(DATA_ROOT, library)
        doc = plan['document']
        principal = Principal(subject='phase6-demo-operator', session_id='phase6-demo-operator-session', groups=['san-demo'])
        with Store(library) as store:
            builds = store.authorized_builds(principal.groups, [doc['id']])
            if [b['build_id'] for b in builds] != [before['build']['build_id']]:
                raise SystemExit('The active index differs from the before benchmark.')
        for profile, allowed in PROFILES.items():
            with patch('maintidoc.workflow_backend.configured_cloud_keys',
                       side_effect=lambda: {name: value for name, value in available_keys().items() if name in allowed}):
                with ControlledWorkflow(library, root / profile) as flow:
                    for case in cases:
                        previous = next(row for row in before['rows']
                                        if row['profile'] == profile and row['case']['id'] == case['id'])
                        recorded = [run_case(flow, case, profile, doc, principal, annotations, {}) for _ in range(repeats)]
                        good = all(
                            row['score']['pass'] and row['response']['citations'][0]['page'] == 3
                            and row['model_calls'] == row['mcp_calls'] == 0
                            and any(stage['stage'] == 'glossary_lookup' for stage in row['stages'])
                            for row in recorded
                        )
                        rows.append({'profile': profile, 'case_id': case['id'], 'before_seconds': previous['seconds'],
                                     'before_attempts': previous['model_attempts'],
                                     'after_median_seconds': round(median(r['seconds'] for r in recorded), 3),
                                     'passed': good, 'after': recorded})
                        print(profile, case['id'], rows[-1]['after_median_seconds'], good, flush=True)
    report = {'date': datetime.now(ZoneInfo('Africa/Casablanca')).isoformat(timespec='seconds'),
              'before_sha256': digest(BEFORE), 'index': before['build']['build_id'],
              'reranker_enabled': False, 'repeats_after': repeats, 'results': rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return all(row['passed'] for row in rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats', type=int, default=3, choices=range(1, 11))
    parser.add_argument('--output', type=Path, default=PROJECT_ROOT / 'docs/reports/phase-06-glossary.json')
    args = parser.parse_args()
    raise SystemExit(0 if benchmark(args.repeats, args.output) else 1)
