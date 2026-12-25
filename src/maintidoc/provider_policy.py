"""Fail-closed provider release policy for authenticated users' questions/photos.

The previous synthetic benchmark is a local operator tool. Authenticated
application traffic requires a separate documented provider decision.
"""
import json
import os
import re
from .config import PROJECT_ROOT

PROVIDERS = {'Groq', 'Gemini', 'OCR.space', 'EmailJS', 'Gmail'}
REVIEWED_TECHNICAL_PHOTO = 'reviewed_technical_photo'
# This is a conservative screen for common disclosures, not proof of anonymity.
PRIVATE_MARKERS = re.compile(
    r'[\w.+-]+@[\w.-]+\.[a-z]{2,}|https?://|\buser:[\w-]+|'
    r'\b(?:gsk_|sk-|AIza|bearer\s+)[\w-]{8,}|'
    r'\b(?:password|mot de passe|api[_ -]?key|secret|token)\s*[:=]|'
    r'(?<!\w)\+?\d(?:[ .()-]*\d){8,}(?!\w)',
    re.IGNORECASE,
)


def provider_suspended(provider):
    """Incident blocks also apply to explicitly enabled personal-demo email."""
    if not os.environ.get('MAINTIDOC_IDENTITY_DB'):
        return False
    import sqlite3
    try:
        with sqlite3.connect('file:'+os.environ['MAINTIDOC_IDENTITY_DB']+'?mode=ro',uri=True) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='provider_blocks'").fetchone():
                if db.execute('SELECT 1 FROM provider_blocks WHERE provider=?',(provider,)).fetchone():
                    return True
    except sqlite3.Error:
        return True
    return False


def provider_allowed(provider, *, category=None, text=None, organizational=False):
    if provider not in PROVIDERS or provider_suspended(provider):
        return False
    if not organizational and not os.environ.get('MAINTIDOC_IDENTITY_DB'):
        # Standalone synthetic operator runs have no authenticated identity DB.
        return True
    try:
        decision = json.loads((PROJECT_ROOT / 'config/provider-approvals.json').read_text())[provider]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not isinstance(decision,dict):
        return False
    required = ('controller', 'purpose', 'data_categories', 'processing_location',
                'dpa_evidence', 'transfer_evidence', 'retention', 'approved_by', 'review_until')
    from datetime import date
    try:
        from .compliance import CASABLANCA, deployment_policy, formalities_recorded, frameworks_for
        from datetime import datetime
        categories = decision.get('data_categories')
        if (decision.get('approved') is not True or not all(decision.get(k) for k in required)
                or not isinstance(categories, list) or not all(isinstance(item, str) for item in categories)
                or date.fromisoformat(decision['review_until']) < datetime.now(CASABLANCA).date()
                or (category and category not in categories)):
            return False
        # Unreviewed photos stay local, including the separate OCR.space route.
        if category == 'photo' or (category == REVIEWED_TECHNICAL_PHOTO and provider != 'Gemini'):
            return False
        policy = deployment_policy()
        frameworks = frameworks_for(policy)
        evidence = decision.get('transfer_evidence')
        if (not frameworks or decision['controller'] != policy['controller']
                or not isinstance(decision.get('service_account'), str) or not decision['service_account'].strip()
                or not isinstance(evidence, dict)
                or any(not isinstance(evidence.get(rule), str) or not evidence[rule].strip()
                       for rule in frameworks)
                or ('ma' in frameworks and not formalities_recorded(policy.get('formalities')))):
            return False
        if text is not None and PRIVATE_MARKERS.search(text):
            return False
        return True
    except (TypeError, ValueError):
        return False
