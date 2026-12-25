"""Compare the existing hybrid pipeline with its optional frozen CrossEncoder stage."""
import argparse
from collections import defaultdict
from hashlib import sha256
import os
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from benchmark_phase6 import latency, ranking_metrics, snapshot_catalog
from maintidoc.config import DATA_ROOT, MODEL_LOCK, PROJECT_ROOT, qdrant_url
from maintidoc.contracts import QuestionRequest
from maintidoc.embeddings import LocalEncoders
from maintidoc.lexical import table_context
from maintidoc.ranking import RankingModels
from maintidoc.retrieval import RetrievalEngine
from maintidoc.storage import Store
from phase6_data import dataset, equipment_identity, write_json, write_jsonl
from split_phase6_dataset import cross_checks


class WarmTextQueries:
    """Keep the production text encoder loaded during a single offline run."""
    def __init__(self, encoders):
        self.encoders = encoders

    def query(self, *args):
        return self.encoders.query(*args)

    def descriptors(self):
        return self.encoders.descriptors()


class WarmRanking:
    """Hold visual and CrossEncoder weights separately to time warm requests."""
    def __init__(self):
        self.visual = RankingModels()
        self.cross_encoder = RankingModels()
        self.seconds = 0.0

    def descriptors(self):
        return self.cross_encoder.descriptors()

    def visual_query(self, question):
        return self.visual.visual_query(question)

    def scores(self, question, passages):
        start = monotonic()
        values = self.cross_encoder.scores(question, passages)
        self.seconds = monotonic() - start
        return values


def prepare(engine, ranking, case, use_reranker):
    request = QuestionRequest(
        question=case['question'], equipment=case.get('retrieval_equipment') or case['equipment_id'],
        document_ids=case['document_ids'] or None, groups=['san-demo'], rerank=use_reranker,
    )
    ranking.seconds = 0.0
    start = monotonic()
    bundle = engine.prepare(request, mode='hybrid')
    seconds = round(monotonic() - start, 4)
    return bundle, seconds, round(ranking.seconds, 4)


def case_metrics(ids, relevant, ks):
    metrics = ranking_metrics(ids, relevant)
    if metrics is None:
        return None
    ids = list(dict.fromkeys(ids))
    expected = set(relevant)
    return {**metrics, **{f'recall_at_{k}': len(expected.intersection(ids[:k])) / len(expected) for k in ks}}


def evaluate(bundle, case, ks, failure_k):
    is_visual = case.get('category') == 'visual'
    hits = ([hit for hit in bundle.branches.get('visual_text', []) if hit.get('figure_id')]
            if is_visual else bundle.ranked)
    ids = [hit['id'] for hit in hits]
    relevant = case['reference_element_ids']
    metrics = case_metrics(ids, relevant, ks)
    expected_reason = case.get('expected_reason') or {'ABSENT': 'unknown_code', 'UNKNOWN': 'unknown_equipment'}.get(case['case_id'])
    passes = bool(set(relevant).intersection(ids[:failure_k])) if relevant else None
    if expected_reason:
        passes = bundle.reason == expected_reason
    return {'top_ids': ids, 'metrics': metrics, 'reason': bundle.reason, 'pass': passes}


def overview(rows):
    result = {}
    for profile in ('baseline', 'reranked'):
        scores = [row['profiles'][profile] for row in rows]
        annotated = [score['metrics'] for score in scores if score['metrics'] is not None]
        result[profile] = {
            'n': len(scores), 'ranked_cases_with_judgments': len(annotated),
            'rates': {key: mean(metrics[key] for metrics in annotated) for key in annotated[0]} if annotated else {},
            'latency': latency([score['seconds'] for score in scores]),
            'reranking_latency': latency([score['reranker_seconds'] for score in scores
                                          if score['reranker_seconds'] > 0]),
            'failures': sum(score['pass'] is False for score in scores),
        }
    return result


def by_type(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row['equipment_type']].append(row)
    return {kind: {category: overview([row for row in group if row['category'] == category])
                   for category in sorted({row['category'] for row in group})}
            for kind, group in sorted(groups.items())}


def unseen_failures(rows, training_ids):
    if training_ids is None:
        return []
    return [row for row in rows if row['unseen_in_train']
            and any(profile['pass'] is False for profile in row['profiles'].values())]


def collect_pairs(pool, case, bundle, profile, limit):
    if case.get('category') == 'visual':
        return
    for rank, hit in enumerate(bundle.ranked[:limit], 1):
        key = (case['case_id'], hit['id'])
        if key not in pool:
            pool[key] = {
                'case_id': case['case_id'], 'question': case['question'], 'passage': table_context(hit, case['question']),
                'passage_id': hit['id'], 'equipment_type': case['equipment_type'], 'category': case.get('category', 'text'),
                'reference_match': (hit['id'] in case['reference_element_ids']) if case['reference_element_ids'] else None,
                'ranks': {},
            }
        pool[key]['ranks'][profile] = rank


