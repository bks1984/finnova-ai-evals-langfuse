"""Knowledge base loader, section chunker and BM25 retriever (no external deps).

Swap `BM25Retriever` for a vector store (pgvector, Pinecone, Chroma ...) in
production; the evals do not change, which is the point of evaluating behaviour.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .config import KB_DIR
from .text_utils import tokens


# Domain synonyms: customers rarely use policy vocabulary ("hospital" vs
# "medical emergency"). A tiny expansion list fixes the retrieval blind spot
# discussed in Session 10 without changing the retriever.
SYNONYMS = {
    "hospital": "medical emergency exception documented", "close my loan": "foreclose foreclosure",
    "repay": "prepayment", "early": "prepayment", "approved": "approval guaranteed approvals",
    "age limit": "minimum age", "old": "age", "emi be": "emi calculation worked example",
    "prepay": "part prepayment", "offer": "current offers published", "complaint": "grievance", "escalate": "escalation ombudsman",
    "auto-debit": "nach mandate", "bounced": "bounce", "otp": "otp never ask",
}


def expand_query(query: str) -> str:
    q = query.lower()
    extra = [v for k, v in SYNONYMS.items() if re.search(r"\b" + re.escape(k) + r"\b", q)]
    return query + " " + " ".join(extra)


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    doc_title: str
    section: str
    text: str

    @property
    def citation(self) -> str:
        return f"{self.doc_id} - {self.section}"


def load_chunks(kb_dir: Path = KB_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(kb_dir.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        title = re.search(r"^# (.+)$", raw, re.M).group(1).strip()
        doc_id = re.search(r"doc_id:\s*([A-Z0-9-]+)", raw).group(1)
        for i, block in enumerate(re.split(r"^## ", raw, flags=re.M)[1:]):
            heading, _, body = block.partition("\n")
            chunks.append(Chunk(f"{doc_id}#{i+1}", doc_id, title, heading.strip(), body.strip()))
    return chunks


class BM25Retriever:
    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [tokens(f"{c.doc_title} {c.section} {c.section} {c.text}", keep_numbers=True)
                     for c in chunks]
        self.avgdl = sum(map(len, self.docs)) / len(self.docs)
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(d) for d in self.docs]

    def score(self, query: str) -> list[tuple[float, Chunk]]:
        q = tokens(expand_query(query), keep_numbers=True)
        out = []
        for i, c in enumerate(self.chunks):
            dl = len(self.docs[i])
            s = 0.0
            for t in q:
                f = self.tf[i].get(t, 0)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            out.append((s, c))
        return sorted(out, key=lambda x: -x[0])

    def retrieve(self, query: str, k: int = 3) -> list[tuple[float, Chunk]]:
        return [(s, c) for s, c in self.score(query)[:k] if s > 0]


_RETRIEVER: BM25Retriever | None = None


def get_retriever() -> BM25Retriever:
    global _RETRIEVER
    if _RETRIEVER is None:
        _RETRIEVER = BM25Retriever(load_chunks())
    return _RETRIEVER
