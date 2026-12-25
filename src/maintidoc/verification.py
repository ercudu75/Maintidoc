"""Check documentary claims against the evidence cited for each claim."""
import hashlib
import json
from typing import Literal

from .config import PROJECT_ROOT
from .contracts import Answer, StrictRecord, SupportReview
from .lexical import exact_codes


class EvidenceIssue(StrictRecord):
    reason: str
    claim_index: int | None = None


class EvidenceReview(StrictRecord):
    verdict: Literal['APPROVED', 'UNCERTAIN', 'REJECTED']
    issues_found: list[EvidenceIssue]


class InvalidSupportReview(ValueError):
    """The verifier did not return usable evidence checks."""


class InvalidDraftEvidence(ValueError):
    """The draft contradicts the request or uses invalid evidence."""


def validate_grounding(answer: Answer,evidence):
    """Reject invented IDs, altered revisions/pages and claims with no supplied source."""
    known={e['id']:e for e in evidence}
    cited={c.id:c for c in answer.citations}
    if len(cited)!=len(answer.citations):
        raise InvalidDraftEvidence('Duplicate citation identifiers.')
    for citation in answer.citations:
        source=known.get(citation.id)
        if not source or any(getattr(citation,k)!=source.get(k) for k in ('document_id','revision','build_id','page')):
            raise InvalidDraftEvidence('Citation identity/page does not match supplied evidence.')
    if answer.status=='answered':
        if not answer.claims or not answer.citations:
            raise InvalidDraftEvidence('An affirmative answer requires claims and citations.')
        for claim in answer.claims:
            if not set(claim.citations)<=cited.keys():
                raise InvalidDraftEvidence('A claim cites absent evidence.')
    elif answer.claims:
        raise InvalidDraftEvidence('A non-answer cannot carry factual answer claims.')


def require_claim_coverage(review, expected_indices):
    if sorted(check.claim_index for check in review.checks) != sorted(expected_indices):
        raise InvalidSupportReview('La vérification doit couvrir chaque affirmation exactement une fois.')


class EvidenceVerificationAgent:
    """Return a verdict without editing the draft or issuing a new answer."""

    @staticmethod
    def audit(answer, evidence, checks, request_id):
        try:
            if answer.status != 'answered' or answer.request_id != request_id:
                raise ValueError('La réponse ne correspond pas à la demande.')
            validate_grounding(answer, evidence)
        except (KeyError, TypeError, ValueError):
            return EvidenceReview(verdict='REJECTED', issues_found=[
                EvidenceIssue(reason='La réponse ou ses citations ne correspondent pas aux sources de la demande.'),
            ])

        try:
            review = SupportReview.model_validate({'checks': checks})
            require_claim_coverage(review, range(len(answer.claims)))
        except ValueError:
            return EvidenceReview(verdict='UNCERTAIN', issues_found=[
                EvidenceIssue(reason='La vérification de toutes les affirmations n’a pas pu être confirmée.'),
            ])
        visual_sources = {item['id'] for item in evidence if item.get('type') == 'image'
                          and item.get('extraction_method') != 'figure-ocr'}
        issues = []
        for check in review.checks:
            claim = answer.claims[check.claim_index]
            if check.verdict == 'contradicted':
                reason = 'Les preuves contredisent l’affirmation.'
            elif check.verdict == 'uncertain':
                reason = 'Les preuves ne suffisent pas à confirmer l’affirmation.'
            elif (not visual_sources.intersection(claim.citations)
                  and exact_codes(claim.text) - exact_codes(' '.join(check.quotes))):
                reason = 'Un code ou identifiant de l’affirmation est absent des extraits retenus.'
            else:
                continue
            issues.append(EvidenceIssue(claim_index=check.claim_index, reason=reason))
        verdict = 'APPROVED'
        if any(check.verdict == 'contradicted' for check in review.checks):
            verdict = 'REJECTED'
        elif issues:
            verdict = 'UNCERTAIN'
        return EvidenceReview(verdict=verdict, issues_found=issues)

    @staticmethod
    def review_support(answer, evidence, *, question, source_images, user_photo, photo_reviewed_separately,
                       client, model_options, check_current, versions):
        prompt = (PROJECT_ROOT/'prompts/evidence_check_v1.txt').read_text()
        if photo_reviewed_separately:
            prompt += (
                '\nMaintiDoc traite le volet visuel séparément. Pour juger la pertinence des '
                'affirmations, considère le volet documentaire de la question. Vérifie toujours '
                'chaque affirmation contre les sources citées.'
            )
        if user_photo:
            prompt += (
                '\nLa première image est la photo de l’utilisateur. Pour toute affirmation concernant '
                'cette photo, signale contradicted si la photo la contredit et uncertain si la photo '
                'ne permet pas de la confirmer. La photo seule ne prouve pas la cause d’une panne.'
            )
        versions['support_prompt_sha256'] = hashlib.sha256(prompt.encode()).hexdigest()
        versions['support_review_scope'] = 'cited_sources_v1'

        sources = {item['id']: item for item in evidence}
        cited_ids = {source_id for claim in answer.claims for source_id in claim.citations}
        review_images = [image for image in source_images if image['id'] in cited_ids]
        image_ids = {image['id'] for image in review_images}
        spans = {
            f'S{i}-L{j}': {'source_id': item['id'], 'quote': line}
            for i, item in enumerate(evidence) if item['id'] in cited_ids and item['id'] not in image_ids
            for j, line in enumerate(item['content'].splitlines()) if line.strip()
        }
        payload = {
            'question': question,
            'claims': [
                {'claim_index': index, 'text': claim.text, 'sources': [sources[key] for key in claim.citations]}
                for index, claim in enumerate(answer.claims)
            ],
            'source_spans': spans,
            'image_order': [image['id'] for image in review_images],
        }
        user = {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}
        images = ([user_photo] if user_photo else []) + [image['bytes'] for image in review_images]
        if images:
            user['images'] = images
        schema = SupportReview.model_json_schema()
        check_fields = schema['$defs']['SupportCheck']['properties']
        check_fields.pop('quotes', None)
        if spans:
            check_fields['source_spans']['items']['enum'] = list(spans)
        check_current()
        output = client.chat(messages=[{'role': 'system', 'content': prompt}, user],
                             **{**model_options, 'format': schema}).message.content
        check_current()

        try:
            review = SupportReview.model_validate_json(output)
        except ValueError as exc:
            raise InvalidSupportReview('Le format du rapport de vérification est invalide.') from exc
        require_claim_coverage(review, range(len(answer.claims)))
        for check in review.checks:
            claim = answer.claims[check.claim_index]
            text_sources = [sources[key]['content'] for key in claim.citations if key not in image_ids]
            if check.source_spans:
                if any(key not in spans or spans[key]['source_id'] not in claim.citations for key in check.source_spans):
                    raise InvalidSupportReview('Support span does not belong to the claim sources.')
                check.quotes = [spans[key]['quote'] for key in check.source_spans]
            elif text_sources and check.verdict == 'supported':
                # Accept an older report only if its quotations match actual source lines.
                lines = {line for text in text_sources for line in text.splitlines() if line.strip()}
                if not check.quotes or any(quote not in lines for quote in check.quotes):
                    check.verdict = 'uncertain'
        return [check.model_dump() for check in review.checks]

