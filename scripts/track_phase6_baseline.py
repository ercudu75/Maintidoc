"""Import a complete Phase 6 reference or cloud comparison into local MLflow Tracking."""
import argparse
import json
from pathlib import Path

import mlflow

ROOT = Path(__file__).resolve().parents[1]


def track(report_path, tracking_dir, *, cloud=False):
    report = json.loads(report_path.read_text(encoding='utf-8'))
    if report.get('status') != 'complete':
        raise ValueError('Only complete benchmarks can be registered.')
    tracking_dir.mkdir(parents=True, exist_ok=True)
    artifact_root = (tracking_dir / 'artifacts').as_uri()
    mlflow.set_tracking_uri(f'sqlite:///{tracking_dir / "tracking.sqlite3"}')
    name = ('MaintiDoc — Phase 6 — comparaison cloud' if cloud
            else 'MaintiDoc — Phase 6 — référence locale')
    experiment = mlflow.get_experiment_by_name(name)
    experiment_id = (experiment.experiment_id if experiment
                     else mlflow.create_experiment(name, artifact_location=artifact_root))
    with mlflow.start_run(experiment_id=experiment_id, run_name=report['version']) as run:
        if cloud:
            log_cloud(report)
            print(run.info.run_id)
            return
        mlflow.log_params({
            'reranker_enabled': report['reranker_enabled'],
            'cloud_enabled': report['cloud_enabled'],
            'dataset': report['dataset_version'],
            'scenario_set': report['version'],
            'doc_revision': report['index']['revision'],
            'index_build': report['index']['build_id'],
            'seconds_budget': report['workflow_limits']['seconds'],
            'concurrency': report['concurrency'],
            **{f'model.{name}': spec['digest'] for name, spec in report['model_profiles'].items()},
        })
        mlflow.log_dict(report['inputs'], 'input-fingerprints.json')
        mlflow.log_dict(report['workflow'][0]['runtime_versions']['prompts'], 'prompt-fingerprints.json')
        mlflow.log_metrics({
            f'{profile}.{key}': value
            for profile, values in report['retrieval']['summary'].items()
            for key, value in values.items()
        })
        mlflow.log_metrics({
            f'latency.{mode}.{key}': value
            for mode, values in report['workflow_latency'].items()
            for key, value in values.items()
        })
        mlflow.log_metrics({
            'checks_passed': sum(row['score']['pass'] for row in report['workflow']),
            'checks_total': len(report['workflow']),
            'timeouts': report['workflow_timeout_count'],
            'created_tickets': report['mcp_created_tickets'],
        })
        # Register a hash and path to the local result without logging its cases, quotes, or photos.
        mlflow.log_dict({
            'result_file': report_path.name,
            'inputs': report['inputs'],
            'timestamp': report['date'],
        }, 'result-reference.json')
        print(run.info.run_id)


def log_cloud(report):
    mlflow.log_params({
        'scenario_set': report['version'], 'index_build': report['build']['build_id'],
        'reference_sha256': report['reference_sha256'], 'reranker_enabled': report['reranker_enabled'],
        'seconds_budget': report['limits']['seconds'], 'concurrency': report['concurrency'],
    })
    metrics = {}
    metadata = {}
    for row in report['rows']:
        key = f"{row['profile']}.{row['case']['id']}"
        metrics[f'{key}.seconds'] = row['seconds']
        metrics[f'{key}.checks_passed'] = int(row['score']['pass'])
        metrics[f'{key}.model_calls'] = row['model_calls']
        metadata[key] = row['model_attempts']
    mlflow.log_metrics(metrics)
    mlflow.log_dict(report['inputs'], 'input-fingerprints.json')
    mlflow.log_dict(metadata, 'provider-attempts.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result', type=Path)
    parser.add_argument('--cloud', action='store_true', help='Register the cloud comparison.')
    parser.add_argument('--tracking-dir', type=Path, default=ROOT / 'data/phase6-mlflow')
    args = parser.parse_args()
    default_name = 'phase-06-cloud.json' if args.cloud else 'phase-06-baseline.json'
    result = args.result or ROOT / 'docs/reports' / default_name
    track(result.resolve(), args.tracking_dir.resolve(), cloud=args.cloud)
