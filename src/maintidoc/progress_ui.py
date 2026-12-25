"""French labels and timings for the steps visible in Streamlit."""
import streamlit as st

STAGE_LABELS = {
    'context': 'Contrôle du contexte',
    'retrieval': 'Recherche des sources',
    'answer_setup': 'Préparation de la réponse',
    'alarm_lookup': 'Lecture du tableau des alarmes',
    'procedure_lookup': 'Lecture de la procédure',
    'glossary_lookup': 'Lecture du glossaire',
    'vision': 'Analyse de l’image',
    'generation': 'Rédaction de la réponse',
    'review': 'Vérification des sources',
    'mcp_read': 'Consultation de la maintenance',
    'mcp_write': 'Création du ticket approuvé',
}


def show_stage_progress(progress):
    active = progress.get('active')
    if active:
        st.info(f"En cours · {STAGE_LABELS[active['stage']]} · {active['seconds']:.1f} s")
    steps = progress.get('steps', [])
    if not steps:
        return
    st.markdown('**Temps par étape**')
    st.dataframe([{'Étape': STAGE_LABELS[step['stage']], 'Durée (s)': round(step['seconds'], 1),
                   'État': 'Terminée' if step['status'] == 'completed' else 'Interrompue'}
                  for step in steps], hide_index=True)
    if not active:
        slowest = max(steps, key=lambda step: step['seconds'])
        st.caption(f"Étape la plus longue · {STAGE_LABELS[slowest['stage']]} · {slowest['seconds']:.1f} s")
