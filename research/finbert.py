"""FinBERT inference for headlines and separately archived publisher content."""
import os
from hashlib import sha256
from pathlib import Path

MODEL = "ProsusAI/finbert"
REVISION = "0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031"


class FinBERT:
    def __init__(self):
        self.cache = {}
        self.model = None

    def _load(self):
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        folder = Path(os.getenv("FINBERT_DIR", "data/finbert")) / REVISION
        source = folder if (folder / "model.safetensors").is_file() else MODEL
        opts = dict(revision=REVISION, trust_remote_code=False)
        self.tokenizer = AutoTokenizer.from_pretrained(source, **opts)
        self.model = AutoModelForSequenceClassification.from_pretrained(
            source, use_safetensors=True, **opts).eval()
        self.labels = {v.lower(): k for k, v in self.model.config.id2label.items()}
        if set(self.labels) != {"positive", "negative", "neutral"}:
            raise ValueError("Unexpected FinBERT labels")

    def passages(self, text):
        """Split each paragraph into non-overlapping token windows without truncation."""
        import torch
        if self.model is None:
            self._load()
        width = self.model.config.max_position_embeddings - self.tokenizer.num_special_tokens_to_add()
        chunks = []
        for paragraph, line in enumerate(text.splitlines()):
            ids = self.tokenizer.encode(line, add_special_tokens=False, verbose=False)
            for offset in range(0, len(ids), width):
                chunks.append((paragraph, offset, ids[offset:offset+width]))
        results = []
        with torch.inference_mode():
            for i in range(0, len(chunks), 8):
                batch = chunks[i:i+8]
                inputs = self.tokenizer.pad([{"input_ids": self.tokenizer.build_inputs_with_special_tokens(ids)}
                                             for _, _, ids in batch], return_tensors="pt")
                probabilities = self.model(**inputs).logits.softmax(-1).tolist()
                for (paragraph, offset, ids), values in zip(batch, probabilities, strict=True):
                    results.append(dict(paragraph=paragraph, offset=offset, tokens=len(ids),
                        score=values[self.labels["positive"]] - values[self.labels["negative"]]))
        return results

    def score(self, titles):
        unseen = list(dict.fromkeys(t for t in titles if t not in self.cache))
        if unseen:
            import torch
            if self.model is None:
                self._load()
            with torch.inference_mode():
                for i in range(0, len(unseen), 16):
                    batch = unseen[i:i+16]
                    inputs = self.tokenizer(batch, padding=True, return_tensors="pt")
                    if inputs.input_ids.shape[1] > self.model.config.max_position_embeddings:
                        raise ValueError("Headline exceeds FinBERT input length")
                    probabilities = self.model(**inputs).logits.softmax(-1).tolist()
                    for title, values in zip(batch, probabilities, strict=True):
                        self.cache[title] = values[self.labels["positive"]] - values[self.labels["negative"]]
        return [self.cache[t] for t in titles]


def enrich(snapshot, scorer):
    """Keep the original VADER score, even when inference fails."""
    snapshot["finbert"] = dict(model=MODEL, revision=REVISION, status="empty")
    if not snapshot["news"]:
        return
    try:
        titles = [item["title"] for item in snapshot["news"]]
        scores = scorer.score(titles)
        if len(scores) != len(titles) or not all(-1 <= score <= 1 for score in scores):
            raise ValueError("Invalid FinBERT response")
        for item, score in zip(snapshot["news"], scores):
            item["finbert_score"] = score
        snapshot["finbert"]["status"] = "ok"
    except Exception as exc:
        snapshot["finbert"].update(status="error", error=type(exc).__name__)
        snapshot["errors"].append("finbert")


def paired(rows, scorer):
    """Retain matching inputs and observation times. Do not change stored snapshots."""
    vader, finbert, pairs = [], [], []
    for row in rows:
        items = [n for n in row["news"] if n.get("title") and n.get("score") is not None]
        scores = scorer.score([n["title"] for n in items]) if items else []
        rescored = []
        for item, score in zip(items, scores, strict=True):
            if not (-1 <= item["score"] <= 1 and -1 <= score <= 1):
                raise ValueError("Invalid sentiment score")
            rescored.append(dict(item, score=score))
            pairs.append(dict(observed=row["observed"], published=item["published"],
                              text_sha256=sha256(item["title"].encode()).hexdigest(),
                              vader=item["score"], finbert=score))
        vader.append(dict(row, news=items))
        finbert.append(dict(row, news=rescored))
    return vader, finbert, pairs
