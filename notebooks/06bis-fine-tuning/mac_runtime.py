"""Bounded local Apple Silicon runtime for the MaintiDoc LoRA lab."""
import gc
import os
import platform
import subprocess
import time
from pathlib import Path

os.environ['PYTORCH_ENABLE_MPS_FALLBACK'] = '0'
os.environ['TOKENIZERS_PARALLELISM'] = 'false'
os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
import psutil
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_ID = 'HuggingFaceTB/SmolLM2-135M-Instruct'
REVISION = '12fd25f77366fa6b3b4b768ec3050bf629380bac'
RUN_ID = 'lora-mps-135m-v1'
GIB = 2**30
SESSION_SECONDS = 300
MAX_NEW_TOKENS = 256


class ThermalLimitError(Exception):
    pass


def thermal_state():
    # NSProcessInfo: nominal=0, fair=1, serious=2, critical=3.
    result = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e',
                             'ObjC.import("Foundation"); $.NSProcessInfo.processInfo.thermalState'],
                            check=True, capture_output=True, text=True, timeout=10)
    return int(result.stdout.strip())


def health():
    available = psutil.virtual_memory().available / GIB
    thermal = thermal_state()
    if thermal >= 2:
        raise ThermalLimitError(f'Température système élevée (état {thermal}). Laisser refroidir le Mac.')
    return {'available_gib': round(available, 2), 'thermal_state': thermal,
            'mps_driver_gib': round(torch.mps.driver_allocated_memory() / GIB, 3)}


def configure():
    if platform.system() != 'Darwin' or not torch.backends.mps.is_available():
        raise RuntimeError('Utiliser le noyau Python local du Mac Apple Silicon (MPS).')
    recommended = torch.mps.recommended_max_memory()
    torch.set_num_threads(2)
    return {'device': 'mps', 'torch': torch.__version__, 'allocator': 'PyTorch default',
            'recommended_gib': round(recommended / GIB, 2), **health()}


def load_tokenizer(model_id=MODEL_ID, revision=REVISION):
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision, token=False, trust_remote_code=False)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    return tokenizer


def load_base(source=None, *, model_id=MODEL_ID, revision=REVISION):
    health()
    kwargs = dict(dtype=torch.float32, device_map={'': 'mps'}, low_cpu_mem_usage=True,
                  trust_remote_code=False, token=False, attn_implementation='eager')
    if source is None:
        kwargs['revision'] = revision
    else:
        kwargs['local_files_only'] = True
    model = AutoModelForCausalLM.from_pretrained(source or model_id, **kwargs)
    health()
    return model


def release():
    gc.collect()
    torch.mps.empty_cache()
