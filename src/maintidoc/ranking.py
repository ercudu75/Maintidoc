"""Explicitly provisioned multilingual query encoder and frozen baseline reranker."""
from __future__ import annotations
import gc
import json
from pathlib import Path
import threading
from .config import PROJECT_ROOT, ollama_url
from .embeddings import local_snapshot

LOCK = PROJECT_ROOT / 'config/phase2-model-lock.json'
PROFILES = {
    'visual_text': {'name': 'sentence-transformers/clip-ViT-B-32-multilingual-v1', 'dimensions': 512, 'license': 'Apache-2.0'},
    'reranker': {'name': 'cross-encoder/mmarco-mMiniLMv2-L12-H384-v1', 'license': 'Apache-2.0'},
}
PATTERNS = ['*.json', '*.txt', '*.model', '*.safetensors']
IGNORE = ['onnx/*', 'openvino/*', 'tf_model.h5', 'pytorch_model.bin*']


def provision_phase2(lock_path=LOCK):
    """Download only required model assets and record immutable upstream commits."""
    from huggingface_hub import HfApi, snapshot_download
    previous = json.loads(lock_path.read_text()) if lock_path.exists() else {}
    records = {}
    for key, spec in PROFILES.items():
        revision = previous.get(key, {}).get('revision') or HfApi().model_info(spec['name']).sha
        snapshot_download(spec['name'], revision=revision, allow_patterns=PATTERNS, ignore_patterns=IGNORE)
        records[key] = {**spec, 'revision': revision}
    temporary = lock_path.with_suffix('.tmp')
    temporary.write_text(json.dumps(records, indent=2)+'\n')
    temporary.replace(lock_path)
    return records


class RankingModels:
    """Use one CPU model at a time; no query/startup operation downloads weights."""
    def __init__(self, lock_path=LOCK):
        self.lock_path = Path(lock_path)
        self._model = None
        self._kind = None
        self._lock = threading.RLock()

    def descriptors(self):
        if not self.lock_path.exists():
            raise RuntimeError('Run `uv run maintidoc provision --phase2` before enhanced retrieval.')
        records = json.loads(self.lock_path.read_text())
        for key, expected in PROFILES.items():
            if not records.get(key, {}).get('revision') or any(records[key].get(k) != v for k,v in expected.items()):
                raise ValueError('Invalid Phase 2 model lock; restore it or reprovision explicitly.')
        return records

    def release(self):
        with self._lock:
            self._model, self._kind = None, None
            gc.collect()

    def _load(self, kind):
        if self._kind == kind:
            return self._model
        self.release()
        from sentence_transformers import SentenceTransformer, CrossEncoder
        spec = self.descriptors()[kind]
        path = local_snapshot(spec['name'], spec['revision'], allow_patterns=PATTERNS, ignore_patterns=IGNORE)
        if kind == 'reranker':
            self._model = CrossEncoder(path, device='cpu', max_length=512, local_files_only=True, trust_remote_code=False)
        else:
            self._model = SentenceTransformer(path, device='cpu', local_files_only=True, trust_remote_code=False)
        self._kind = kind
        return self._model

    def visual_query(self, question):
        """Map French text directly into the original CLIP image vector space."""
        with self._lock:
            model = self._load('visual_text')
            return model.encode([question], normalize_embeddings=True, show_progress_bar=False)[0].tolist()

    def scores(self, question, passages):
        """Rerank only text/OCR; raw image bytes are never passed to this model."""
        if not passages:
            return []
        with self._lock:
            model = self._load('reranker')
            return model.predict([(question, p) for p in passages], batch_size=4, show_progress_bar=False).reshape(-1).tolist()


def provision_vision():
    """Create a project-only non-thinking profile from already installed 2B weights."""
    import hashlib,os,shutil,subprocess
    from ollama import Client
    endpoint = ollama_url()
    client = Client(host=endpoint, timeout=30)
    installed=client.list().models
    if not any(m.model=='qwen3-vl:2b' for m in installed):
        raise RuntimeError('Optional vision profile needs local qwen3-vl:2b weights; install that model explicitly first.')
    executable=shutil.which('ollama')
    if not executable:
        raise RuntimeError('Ollama CLI is required to create the local vision profile.')
    modelfile=PROJECT_ROOT/'config/Modelfile.vision'
    subprocess.run([executable,'create','maintidoc-qwen3-vl:2b','-f',str(modelfile)],check=True,capture_output=True,text=True,timeout=60,
                   env={**os.environ, 'OLLAMA_HOST': endpoint})
    models=client.list().models
    names={'qwen3:4b','qwen3:8b','qwen3-vl:2b','maintidoc-qwen3-vl:2b'}
    record={'vision_profile_modelfile_sha256':hashlib.sha256(modelfile.read_bytes()).hexdigest(),
            'models':{m.model:{'digest':m.digest,'size_bytes':m.size,'capabilities':client.show(m.model).capabilities,
                               'license':'Apache-2.0','quantization':'Q4_K_M'} for m in models if m.model in names},
            'note':'Project vision alias reuses installed weights; instruct renderer/parser prevents the original thinking-loop issue.'}
    (PROJECT_ROOT/'config/generation-models.json').write_text(json.dumps(record,indent=2)+'\n')
    return record
