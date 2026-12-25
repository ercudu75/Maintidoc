"""Bounded local Tesseract OCR with page-coordinate provenance and no remote calls."""
from __future__ import annotations
import csv
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import pymupdf
from .config import DATA_ROOT


def ocr_figure(image: bytes) -> str:
    """Transcribe one figure or photo while retaining its column spacing."""
    executable = shutil.which('tesseract')
    if not executable:
        return ''
    try:
        result = subprocess.run(
            [executable, 'stdin', 'stdout', '--psm', '6', '-c', 'preserve_interword_spaces=1'],
            input=image, capture_output=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ''
    text = result.stdout.decode('utf-8', errors='replace').strip() if result.returncode == 0 else ''
    return text if len(text) <= 1200 else ''


def ocr_page(page, dpi=180):
    executable=shutil.which('tesseract')
    if not executable:
        raise RuntimeError('Tesseract is missing. Install it locally before ingesting scanned PDFs.')
    tessdata=DATA_ROOT/'ocr/tessdata'
    custom=tessdata.is_dir() and (tessdata/'fra.traineddata').is_file()
    options=['--tessdata-dir',str(tessdata)] if custom else []
    langs='fra+eng' if custom else 'eng'
    with tempfile.TemporaryDirectory(prefix='maintidoc-ocr-') as directory:
        path=Path(directory)/'page.png'
        page.get_pixmap(dpi=dpi,alpha=False).save(path)
        completed=subprocess.run([executable,str(path),'stdout',*options,'-l',langs,'--psm','3',
                                  '-c','tessedit_create_tsv=1','-c','tessedit_create_txt=0'],capture_output=True,text=True,timeout=60)
    if completed.returncode:
        raise RuntimeError(f'Tesseract failed: {completed.stderr[-600:]}')
    if not completed.stdout.startswith('level\tpage_num'):
        raise RuntimeError('Tesseract did not return TSV coordinates; inspect the local OCR configuration.')
    lines={}
    for row in csv.DictReader(io.StringIO(completed.stdout),delimiter='\t'):
        text=(row.get('text') or '').strip()
        if not text:
            continue
        key=(row['block_num'],row['par_num'],row['line_num'])
        group=lines.setdefault(key,[])
        group.append(row)
    records=[]
    scale=72/dpi
    for words in lines.values():
        left=min(int(w['left']) for w in words); top=min(int(w['top']) for w in words)
        right=max(int(w['left'])+int(w['width']) for w in words)
        bottom=max(int(w['top'])+int(w['height']) for w in words)
        bbox=pymupdf.Rect(left*scale,top*scale,right*scale,bottom*scale)*page.derotation_matrix
        records.append({'text':' '.join(w['text'] for w in words),'bbox':list(bbox),
                        'ocr_mean_confidence':sum(float(w['conf']) for w in words)/len(words), 'ocr_language':langs})
    return records


def provision_ocr():
    """Download pinned official fast OCR language data explicitly; never at query time."""
    import hashlib,json,urllib.request
    # Fixed reviewed tessdata_fast repository revision; downloaded assets are runtime state.
    commit='65727574dfcd264acbb0c3e07860e4e9e9b22185'
    root=DATA_ROOT/'ocr/tessdata';root.mkdir(parents=True,exist_ok=True)
    records={}
    for language in ('eng','fra'):
        target=root/f'{language}.traineddata'
        if not target.exists():
            url=f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{commit}/{language}.traineddata'
            with urllib.request.urlopen(url,timeout=60) as response:
                data=response.read(20_000_000)
            if len(data)<100_000:
                raise RuntimeError(f'Invalid Tesseract {language} language download.')
            temporary=target.with_suffix('.tmp');temporary.write_bytes(data);temporary.replace(target)
        records[language]={'source_revision':commit,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}
    (root/'manifest.json').write_text(json.dumps(records,indent=2)+'\n')
    return records
