"""Extraction checks use native PDF fixtures and the supplied fictional manual."""
from pathlib import Path

import pymupdf
import pytest

from maintidoc.extraction import EXTRACTION_CONFIG, extract_pdf

MANUAL = Path(__file__).resolve().parents[1] / 'docs' / 'Manuel_Maintenance_SAN_Projet_Integrateur.pdf'


@pytest.fixture(scope='module')
def manual_result(tmp_path_factory):
    return extract_pdf(MANUAL, 'SAN-MAN-001', '1.1', tmp_path_factory.mktemp('manual-assets'))


def test_manual_inventory_and_figures(manual_result):
    assert manual_result['pages'] == 9
    assert manual_result['counts']['table'] == 9
    images = [e for e in manual_result['elements'] if e['type'] == 'image']
    assert len(images) == 6
    assert images[0]['figure_id'] is None  # Cover art is not a maintenance figure.
    assert [(e['page'], e['figure_id']) for e in images[1:]] == [
        (page, f'FIG-{page-1:02d}') for page in range(2, 7)
    ]
    with pymupdf.open(MANUAL) as doc:
        for image in images:
            assert Path(image['asset']).read_bytes() == doc.extract_image(image['xref'])['image']
            assert image['bbox']


def test_two_manual_tables_preserve_expected_cell_values(manual_result):
    tables = {e['page']: e for e in manual_result['elements'] if e['type'] == 'table'}
    assert tables[3]['header'] == ['Terme', 'Definition / verification']
    assert tables[3]['rows'][1] == ['HBA', 'Carte de connexion FC cote hote ; etat du port et WWPN']
    assert tables[3]['rows'][-1] == ['MPIO', 'Gestion des chemins multiples et basculement selon configuration']
    assert tables[5]['rows'][1] == ['AL-01', 'Orange', 'Chemin FC degrade', 'Verifier DIAG-FC-01 et FIG-02']
    assert [row[0] for row in tables[5]['rows'][1:]] == ['AL-01', 'AL-02', 'AL-03', 'AL-04', 'AL-00']
    assert tables[5]['raw_rows'] != tables[5]['rows']
    assert any('native cell text' in warning for warning in manual_result['warnings'])


def test_document_and_revision_identity_and_chunk_bounds(tmp_path):
    source = tmp_path / 'sample.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), 'Identical text on page one')
        doc.save(source)
    a = extract_pdf(source, 'a:b', 'v1', tmp_path / 'a')
    b = extract_pdf(source, 'a', 'b:v1', tmp_path / 'b')
    c = extract_pdf(source, 'a:b', 'v2', tmp_path / 'c')
    assert len({r['elements'][0]['id'] for r in (a, b, c)}) == 3
    assert a['elements'][0]['page'] == 1
    assert len(a['elements'][0]['text']) <= EXTRACTION_CONFIG['text_chunk_chars']


def test_empty_or_vector_pages_are_flagged(tmp_path):
    source = tmp_path / 'vector.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.draw_rect(pymupdf.Rect(20, 20, 100, 100))
        doc.save(source)
    result = extract_pdf(source, 'fixture', '1', tmp_path / 'assets')
    assert len(result['elements']) == 1
    assert result['elements'][0]['extraction_method'] == 'rendered-page'
    assert any('little native text' in w for w in result['warnings'])
    assert any('vector content' in w for w in result['warnings'])


def test_corrupt_pdf_reports_actionable_error(tmp_path):
    path = tmp_path / 'bad.pdf'
    path.write_bytes(b'not a PDF')
    with pytest.raises(ValueError, match='Cannot open PDF'):
        extract_pdf(path, 'broken', '1', tmp_path / 'assets')
