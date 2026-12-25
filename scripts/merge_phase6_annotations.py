"""Merge two independent rating files and report nominal Cohen's kappa."""
import argparse
from collections import Counter
from pathlib import Path

from sklearn.metrics import cohen_kappa_score

from phase6_data import read_rows, required_text, write_csv, write_json, write_jsonl


LABELS = ('irrelevant', 'relevant', 'uncertain')
FIELDS = ('pair_id', 'reviewer_a', 'reviewer_b', 'consensus', 'needs_adjudication')


def indexed(rows, allowed=None):
    values = {}
    for row in rows:
        pair = required_text(row, 'pair_id')
        if pair in values:
            raise ValueError(f'Repeated pair ID: {pair}.')
        if allowed is not None and pair not in allowed:
            raise ValueError(f'Unknown pair ID: {pair}.')
        label = str(row.get('label', '')).strip().casefold()
        if label and label not in LABELS:
            raise ValueError(f'Unknown label for {pair}. Expected one of {LABELS}.')
        values[pair] = label
    return values


def merge(sample, ratings_a, ratings_b):
    sample_ids = list(indexed(sample))
    if not sample_ids:
        raise ValueError('The review sample is empty.')
    allowed = set(sample_ids)
    a, b = indexed(ratings_a, allowed), indexed(ratings_b, allowed)
    rows, a_paired, b_paired = [], [], []
    for pair in sample_ids:
        left, right = a.get(pair, ''), b.get(pair, '')
        consensus = left if left == right and left in {'relevant', 'irrelevant'} else ''
        adjudicate = bool(left and right and (left != right or 'uncertain' in (left, right)))
        rows.append({'pair_id': pair, 'reviewer_a': left, 'reviewer_b': right,
                     'consensus': consensus, 'needs_adjudication': adjudicate})
        if left and right:
            a_paired.append(left)
            b_paired.append(right)

    paired = len(a_paired)
    agreement = sum(left == right for left, right in zip(a_paired, b_paired, strict=True))
    degenerate = not paired or len(set(a_paired + b_paired)) < 2
    kappa = None if degenerate else float(cohen_kappa_score(a_paired, b_paired, labels=LABELS))
    table = Counter(zip(a_paired, b_paired, strict=True))
    return rows, {
        'sample_size': len(sample_ids), 'paired_labels': paired, 'unpaired_or_blank': len(sample_ids) - paired,
        'cohen_kappa': kappa, 'kappa_status': 'no_paired_labels' if not paired else 'single_observed_label' if degenerate else 'computed',
        'observed_agreement': agreement / paired if paired else None,
        'needs_adjudication': sum(row['needs_adjudication'] for row in rows),
        'confusion': {left: {right: table[left, right] for right in LABELS} for left in LABELS},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sample', type=Path)
    parser.add_argument('reviewer_a', type=Path)
    parser.add_argument('reviewer_b', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.reviewer_a.resolve() == args.reviewer_b.resolve():
        parser.error('Provide two independently completed files.')
    rows, report = merge(read_rows(args.sample), read_rows(args.reviewer_a), read_rows(args.reviewer_b))
    if args.output.exists() and any(args.output.iterdir()):
        parser.error('Use a fresh output directory for a new merge.')
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / 'merged.csv', rows, FIELDS)
    write_jsonl(args.output / 'merged.jsonl', rows)
    write_json(args.output / 'agreement.json', report)
    print(f"{report['paired_labels']} paired labels. Cohen's kappa: {report['cohen_kappa']}.")


if __name__ == '__main__':
    main()
