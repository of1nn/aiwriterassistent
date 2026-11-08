"""Score a thesis export locally using the configured ONNX detector."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model-dir", type=Path)
    args = parser.parse_args()
    model_dir = args.model_dir
    if model_dir is None:
        configured = os.environ.get("THESIS_AI_DETECTOR_DIR")
        if configured:
            model_dir = Path(configured)
        elif os.name == "nt":
            model_dir = Path.home() / "AppData" / "Local" / "Temp" / "codex-ru-detector"
    if model_dir is None or not (model_dir / "inference.json").is_file():
        parser.error("Local detector missing. Set THESIS_AI_DETECTOR_DIR or pass --model-dir.")
    if args.draft.resolve() == args.output.resolve():
        parser.error("The report must have a different path from the draft.")

    sys.path.insert(0, str(model_dir / "deps"))
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    config = json.loads((model_dir / "inference.json").read_text(encoding="utf-8"))
    draft_bytes = args.draft.read_bytes()
    document = draft_bytes.decode("utf-8-sig")
    body = re.split(r"^#{1,6}[ \t]+Список литературы[ \t]*$", document, maxsplit=1, flags=re.MULTILINE)[0].strip()
    for rule in config["normalize"]:
        body = re.sub(rule["pattern"], rule["replacement"], body, flags=re.MULTILINE)
    tokenizer_path = model_dir / config["tokenizer"]
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    ids = tokenizer.encode(body.strip(), add_special_tokens=False).ids
    if not ids:
        parser.error("The draft body is empty.")

    width = config.get("read_length", config["max_length"]) - 2
    windows = [
        [config["cls_id"], *ids[i : i + width], config["sep_id"]]
        for i in range(0, len(ids), width)
    ]
    model_path = model_dir / config["file"]
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    scores = []
    for start in range(0, len(windows), 8):
        group = windows[start : start + 8]
        batch = np.full((len(group), max(map(len, group))), config["pad_id"], dtype=np.int64)
        mask = np.zeros_like(batch)
        for i, window in enumerate(group):
            batch[i, : len(window)] = window
            mask[i, : len(window)] = 1
        logits = session.run([config["output"]], {"input_ids": batch, "attention_mask": mask})[0]
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        ai = probabilities[:, config["labels"].index("ai")] / probabilities.sum(axis=1)
        scores.extend(ai.tolist())

    mean = float(np.mean(np.asarray(scores, dtype=np.float32)))
    threshold = config["threshold"]
    report = {
        "draft": str(args.draft),
        "draft_sha256": hashlib.sha256(draft_bytes).hexdigest(),
        "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
        "tokenizer_sha256": hashlib.sha256(tokenizer_path.read_bytes()).hexdigest(),
        "config_sha256": hashlib.sha256((model_dir / "inference.json").read_bytes()).hexdigest(),
        "scope": "all token windows, excluding the bibliography",
        "threshold": threshold,
        "tokens": len(ids),
        "windows": scores,
        "mean": mean,
        "label_at_mean_threshold": "ai" if mean >= threshold else "human",
    }
    result = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(result, encoding="utf-8")
    print(result, end="")


if __name__ == "__main__":
    main()
