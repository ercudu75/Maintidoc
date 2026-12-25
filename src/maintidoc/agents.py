"""Documentary and maintenance specialists used by the controlled workflow."""
from .contracts import Answer, QuestionRequest
from .maintenance_contracts import RecordReference, TicketDraft
from .workflow_contracts import MaintenanceDraft


class DocumentaryAgent:
    """Search the manual and draft sourced answers."""

    def __init__(self, run_stage):
        self.run_stage = run_stage

    def _document_state(self, state):
        if state['intent'] != 'ticket_draft':
            return state
        # Retrieval and answering must use exactly the same request fingerprint.
        prefix = 'Quels faits le manuel établit-il sur le problème signalé ? Contexte utilisateur : '
        request = QuestionRequest.model_validate({**state['request'],
            'question': prefix + state['request']['question'][:2000 - len(prefix)]})
        return {**state, 'request': request.model_dump()}

    def retrieve(self, state):
        return self.run_stage('retrieve', self._document_state(state))

    def generate(self, state):
        return self.run_stage('answer', self._document_state(state))


class MaintenanceAgent:
    """Assemble a local draft from checked documentary claims."""

    @staticmethod
    def prepare_draft(request: QuestionRequest, answer: Answer) -> MaintenanceDraft:
        if answer.status != 'answered' or answer.request_id != request.request_id:
            raise ValueError('Une réponse documentaire validée pour cette demande est requise.')
        source_ids = {source_id for claim in answer.claims for source_id in claim.citations}
        return MaintenanceDraft(
            request_id=request.request_id,
            equipment=request.equipment or '',
            title=f'Signalement maintenance · {request.equipment}',
            reported_context=request.question,
            findings=answer.claims,
            citations=[citation for citation in answer.citations if citation.id in source_ids],
        )

    def prepare_ticket(self, request, answer, records, *, draft_id, equipment_id, subject,
                       issue=None, related_ticket_id=None, distinct_from_ticket_id=None):
        references = [RecordReference.model_validate({key: row[key] for key in RecordReference.model_fields})
                      for page in records.values() for row in page['records']]
        if issue and issue.kind == 'symptom' and answer.status == 'insufficient_evidence':
            sections = [request.question, 'Symptôme signalé par l’utilisateur, à vérifier.']
            title, citations = f'Signalement maintenance · {equipment_id}', []
        else:
            base = self.prepare_draft(request, answer)
            sections = [base.reported_context, 'Constats documentaires',
                        '\n'.join(claim.text for claim in base.findings)]
            title, citations = base.title, base.citations
        if references:
            sections.extend(['Dossiers de maintenance à examiner',
                             ', '.join(ref.record_id for ref in references)])
        return TicketDraft(draft_id=draft_id, request_id=request.request_id, revision=1,
                           equipment_id=equipment_id, created_by=subject, title=title,
                           description='\n\n'.join(sections), citations=citations, records=references,
                           uncertainties=answer.uncertainties + answer.observations,
                           issue=issue, related_ticket_id=related_ticket_id,
                           distinct_from_ticket_id=distinct_from_ticket_id)
