"""Dependency-free BM25 and reciprocal rank fusion; no learned relevance claims."""
import math
import re
from collections import Counter


def tokens(text):
    english = re.findall(r'[a-z0-9]+', text.lower())
    chinese = re.findall(r'[\u4e00-\u9fff]+', text)
    return english + [s[i:i+2] for s in chinese for i in range(max(1, len(s)-1))]


def bm25(query, chunks, limit=8):
    terms = set(tokens(query))
    docs = [Counter(tokens(c['text'])) for c in chunks]
    lengths = [sum(d.values()) for d in docs]
    avg = sum(lengths) / max(1, len(docs)) or 1
    scores = []
    for chunk, counts, length in zip(chunks, docs, lengths):
        score = 0
        for term in terms:
            freq = counts[term]
            df = sum(term in d for d in docs)
            idf = math.log(1 + (len(docs)-df+.5)/(df+.5))
            score += idf * freq * 2.5 / (freq + 1.5*(.25+.75*length/avg))
        if score > 0:
            scores.append({**chunk, 'bm25_score': score})
    return sorted(scores, key=lambda c: (-c['bm25_score'], c['id']))[:limit]


def rrf(*rankings, k=60):
    scores, unique = {}, {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, 1):
            cid = chunk['id']
            unique[cid] = {**unique.get(cid, {}), **chunk}
            scores[cid] = scores.get(cid, 0) + 1/(k+rank)
    return [{**unique[cid], 'rrf_score': scores[cid]} for cid in sorted(scores, key=lambda c: (-scores[c], c))]
