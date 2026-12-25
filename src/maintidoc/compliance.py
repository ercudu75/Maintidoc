"""Validated policy inputs and separate deadlines for Moroccan and EU rights."""
from calendar import monthrange
from datetime import datetime, timezone
import json
from zoneinfo import ZoneInfo

from .config import PROJECT_ROOT

CASABLANCA = ZoneInfo('Africa/Casablanca')


def deployment_policy():
    try:
        value = json.loads((PROJECT_ROOT / 'config/privacy-deployment.json').read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def frameworks_for(policy):
    values = policy.get('frameworks')
    if (not isinstance(values, list) or not all(v in ('ma', 'eu') for v in values)
            or not _populated(policy, ('controller', 'assessment_reference', 'reviewed_by'))):
        return ()
    return tuple(sorted(set(values)))


def _populated(value, fields):
    return all(isinstance(value.get(f), str) and value[f].strip() for f in fields)


def formalities_recorded(item):
    """Check dossier completeness. The referenced evidence is reviewed separately."""
    if not isinstance(item, dict) or not _populated(item, ('reference', 'scope')):
        return False
    expected = {'declaration': 'receipt', 'authorization': 'authorized',
                'exclusion': 'documented', 'dispensation': 'documented'}
    kind = item.get('kind')
    return isinstance(kind, str) and kind in expected and item.get('state') == expected[kind]


def notice_ready(content, *, organizational=False, policy=None):
    if not content.strip():
        return False
    if not organizational:
        return True
    policy = deployment_policy() if policy is None else policy
    if not frameworks_for(policy):
        return False
    if 'ma' in frameworks_for(policy) and not formalities_recorded(policy.get('formalities')):
        return False
    from hashlib import sha256
    from .identity import NOTICE_VERSION
    return (policy.get('notice_sha256') == sha256(content.strip().encode()).hexdigest()
            and policy.get('notice_version') == NOTICE_VERSION
            and _populated(policy, ('notice_review_reference', 'contact')))


def rights_schedule(received, right, frameworks):
    constraints = {}
    if 'ma' in frameworks:
        constraints['ma'] = {
            'access': {'rule': 'without_delay', 'due': None},
            'rectification': {'rule': 'clear_days', 'days': 10, 'due': None},
            'objection': {'rule': 'case_review', 'due': None},
        }.get(right, {'rule': 'qualify_scope', 'due': None})
    if 'eu' in frameworks:
        date = datetime.fromtimestamp(received, CASABLANCA)
        year, month = (date.year + 1, 1) if date.month == 12 else (date.year, date.month + 1)
        due = date.replace(year=year, month=month, day=min(date.day, monthrange(year, month)[1]))
        constraints['eu'] = {'rule': 'calendar_month', 'due': due.astimezone(timezone.utc).isoformat()}
    # Keep the previous internal target while applicability is unresolved.
    target = received if 'ma' in frameworks else received + 21 * 86400
    return constraints, target


def earliest_due(constraints):
    dates = [datetime.fromisoformat(rule['due']) for rule in constraints.values() if rule['due']]
    return min(dates).isoformat() if dates else ''


def recovery_journal(data_root, project_root=PROJECT_ROOT):
    """Resolve the independent operator-managed journal, if configured."""
    import os
    from pathlib import Path
    from dotenv import dotenv_values

    value = os.environ.get('MAINTIDOC_PRIVACY_RECOVERY_JOURNAL') or dotenv_values(
        project_root / '.env', interpolate=False).get('MAINTIDOC_PRIVACY_RECOVERY_JOURNAL')
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        return None
    path = path.resolve()
    return None if path.is_relative_to(data_root.resolve()) else path