def benchmark(cases, library, output, ks, failure_k, pool_limit, training_ids, dataset_hash):
    if training_ids is not None:
        evaluated_ids = {equipment_identity(case['equipment_id']) for case in cases}
        if overlap := training_ids & evaluated_ids:
            raise ValueError(f'Evaluation and training share equipment IDs: {sorted(overlap)}.')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
    rows, pool = [], {}
    encoder, ranking = LocalEncoders(MODEL_LOCK), WarmRanking()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='maintidoc-reranking-') as tmp:
        snapshot = Path(tmp) / 'library'
        snapshot_catalog(library, snapshot)
        with Store(snapshot) as store:
            engine = RetrievalEngine(store, WarmTextQueries(encoder), ranking)
            warmup = next((case for case in cases if case['reference_element_ids'] and case.get('category') != 'visual'),
                          cases[0])
            load_started = monotonic()
            prepare(engine, ranking, warmup, False)
            prepare(engine, ranking, warmup, True)
            warmup_seconds = round(monotonic() - load_started, 4)
            for index, case in enumerate(cases):
                row = {key: case[key] for key in ('case_id', 'question', 'equipment_id', 'equipment_type', 'reference_element_ids')}
                row.update(category=case.get('category', 'text'),
                           unseen_in_train=(equipment_identity(case['equipment_id']) not in training_ids
                                            if training_ids is not None else None), profiles={})
                # Alternate execution order so one profile does not always benefit from shared caches.
                for use_reranker in ((False, True) if index % 2 == 0 else (True, False)):
                    profile = 'reranked' if use_reranker else 'baseline'
                    bundle, seconds, reranker_seconds = prepare(engine, ranking, case, use_reranker)
                    result = evaluate(bundle, case, ks, failure_k)
                    row['profiles'][profile] = {**result, 'seconds': seconds, 'reranker_seconds': reranker_seconds,
                                                'indexes': bundle.versions.get('indexes', {})}
                    collect_pairs(pool, case, bundle, profile, pool_limit)
                baseline, reranked = (row['profiles'][profile] for profile in ('baseline', 'reranked'))
                if set(baseline['top_ids']) != set(reranked['top_ids']):
                    raise RuntimeError(f"Candidate sets differ for {case['case_id']}.")
                rows.append(row)
                print(case['case_id'], baseline['seconds'], reranked['seconds'], flush=True)
        encoder.release()
        ranking.visual.release()
        ranking.cross_encoder.release()

    report = {
        'dataset_sha256': dataset_hash, 'reranker': ranking.descriptors()['reranker'],
        'concurrency': 1, 'hardware_threads': os.cpu_count(), 'warmup_seconds': warmup_seconds,
        'ranking_at': ks, 'failure_at': failure_k, 'candidate_limit': 40,
        'cases': rows, 'overall_by_category': {
            kind: overview([row for row in rows if row['category'] == kind]) for kind in sorted({r['category'] for r in rows})
        },
        'by_equipment_type': by_type(rows), 'training_scope_available': training_ids is not None,
        'summary_unseen_failures': {'count': len(unseen_failures(rows, training_ids)) if training_ids is not None else None,
                                    'file': 'unseen-failures.jsonl' if training_ids is not None else None},
    }
    write_json(output / 'reranking-report.json', report)
    write_jsonl(output / 'pairs-pool.jsonl', list(pool.values()))
    if training_ids is not None:
        write_jsonl(output / 'unseen-failures.jsonl', unseen_failures(rows, training_ids))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path, nargs='?', default=PROJECT_ROOT / 'benchmarks/phase2-cases.json')
    parser.add_argument('--train', type=Path, help='Validated train split. Required to identify unseen equipment.')
    parser.add_argument('--library', type=Path, default=DATA_ROOT)
    parser.add_argument('--near-threshold', type=float, default=.88)
    parser.add_argument('--output', type=Path, default=PROJECT_ROOT / 'docs/reports/phase-06-reranking')
    parser.add_argument('--recall-k', type=int, nargs='+', default=[1, 3, 5, 10])
    parser.add_argument('--failure-k', type=int, default=5)
    parser.add_argument('--pool-limit', type=int, default=10)
    args = parser.parse_args()
    if not all(1 <= k <= 40 for k in [*args.recall_k, args.failure_k, args.pool_limit]):
        parser.error('Each cutoff must be between 1 and 40.')
    cases = dataset(args.dataset)
    if urlsplit(qdrant_url()).hostname not in {'127.0.0.1', 'localhost', '::1'}:
        parser.error('The offline benchmark requires local Docker Qdrant.')
    if not .5 <= args.near_threshold <= 1:
        parser.error('The near-duplicate threshold must be between 0.5 and 1.')
    training_ids = None
    if args.train:
        training = dataset(args.train)
        checks = cross_checks(training, cases, args.near_threshold)
        if checks['equipment_overlap'] or checks['document_overlap'] or checks['duplicate_count']:
            parser.error(f'Train/eval leakage: {checks}')
        training_ids = {equipment_identity(row['equipment_id']) for row in training}
    if args.output.exists() and any(args.output.iterdir()):
        parser.error('Use a fresh output directory for a new evaluation run.')
    benchmark(cases, args.library, args.output, sorted(set(args.recall_k)), args.failure_k,
              args.pool_limit, training_ids, sha256(args.dataset.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
