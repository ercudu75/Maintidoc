"""Export a stratified pair sample with model information hidden from reviewers."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

from maintidoc.lexical import tokens
from phase6_data import read_rows, required_text, write_csv, write_json, write_jsonl


FIELDS = ('pair_id', 'question', 'passage', 'label')


def opaque_id(row):
    fields = [row[field] for field in ('case_id', 'passage_id', 'question', 'passage')]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()[:24]


def sample_pairs(pairs, per_stratum, seed):
    rng = random.Random(seed)
    strata = defaultdict(list)
    seen = set()
    ordered = sorted(pairs, key=lambda row: (required_text(row, 'case_id'), required_text(row, 'passage_id')))
    for row in ordered:
        question, passage = (required_text(row, key) for key in ('question', 'passage'))
        equivalent = (tuple(tokens(question)), tuple(tokens(passage)))
        if equivalent in seen:
            continue
        seen.add(equivalent)
        key = (required_text(row, 'equipment_type'), required_text(row, 'category'),
               {True: 'annotated-reference', False: 'other-passage', None: 'not-graded'}[row.get('reference_match')])
        strata[key].append(row)

    selected, distribution = [], []
    for stratum, rows in sorted(strata.items()):
        chosen = rng.sample(rows, min(per_stratum, len(rows)))
        selected.extend(chosen)
        distribution.append({'equipment_type': stratum[0], 'category': stratum[1],
                             'reference_stratum': stratum[2], 'eligible': len(rows), 'sampled': len(chosen)})
    rng.shuffle(selected)
    blind = [{'pair_id': opaque_id(row), 'question': row['question'], 'passage': row['passage'], 'label': ''}
             for row in selected]
    private = [{key: row[key] for key in ('case_id', 'passage_id', 'equipment_type', 'category', 'reference_match')}
               | {'pair_id': opaque_id(row)} for row in selected]
    return blind, private, distribution


def csv_safe(value):
    # Preserve verbatim passages in JSONL. Prevent spreadsheet formula interpretation in CSV.
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n')) else value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pairs', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--per-stratum', type=int, default=4)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.per_stratum < 1:
        parser.error('The sample size per stratum must be positive.')
    blind, private, distribution = sample_pairs(read_rows(args.pairs), args.per_stratum, args.seed)
    if not blind:
        parser.error('There are no eligible pairs to review.')
    if args.output.exists() and any(args.output.iterdir()):
        parser.error('Use a fresh output directory for a new sample.')
    blind_dir = args.output / 'reviewers'
    private_dir = args.output / 'coordinator'
    blind_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(mode=0o700)
    write_jsonl(blind_dir / 'pairs.jsonl', blind)
    write_csv(blind_dir / 'pairs.csv', [{key: csv_safe(value) for key, value in row.items()} for row in blind], FIELDS)
    write_jsonl(private_dir / 'pair-map.jsonl', private)
    write_json(private_dir / 'sampling-report.json',
               {'seed': args.seed, 'per_stratum': args.per_stratum, 'count': len(blind), 'distribution': distribution})
    print(f'{len(blind)} pairs. Share only the files under reviewers/.')


if __name__ == '__main__':
    main()
