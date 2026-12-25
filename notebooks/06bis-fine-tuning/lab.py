"""Portable data, inference and reporting helpers for the verifier SFT lab."""
from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
import csv
import json
import math
import statistics
import time

from jsonschema import Draft202012Validator, ValidationError

BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
REVISION = "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"
LABELS = ("supported", "uncertain", "contradicted")
SPLITS = ("train", "val", "test")
SEED = 42


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def payload_of(row):
    return json.loads(row["prompt"][1]["content"])


def reference_of(row):
    return json.loads(row["completion"][0]["content"])


def validate_review(raw, payload, schema):
    review = json.loads(raw)
    Draft202012Validator(schema).validate(review)
    claims = {claim["claim_index"]: claim for claim in payload["claims"]}
    indices = [check["claim_index"] for check in review["checks"]]
    if sorted(indices) != sorted(claims):
        raise ValueError("La couverture des affirmations est incorrecte.")
    spans = payload["source_spans"]
    for check in review["checks"]:
        claim_sources = {source["id"]: source for source in claims[check["claim_index"]]["sources"]}
        selected = check.get("source_spans", [])
        if any(key not in spans or spans[key]["source_id"] not in claim_sources
               for key in selected):
            raise ValueError("Référence étrangère aux sources de l'affirmation.")
        for key in selected:
            span = spans[key]
            if span["quote"] not in claim_sources[span["source_id"]]["content"].splitlines():
                raise ValueError("Citation différente de la source.")
        if check["verdict"] == "supported" and not selected:
            raise ValueError("Preuve textuelle absente.")
    return review


def load_splits(root):
    data = Path(root) / "data"
    manifest = read_json(data / "manifest.json")
    schema = read_json(data / "support_review.schema.json")
    system_prompt = (data / "evidence_check.txt").read_text(encoding="utf-8")
    splits = {}
    for split in SPLITS:
        file = data / (split + ".jsonl")
        if sha256(file.read_bytes()).hexdigest() != manifest["splits"][split]["sha256"]:
            raise ValueError(f"Empreinte incorrecte : {split}")
        rows = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line]
        if len(rows) != manifest["splits"][split]["count"]:
            raise ValueError("Effectif différent du manifeste.")
        labels = Counter()
        for row in rows:
            if row["prompt"][0]["content"] != system_prompt:
                raise ValueError("Prompt système non conforme.")
            payload = payload_of(row)
            review = validate_review(row["completion"][0]["content"], payload, schema)
            labels.update(check["verdict"] for check in review["checks"])
        if labels != manifest["splits"][split]["labels"] or set(labels) != set(LABELS):
            raise ValueError(f"Classes incohérentes : {split}")
        splits[split] = rows
    # This demo groups by fact and page, which does not imply equipment independence.
    for left, right in (("train", "val"), ("train", "test"), ("val", "test")):
        for key in ("id", "group_id", "source_page"):
            if {r[key] for r in splits[left]} & {r[key] for r in splits[right]}:
                raise ValueError(f"Chevauchement {left}/{right} sur {key}")
        for first in splits[left]:
            for second in splits[right]:
                a, b = payload_of(first), payload_of(second)
                for ca in a["claims"]:
                    for cb in b["claims"]:
                        normalize = lambda s: " ".join(s.casefold().split())
                        if SequenceMatcher(None, normalize(ca["text"]), normalize(cb["text"])).ratio() >= .92:
                            raise ValueError(f"Quasi-doublon : {first['id']} / {second['id']}")
    return splits, manifest, schema


def dataset_version(manifest):
    return manifest["version"] + ":" + sha256(
        json.dumps(manifest, sort_keys=True).encode()
    ).hexdigest()


def device_info():
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("Sélectionner un runtime NVIDIA GPU dans Colab.")
    props = torch.cuda.get_device_properties(0)
    return {"gpu": props.name, "vram_gib": round(props.total_memory / 2**30, 2),
            "torch": torch.__version__, "cuda": torch.version.cuda,
            "compute_capability": list(torch.cuda.get_device_capability(0)),
            "bf16": torch.cuda.get_device_capability(0)[0] >= 8 and torch.cuda.is_bf16_supported()}


def gpu_dtype():
    import torch
    ampere_or_newer = torch.cuda.get_device_capability(0)[0] >= 8
    return torch.bfloat16 if ampere_or_newer and torch.cuda.is_bf16_supported() else torch.float32


def load_tokenizer(model_id=BASE_MODEL, revision=REVISION):
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision, trust_remote_code=False, token=False)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    return tokenizer


def load_base(*, quantized=False, model_id=BASE_MODEL, revision=REVISION):
    from transformers import AutoModelForCausalLM
    kwargs = {"revision": revision, "torch_dtype": gpu_dtype(), "device_map": {"": 0},
              "trust_remote_code": False, "attn_implementation": "eager", "token": False}
    if quantized:
        from transformers import BitsAndBytesConfig
        kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=gpu_dtype())
    return AutoModelForCausalLM.from_pretrained(model_id, **kwargs)


