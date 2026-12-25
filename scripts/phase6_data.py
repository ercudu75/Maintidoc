"""Shared schema for Phase 6 dataset, retrieval and annotation utilities."""
import csv
import json
from pathlib import Path

from maintidoc.lexical import tokens


def read_rows(path):
    path = Path(path)
    with path.open(encoding='utf-8-sig', newline='') as stream:
        if path.suffix.lower() == '.csv':
            return list(csv.DictReader(stream))
        if path.suffix.lower() == '.jsonl':
            return [json.loads(line) for line in stream if line.strip()]
        payload = json.load(stream)
    rows = payload.get('cases') if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError('Expected an array of rows or a JSON object with a cases array.')
    return rows


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def write_jsonl(path, rows):
    with path.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def write_csv(path, rows, fields):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


def required_text(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Required nonempty field: {key}.')
    return value.strip()


def string_list(row, key):
    value = row.get(key, [])
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else []
        except json.JSONDecodeError as exc:
            raise ValueError(f'{key} must be encoded as a JSON list.') from exc
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f'{key} must be a list of nonempty strings.')
    return list(dict.fromkeys(item.strip() for item in value))


def equipment_identity(value):
    """Canonicalize identifier case and separators when checking group isolation."""
    key = ''.join(tokens(value)).replace('-', '').replace('_', '')
    if not key:
        raise ValueError('Equipment identifier must contain a letter or digit.')
    return key


def dataset(path):
    payload = read_rows(path)
    path = Path(path)
    # The existing dataset predates the group-aware schema. POMPE-X is a negative
    # access/context fixture and cannot stand in for a second annotated machine.
    legacy = path.name == 'phase2-cases.json'
    rows = []
    identifiers = set()
    types_by_equipment = {}
    for original in payload:
        if not isinstance(original, dict):
            raise ValueError('Dataset rows must be objects.')
        row = dict(original)
        if legacy:
            row.setdefault('case_id', row.get('id'))
            row.setdefault('equipment_id', row.get('equipment'))
            kind = {'SAN-LAB-2000': 'baie SAN', 'POMPE-X': 'équipement absent'}
            row.setdefault('equipment_type', kind.get(row['equipment_id']))
            row.setdefault('category', 'visual' if row.get('expected_type') == 'image'
                           else 'text' if row.get('expected_status') == 'answered' else 'clarification')
            row.setdefault('training_eligible', bool(row.get('reference_element_ids')))
            row.setdefault('document_ids', ['SAN-MAN-001'])
        for key in ('case_id', 'question', 'equipment_id', 'equipment_type'):
            row[key] = required_text(row, key)
        if row['case_id'] in identifiers:
            raise ValueError(f"Duplicate case_id: {row['case_id']}.")
        identifiers.add(row['case_id'])
        group = equipment_identity(row['equipment_id'])
        previous_type = types_by_equipment.setdefault(group, row['equipment_type'])
        if previous_type != row['equipment_type']:
            raise ValueError(f"Inconsistent equipment_type for {row['equipment_id']}.")
        row['reference_element_ids'] = string_list(row, 'reference_element_ids')
        row['document_ids'] = string_list(row, 'document_ids')
        eligible = row.get('training_eligible', True)
        if isinstance(eligible, str) and eligible.casefold() in {'true', 'false'}:
            eligible = eligible.casefold() == 'true'
        if not isinstance(eligible, bool):
            raise ValueError('training_eligible must be a boolean.')
        row['training_eligible'] = eligible
        rows.append(row)
    if not rows:
        raise ValueError('The dataset is empty.')
    return rows
