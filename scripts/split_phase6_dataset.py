"""Build reproducible, group-isolated train/eval data and reject leakage."""
import argparse
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from sklearn.model_selection import GroupShuffleSplit

from maintidoc.lexical import tokens
from phase6_data import dataset, equipment_identity, write_json, write_jsonl


def group(row):
    return equipment_identity(row['equipment_id'])


def distribution(rows):
    by_type = Counter(row['equipment_type'] for row in rows)
    groups_by_type = defaultdict(set)
    for row in rows:
        groups_by_type[row['equipment_type']].add(group(row))
    return {kind: {'rows': count, 'equipment_ids': len(groups_by_type[kind])}
            for kind, count in sorted(by_type.items())}


def normalized(value):
    if not isinstance(value, str):
        raise ValueError('Question and optional passage fields must contain text.')
    return ' '.join(tokens(value))


def similarity(a, b, threshold):
    if a == b:
        return 1.0
    scores = []
    for left, right in ((a, b), (' '.join(sorted(a.split())), ' '.join(sorted(b.split())))):
        matcher = SequenceMatcher(None, left, right, autojunk=False)
        if matcher.quick_ratio() >= threshold:
            scores.append(matcher.ratio())
    return max(scores, default=0.0)


def source_documents(row):
    references = (ref.partition(':')[0] for ref in row['reference_element_ids'] if ':' in ref)
    return {item.casefold() for item in (*row['document_ids'], *references)}


def cross_checks(train, evaluation, threshold):
    shared_equipment = {group(row) for row in train} & {group(row) for row in evaluation}
    shared_documents = set().union(*(source_documents(row) for row in train)) & set().union(
        *(source_documents(row) for row in evaluation)
    )
    duplicate_examples, duplicate_count = [], 0
    for field in ('question', 'passage'):
        left = [(row['case_id'], normalized(row[field])) for row in train if row.get(field)]
        right = [(row['case_id'], normalized(row[field])) for row in evaluation if row.get(field)]
        for left_id, left_text in left:
            for right_id, right_text in right:
                score = similarity(left_text, right_text, threshold)
                if score >= threshold:
                    duplicate_count += 1
                    if len(duplicate_examples) < 20:
                        duplicate_examples.append({
                            'train': left_id, 'eval': right_id, 'field': field,
                            'kind': 'exact' if left_text == right_text else 'near_duplicate', 'similarity': round(score, 5),
                        })
    return {'equipment_overlap': sorted(shared_equipment), 'document_overlap': sorted(shared_documents),
            'duplicate_count': duplicate_count, 'duplicate_examples': duplicate_examples}


def split(rows, eval_fraction, seed, threshold, attempts):
    eligible = [row for row in rows if row['training_eligible']]
    separate = [row for row in rows if not row['training_eligible']]
    report = {
        'status': 'blocked', 'seed': seed, 'requested_eval_group_fraction': eval_fraction,
        'similarity_threshold': threshold, 'input': distribution(rows), 'eligible': distribution(eligible),
        'excluded_case_ids': [row['case_id'] for row in separate], 'attempts_checked': 0,
    }
    groups = [group(row) for row in eligible]
    if len(set(groups)) < 2:
        report['reason'] = 'requires_at_least_two_eligible_equipment_ids'
        return None, None, report
    splitter = GroupShuffleSplit(n_splits=attempts, test_size=eval_fraction, random_state=seed)
    try:
        partitions = list(splitter.split(eligible, groups=groups))
    except ValueError as exc:
        report['reason'] = str(exc)
        return None, None, report
    for train_idx, eval_idx in partitions:
        train = [eligible[idx] for idx in train_idx]
        evaluation = [eligible[idx] for idx in eval_idx]
        checks = cross_checks(train, evaluation, threshold)
        report['attempts_checked'] += 1
        report['checks'] = checks
        if not (checks['equipment_overlap'] or checks['document_overlap'] or checks['duplicate_count']):
            report.update(status='complete', train=distribution(train), eval=distribution(evaluation),
                          train_rows=len(train), eval_rows=len(evaluation))
            return train, evaluation, report
    report['reason'] = 'no_leak_free_partition_found_in_sampled_group_splits'
    return None, None, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('output', type=Path, help='A fresh directory or one containing only a prior split report.')
    parser.add_argument('--eval-fraction', type=float, default=.2)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--near-threshold', type=float, default=.88)
    parser.add_argument('--attempts', type=int, default=32)
    args = parser.parse_args()
    if not 0 < args.eval_fraction < 1 or not .5 <= args.near_threshold <= 1 or args.attempts < 1:
        parser.error('Invalid eval fraction, near-duplicate threshold or attempt count.')
    if any((args.output / name).exists() for name in ('train.jsonl', 'eval.jsonl')):
        parser.error('Use a fresh output directory to avoid reusing a previous split.')
    args.output.mkdir(parents=True, exist_ok=True)
    train, evaluation, report = split(dataset(args.dataset), args.eval_fraction, args.seed,
                                      args.near_threshold, args.attempts)
    write_json(args.output / 'split-report.json', report)
    if evaluation is None:
        raise SystemExit(f"The split is blocked: {report['reason']}. See split-report.json.")
    write_jsonl(args.output / 'train.jsonl', train)
    write_jsonl(args.output / 'eval.jsonl', evaluation)
    print(f"Train: {len(train)}, eval: {len(evaluation)}. No overlap under the documented checks.")


if __name__ == '__main__':
    main()
