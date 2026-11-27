"""P5.4 Knowledge index: runbooks + application notes + past incidents.

Embeddings: sentence-transformers (all-MiniLM-L6-v2, 384-d), L2-normalised so
inner product = cosine similarity, stored in a FAISS IndexFlatIP (exact
search; the corpus is small). If the embedding model cannot be loaded (e.g.
offline first run), a TF-IDF index is used instead - the API is identical.

search() = metadata filter (kind / application / fault type) + cosine top-k,
optionally re-ranked with MMR so the top results are not near-duplicates.

Usage: python -m aiops.knowledge.index      (re)build the index
"""
from __future__ import annotations

import json
import pickle
import re
from functools import lru_cache

import numpy as np
import yaml

from aiops import config
from aiops.contracts import RetrievedDoc

IDX_DIR = config.KB_INDEX_DIR
FRONT = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)


def _read_md(path, kind: str) -> dict:
    raw = path.read_text(encoding="utf-8")
    m = FRONT.match(raw.replace("\r\n", "\n"))
    meta, body = (yaml.safe_load(m.group(1)), m.group(2).strip()) if m else ({}, raw)
    return {"doc_id": meta.get("id", path.stem), "kind": kind, "title": meta.get("title", path.stem),
            "text": f"{meta.get('title', '')}\n{body}", "metadata": {k: v for k, v in meta.items() if k not in ("id", "title")}}


def load_corpus() -> list[dict]:
    docs = [_read_md(p, "runbook") for p in sorted((config.KNOWLEDGE_DIR / "runbooks").glob("*.md"))]
    docs += [_read_md(p, "app_note") for p in sorted((config.KNOWLEDGE_DIR / "app_notes").glob("*.md"))]
    hist = IDX_DIR / "history_docs.json"
    if hist.exists():
        docs += json.loads(hist.read_text())
    return docs


class _Embedder:
    def __init__(self):
        self.kind = "tfidf"
        self.model = None
        try:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(config.EMBEDDING_MODEL, device="cpu")
            self.kind = "sentence-transformers"
        except Exception as e:  # offline / blocked: fall back to TF-IDF
            print(f"[kb] embedding model unavailable ({type(e).__name__}); using TF-IDF")

    def fit(self, texts):
        if self.model is None:
            from sklearn.feature_extraction.text import TfidfVectorizer
            self.vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True).fit(texts)

    def encode(self, texts) -> np.ndarray:
        if self.model is not None:
            v = self.model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
            return np.asarray(v, dtype=np.float32)
        v = self.vec.transform(texts).toarray().astype(np.float32)
        n = np.linalg.norm(v, axis=1, keepdims=True)
        return v / np.maximum(n, 1e-9)


def build() -> None:
    import faiss
    docs = load_corpus()
    emb = _Embedder()
    emb.fit([d["text"] for d in docs])
    X = emb.encode([d["text"] for d in docs])
    index = faiss.IndexFlatIP(X.shape[1])
    index.add(X)
    faiss.write_index(index, str(IDX_DIR / "kb.faiss"))
    (IDX_DIR / "kb_docs.json").write_text(json.dumps(docs, indent=1))
    meta = {"embedder": emb.kind, "model": config.EMBEDDING_MODEL if emb.kind != "tfidf" else None,
            "n_docs": len(docs), "dim": int(X.shape[1])}
    (IDX_DIR / "kb_meta.json").write_text(json.dumps(meta, indent=1))
    if emb.kind == "tfidf":
        (IDX_DIR / "tfidf.pkl").write_bytes(pickle.dumps(emb.vec))
    print(f"knowledge index: {meta}")


class KnowledgeBase:
    def __init__(self):
        import faiss
        if not (IDX_DIR / "kb.faiss").exists():
            build()
        self.index = faiss.read_index(str(IDX_DIR / "kb.faiss"))
        self.docs = json.loads((IDX_DIR / "kb_docs.json").read_text())
        self.meta = json.loads((IDX_DIR / "kb_meta.json").read_text())
        self.emb = _Embedder.__new__(_Embedder)
        self.emb.model, self.emb.kind = None, self.meta["embedder"]
        if self.meta["embedder"] == "tfidf":
            self.emb.vec = pickle.loads((IDX_DIR / "tfidf.pkl").read_bytes())
        else:
            from sentence_transformers import SentenceTransformer
            self.emb.model = SentenceTransformer(self.meta["model"], device="cpu")
        self._vecs = self.index.reconstruct_n(0, self.index.ntotal)

    def _ok(self, d, kinds, application, fault_type, sources=None):
        md = d.get("metadata", {})
        if kinds and d["kind"] not in kinds:
            return False
        # P14: a dataset-variant project only sees past incidents of its own variant
        # (runbooks and application notes are general knowledge, not dataset records)
        if sources is not None and d["kind"] == "incident" and \
                str(md.get("source_case", "")).split("__")[0] not in sources:
            return False
        if application and d["kind"] in ("incident", "app_note") and md.get("application") != application:
            return False
        if fault_type and d["kind"] == "incident" and md.get("fault_type") not in (fault_type, None):
            return False
        return True

    def search(self, query: str, k: int = 3, kinds: list[str] | None = None, application: str | None = None,
               fault_type: str | None = None, mmr_lambda: float | None = 0.7,
               sources: list[str] | None = None) -> list[RetrievedDoc]:
        q = self.emb.encode([query])
        sims, ids = self.index.search(q, len(self.docs))
        cand = [(int(i), float(s)) for i, s in zip(ids[0], sims[0])
                if i >= 0 and self._ok(self.docs[i], kinds, application, fault_type, sources)][: max(k * 5, 10)]
        if mmr_lambda is not None and len(cand) > k:
            chosen = [cand.pop(0)]
            while cand and len(chosen) < k:
                def mmr(c):
                    red = max(float(self._vecs[c[0]] @ self._vecs[x[0]]) for x in chosen)
                    return mmr_lambda * c[1] - (1 - mmr_lambda) * red
                best = max(cand, key=mmr)
                cand.remove(best)
                chosen.append(best)
            cand = chosen
        out = []
        for i, s in cand[:k]:
            d = self.docs[i]
            out.append(RetrievedDoc(doc_id=d["doc_id"], kind=d["kind"], title=d["title"], score=round(s, 4),
                                    text=d["text"], metadata=d.get("metadata", {})))
        return out

    def get(self, doc_id: str) -> dict | None:
        return next((d for d in self.docs if d["doc_id"] == doc_id), None)


@lru_cache(maxsize=1)
def kb() -> KnowledgeBase:
    return KnowledgeBase()


if __name__ == "__main__":
    build()