def inspect_lengths(splits, tokenizer, limit):
    maxima = {}
    for split, rows in splits.items():
        lengths = [len(tokenizer.apply_chat_template(row["prompt"] + row["completion"],
                                                    tokenize=True, add_generation_prompt=False))
                   for row in rows]
        maxima[split] = max(lengths)
        if maxima[split] > limit:
            raise ValueError(f"{split}: certains exemples dépassent {limit} tokens ; ajuster la longueur.")
    return maxima


def generate(model, tokenizer, messages, max_new_tokens=256):
    import torch
    inputs = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True).to(model.device)
    with torch.inference_mode():
        output = model.generate(**inputs, do_sample=False, max_new_tokens=max_new_tokens,
                                temperature=None, top_p=None, top_k=None,
                                pad_token_id=tokenizer.pad_token_id)
    return tokenizer.decode(output[0, inputs["input_ids"].shape[-1]:], skip_special_tokens=True)


def structured(review):
    # Exact Match compares decisions and reference sets. Reasons are open-text.
    return sorted((check["claim_index"], check["verdict"], tuple(sorted(set(check.get("source_spans", [])))))
                  for check in review["checks"])


def evaluate(rows, predict, schema):
    records = []
    for row in rows:
        started = time.perf_counter()
        error = None
        raw = ""
        json_valid = False
        try:
            raw = predict(row["prompt"])
            Draft202012Validator(schema).validate(json.loads(raw))
            json_valid = True
            review = validate_review(raw, payload_of(row), schema)
        except (ValueError, ValidationError, TypeError, RuntimeError) as exc:
            review = None
            error = str(exc)[:500]
        records.append({"id": row["id"], "equipment_id": row["equipment_id"], "expected": reference_of(row),
                        "predicted": review, "raw": raw, "error": error, "json_valid": json_valid,
                        "seconds": round(time.perf_counter() - started, 4)})
    return records


def summarize(records):
    from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
    gold, pred = [], []
    valid, exact = 0, 0
    for item in records:
        expected = item["expected"]
        predicted = item["predicted"]
        if predicted:
            valid += 1
            exact += structured(expected) == structured(predicted)
        checks = {c["claim_index"]: c for c in predicted["checks"]} if predicted else {}
        for check in expected["checks"]:
            gold.append(check["verdict"])
            pred.append(checks.get(check["claim_index"], {}).get("verdict", "invalid"))
    if not records:
        raise ValueError("Aucun exemple à évaluer.")
    precision, recall, f1, counts = precision_recall_fscore_support(gold, pred, labels=LABELS, zero_division=0)
    unsafe = sum(g != "supported" and p == "supported" for g, p in zip(gold, pred))
    unsafe_denominator = sum(g != "supported" for g in gold)
    times = sorted(item["seconds"] for item in records)
    all_labels = [*LABELS, "invalid"]
    return {"examples": len(records), "claims": len(gold), "accuracy": float(accuracy_score(gold, pred)),
            "macro_f1": float(sum(f1)/len(f1)), "json_and_references_rate": valid / len(records),
            "json_schema_rate": sum(item["json_valid"] for item in records) / len(records),
            "reference_validation_rate": valid / len(records),
            "structured_exact_match": exact / len(records), "false_support_count": unsafe,
            "false_support_rate": unsafe / max(1, unsafe_denominator), "invalid_outputs": len(records)-valid,
            "p50_seconds": statistics.median(times), "p95_seconds": times[math.ceil(.95*len(times))-1],
            "labels": all_labels, "confusion_matrix": confusion_matrix(gold, pred, labels=all_labels).tolist(),
            "per_class": {label: {"precision": float(p), "recall": float(r), "f1": float(f), "count": int(n)}
                          for label, p, r, f, n in zip(LABELS, precision, recall, f1, counts)}}


def save_evaluation(directory, name, records, **metadata):
    directory = Path(directory)
    metrics = {**metadata, **summarize(records)}
    write_json(directory / (name + ".json"), metrics)
    (directory / (name + "-predictions.jsonl")).write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return metrics


def export_comparison(directory, metrics_by_model):
    directory = Path(directory)
    write_json(directory / "metrics.json", metrics_by_model)
    columns = ["model", "examples", "accuracy", "macro_f1", "json_schema_rate",
               "reference_validation_rate",
               "structured_exact_match", "false_support_count", "false_support_rate",
               "invalid_outputs", "p50_seconds", "p95_seconds"]
    with (directory / "experiments.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for name, metrics in metrics_by_model.items():
            writer.writerow({"model": name, **metrics})
    failures = []
    for name in metrics_by_model:
        for line in (directory / (name + "-predictions.jsonl")).read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["predicted"] is None or structured(row["expected"]) != structured(row["predicted"]):
                failures.append({"model": name, **row})
    (directory / "failures.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in failures),
                                               encoding="utf-8")


def track_metrics(root, name, metadata, metrics):
    import os
    # Local experiment files are intentionally stored in the notebook directory.
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    import mlflow
    root = Path(root)
    mlflow.set_tracking_uri((root / "results" / "mlruns").resolve().as_uri())
    mlflow.set_experiment("MaintiDoc-6bis-LoRA")
    with mlflow.start_run(run_name=name):
        mlflow.log_params({k: str(v) for k, v in metadata.items()})
        mlflow.log_metrics({k: float(v) for k, v in metrics.items()
                            if isinstance(v, (int, float)) and math.isfinite(v)})
