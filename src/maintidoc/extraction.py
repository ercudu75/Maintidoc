"""Extract native/OCR text, structured tables and original or rendered evidence."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

import pymupdf
from .ocr import ocr_figure

EXTRACTION_CONFIG = {
    "version": "native-ocr-pdf-v3",
    "text_chunk_chars": 1800,
    "table_cells": "native-bounding-box-text",
    "ocr": True,
    "ocr_dpi": 180,
    "table_chunk_chars": 1800,
    "figure_ocr": "tesseract-psm6-v1",
}


def _identity(document_id: str, revision: str, page: int, local_id: str) -> str:
    return f"{quote(document_id, safe='')}:{quote(revision, safe='')}:p{page}:{local_id}"


def _text_chunks(page) -> list[tuple[str, list[float]]]:
    """Bound native text by characters, preserving its page and block location."""
    limit = EXTRACTION_CONFIG["text_chunk_chars"]
    result = []
    for block in page.get_text("blocks", sort=True):
        if len(block) > 6 and block[6] != 0:
            continue
        remaining = block[4].strip()
        while remaining:
            stop = min(limit, len(remaining))
            if stop < len(remaining):
                boundary = remaining.rfind(" ", 0, stop)
                if boundary > limit // 2:
                    stop = boundary
            result.append((remaining[:stop], list(block[:4])))
            remaining = remaining[stop:].strip()
    return result


def extract_pdf(path: Path, document_id: str, revision: str, output_dir: Path) -> dict:
    """Return JSON-ready text/table/image records and explicit extraction warnings.

    Images retain their original bytes. The caller owns the temporary output
    directory and later publishes these assets into durable storage.
    """
    path, output_dir = Path(path), Path(output_dir)
    if not path.is_file():
        raise FileNotFoundError(f"PDF does not exist: {path}")
    if path.stat().st_size > 40 * 1024 * 1024:
        raise ValueError('PDF limit is 40 MB.')
    output_dir.mkdir(parents=True, exist_ok=True)
    elements, warnings = [], []
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise ValueError(f"Cannot open PDF {path.name}: {exc}") from exc
    with doc:
        if doc.needs_pass:
            raise ValueError("Encrypted PDF requires an unlocked authorized source file.")
        if len(doc) > 100:
            raise ValueError('PDF limit is 100 pages per ingestion.')
        for page_index, page in enumerate(doc):
            number = page_index + 1
            base = {"document_id": document_id, "revision": revision, "page": number}
            text = page.get_text("text", sort=True).strip()
            if len(text) < 30:
                warnings.append(f"Page {number}: little native text; scan/blank-page inspection and possible OCR needed.")
            for index, (chunk, bbox) in enumerate(_text_chunks(page), 1):
                elements.append({**base, "id": _identity(document_id, revision, number, f"text-{index}"),
                                 "type": "text", "text": chunk, "bbox": bbox,
                                 "extraction_method": "native", "figure_id": None})
            raster_area = sum(rect.get_area() for info in page.get_images(full=True)
                              for rect in page.get_image_rects(info[0]))
            if len(text) < 250 and raster_area > page.rect.get_area() * .45:
                from .ocr import ocr_page
                for index, record in enumerate(ocr_page(page), 1):
                    elements.append({**base, **record, 'id': _identity(document_id, revision, number, f'ocr-{index}'),
                                     'type': 'text', 'extraction_method': 'tesseract-ocr', 'figure_id': None})
                warnings.append(f'Page {number}: OCR text is machine-transcribed; inspect it against the original page.')
            tables = []
            try:
                tables = page.find_tables().tables
                for index, table in enumerate(tables, 1):
                    raw_rows = table.extract()
                    rows = []
                    for row_index, row in enumerate(table.rows):
                        cells = []
                        for column, bbox in enumerate(row.cells):
                            raw = raw_rows[row_index][column] if raw_rows[row_index] else ""
                            value = page.get_textbox(bbox) if bbox else raw
                            cells.append(" ".join((value or "").split()))
                        rows.append(cells)
                    if not rows:
                        continue
                    external = bool(table.header.external)
                    header = list(table.header.names) if external else rows[0]
                    if rows != raw_rows:
                        warnings.append(f"Page {number} table {index}: detector text differs from native cell text; both retained for inspection.")
                    elements.append({**base, "id": _identity(document_id, revision, number, f"table-{index}"),
                                     "type": "table", "text": "\n".join(" | ".join(row) for row in rows),
                                     "rows": rows, "raw_rows": raw_rows, "header": header,
                                     "header_external": external, "bbox": list(table.bbox),
                                     "cell_bboxes": [[list(b) if b else None for b in r.cells] for r in table.rows],
                                     "extraction_method": "native-cell-text", "figure_id": None})
            except Exception as exc:
                warnings.append(f"Page {number}: table extraction failed ({type(exc).__name__}: {exc}).")
            image_refs = list(dict.fromkeys(info[0] for info in page.get_images(full=True)))
            captions = re.findall(r"^\s*(FIG-\d+)\s*:\s*(.*)$", text, re.MULTILINE)
            for index, xref in enumerate(image_refs, 1):
                try:
                    payload = doc.extract_image(xref)
                    if not payload:
                        raise ValueError("PDF image has no extractable payload")
                    asset = output_dir / f"p{number:03d}-image-{index}.{payload['ext']}"
                    asset.write_bytes(payload["image"])
                    rects = [list(rect) for rect in page.get_image_rects(xref)]
                    caption = captions[0] if len(image_refs) == len(captions) == 1 else None
                    elements.append({**base, "id": _identity(document_id, revision, number, f"image-{index}"),
                                     "type": "image", "text": caption[1] if caption else "",
                                     "asset": str(asset.resolve()), "bbox": rects[0] if rects else None,
                                     "occurrence_bboxes": rects, "xref": xref,
                                     "width": payload["width"], "height": payload["height"],
                                     "figure_id": caption[0] if caption else None,
                                     "figure_association": "single-image-and-caption" if caption else None,
                                     "extraction_method": "embedded-original"})
                except Exception as exc:
                    warnings.append(f"Page {number} image xref {xref}: extraction failed ({type(exc).__name__}: {exc}).")
            if not image_refs and page.get_drawings():
                if captions or not tables:
                    asset = output_dir / f'p{number:03d}-rendered.png'
                    page.get_pixmap(dpi=144, alpha=False).save(asset)
                    elements.append({**base, 'id': _identity(document_id, revision, number, 'page-render'),
                                     'type': 'image', 'text': text[:1800], 'asset': str(asset.resolve()),
                                     'bbox': list(page.rect), 'figure_id': None, 'extraction_method': 'rendered-page',
                                     'width': round(page.rect.width*2), 'height': round(page.rect.height*2)})
                    warnings.append(f'Page {number}: full-page rendering preserves vector content; this is not an isolated original figure.')
                else:
                    warnings.append(f'Page {number}: vector table lines present; native table cells retained.')
        chunked = []
        for element in elements:
            if element['type'] != 'table' or len(element['text']) <= EXTRACTION_CONFIG['table_chunk_chars']:
                chunked.append(element)
                continue
            header = element['header']
            data_rows = element['rows'] if element.get('header_external') else element['rows'][1:]
            for row_index, row in enumerate(data_rows, 1):
                content = ' | '.join(header) + '\n' + ' | '.join(row)
                if len(content) > EXTRACTION_CONFIG['table_chunk_chars']:
                    raise ValueError(f'Table row exceeds supported context at page {element["page"]}; split the source table before indexing.')
                chunked.append({**element, 'id': element['id']+f'-row-{row_index}', 'parent_id': element['id'],
                                'text': content, 'rows': [header, row], 'original_rows': element['rows'], 'row_index': row_index})
        elements = chunked
        figures = [e for e in elements if e['type'] == 'image'
                   and (e.get('figure_id') or e['extraction_method'] == 'rendered-page')]
        for figure in figures:
            figure['figure_ocr'] = ocr_figure(Path(figure['asset']).read_bytes())
            if not figure['figure_ocr']:
                warnings.append(f"Page {figure['page']}: no usable OCR transcription for {figure['id']}.")
        counts = {kind: sum(e["type"] == kind for e in elements) for kind in ("text", "table", "image")}
        return {"elements": elements, "pages": len(doc), "warnings": warnings, "counts": counts,
                "figure_ocr": {"attempted": len(figures), "transcribed": sum(bool(e['figure_ocr']) for e in figures)}}
