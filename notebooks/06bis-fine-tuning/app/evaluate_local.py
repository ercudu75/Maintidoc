"""Evaluate the existing Mac model and an optional imported LoRA candidate."""
import argparse
from pathlib import Path

from app.main import available_models, ollama_chat
from lab import dataset_version, evaluate, load_splits, save_evaluation, export_comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="lora-demo-v1")
    parser.add_argument("--candidate", default=None)
    parser.add_argument("--baseline", default="qwen3:4b")
    args = parser.parse_args()
    if not args.run_id or Path(args.run_id).name != args.run_id or args.run_id in (".", ".."):
        parser.error("Identifiant d'expérience invalide.")
    root = Path(__file__).resolve().parents[1]
    splits, manifest, schema = load_splits(root)
    output = root / "results" / args.run_id / "local-evaluation"
    metadata = {"dataset_id": dataset_version(manifest), "split": "test", "runtime": "Ollama",
                "decoding": "schema-constrained", "num_predict": 256}
    selected = {"qwen3-local": args.baseline}
    if args.candidate:
        selected["lora-local"] = args.candidate
    tags = available_models()
    missing = set(selected.values()) - set(tags)
    if missing:
        parser.error("Modèle absent d'Ollama : " + ", ".join(sorted(missing)))
    metrics = {}
    for name, model in selected.items():
        rows = evaluate(splits["test"], lambda messages: ollama_chat(messages, model), schema)
        metrics[name] = save_evaluation(output, name, rows, **metadata, model=model, model_digest=tags[model])
        print(name, "accuracy", metrics[name]["accuracy"], "F1", metrics[name]["macro_f1"])
    export_comparison(output, metrics)
    print("Résultats :", output)


if __name__ == "__main__":
    main()
