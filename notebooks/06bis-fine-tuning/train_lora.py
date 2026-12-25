"""Small, resumable LoRA training loop for the Mac; no CUDA or TRL trainer."""
import shutil

import torch
from lab import write_json

RANK = 4
ALPHA = 8
MAX_LENGTH = 1024
STEPS_PER_SESSION = 10
LEARNING_RATE = 2e-4
SEED = 42


def encode_example(tokenizer, row):
    prompt = tokenizer.apply_chat_template(row['prompt'], tokenize=False, add_generation_prompt=True)
    complete = tokenizer.apply_chat_template(row['prompt'] + row['completion'], tokenize=False, add_generation_prompt=False)
    if not complete.startswith(prompt):
        raise ValueError('Le template ne fournit pas le préfixe attendu.')
    prefix = tokenizer(prompt, add_special_tokens=False)['input_ids']
    suffix = tokenizer(complete[len(prompt):], add_special_tokens=False)['input_ids']
    if not prefix or not suffix or len(prefix) + len(suffix) > MAX_LENGTH:
        raise ValueError(f'Exemple {row["id"]} hors limite de longueur {MAX_LENGTH}; ne pas tronquer les preuves.')
    return {'input_ids': prefix + suffix, 'labels': [-100] * len(prefix) + suffix}


def batch_for(row, device):
    return {key: torch.tensor([values], dtype=torch.long, device=device) for key, values in row.items()}


def latest_checkpoint(directory):
    if not directory.exists():
        return None
    return max((p for p in directory.glob('step-*') if (p/'state.json').is_file()), default=None)


def save_checkpoint(directory, model, optimizer, state):
    directory.mkdir(exist_ok=True, parents=True)
    step = state['step']
    target = directory / f'step-{step:04d}'
    temporary = directory / f'.step-{step:04d}.tmp'
    if temporary.exists():
        shutil.rmtree(temporary)
    temporary.mkdir()
    model.save_pretrained(temporary/'adapter', safe_serialization=True)
    torch.save(optimizer.state_dict(), temporary/'optimizer.pt')
    write_json(temporary/'state.json', state)
    temporary.rename(target)
    # Only prune old checkpoints after the new checkpoint is committed.
    for old in sorted(directory.glob('step-*'))[:-2]:
        shutil.rmtree(old)

