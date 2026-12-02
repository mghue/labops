"""Allowlisted, section-level lexical retrieval over a fixed local corpus."""
import hashlib
import math
import re
from collections import Counter
from pathlib import Path

ASSETS = {
    "MIC-014": {"name": "Microscope camera", "model": "MC-200", "location": "Imaging lab · B214"},
    "MIC-021": {"name": "Microscope camera", "model": "MC-100", "location": "Teaching lab · A102"},
    "CEN-003": {"name": "Benchtop centrifuge", "model": "CF-8", "location": "Sample lab · B208"},
    "INC-007": {"name": "Incubator", "model": "IN-40", "location": "Culture lab · B210"},
}


def tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in {"the", "a", "is", "and", "to", "of", "for", "in", "it", "with"}]


class Corpus:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.chunks = {}
        for file in sorted(self.root.glob("*.md")):
            # Symlinks cannot expand the read boundary.
            if not file.resolve().is_relative_to(self.root) or file.is_symlink():
                continue
            text = file.read_text()
            model_match = re.search(r"^Model: (.+)$", text, re.M)
            if not model_match:
                continue
            model = model_match[1].strip()
            for number, section in enumerate(re.split(r"(?m)^## ", text)[1:], 1):
                title, _, body = section.partition("\n")
                source_id = f"{file.stem}:{number}"
                self.chunks[source_id] = {"source_id": source_id, "file": file.name, "model": model,
                                          "title": title.strip(), "text": body.strip(),
                                          "sha256": hashlib.sha256(body.strip().encode()).hexdigest(),
                                          "excerpts": [{"excerpt_id": f"{source_id}:s{i}", "quote": sentence}
                                                       for i, sentence in enumerate(re.split(r"(?<=[.!?])\s+", body.strip()), 1)]}
        for chunk in self.chunks.values():
            chunk["references"] = [{"source_id": c["source_id"], "title": c["title"],
                                    "diagnostic_codes": re.findall(r"\b[A-Z]\d{2}\b", c["title"])}
                                   for c in self.chunks.values() if c["model"] == chunk["model"]
                                   and c["source_id"] != chunk["source_id"] and c["title"] in chunk["text"]]
        self.counts = {key: Counter(tokens(c["title"] + " " + c["text"])) for key, c in self.chunks.items()}

    def read(self, source_id):
        # IDs only: no arbitrary path, URL, shell, upload or network tools.
        if source_id not in self.chunks:
            raise ValueError("Unknown source ID; arbitrary file access is not permitted")
        return self.chunks[source_id]

    def search(self, query, model, limit=2):
        query_tokens = set(tokens(query))
        if not query_tokens:
            return []
        candidates = [(key, c) for key, c in self.chunks.items() if c["model"] == model]
        scored = []
        for key, chunk in candidates:
            counts = self.counts[key]
            score = 0.0
            for token in query_tokens:
                df = sum(token in self.counts[k] for k, _ in candidates)
                weight = math.log(1 + (len(candidates) + 1) / (df + 1))
                score += weight * min(counts[token], 3)
            score /= 1 + 0.003 * len(tokens(chunk["text"]))
            if score > 0:
                scored.append((score, chunk))
        return [{**chunk, "score": round(score, 3)} for score, chunk in sorted(scored, key=lambda pair: -pair[0])[:limit]]
