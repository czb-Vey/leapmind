"""Small public-bank index. A lexical index is explicitly not an embedding index."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from functools import lru_cache

import httpx
import numpy as np


def content_hash(source: dict) -> str:
    fields = {k: source[k] for k in ('sourceId', 'sourceType', 'subject', 'gradeLevel', 'knowledgePoint', 'text', 'visibility')}
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def validate_sources(sources: list[dict]) -> list[dict]:
    if not 0 < len(sources) <= 10000:
        raise ValueError('Index requires 1..10000 sources')
    result, seen = [], set()
    for source in sources:
        if any(not isinstance(source.get(k), str) or not source[k].strip()
               for k in ('sourceId', 'sourceType', 'subject', 'gradeLevel', 'knowledgePoint', 'text', 'visibility')):
            raise ValueError('Incomplete source metadata')
        if source['visibility'] != 'PUBLIC' or source.get('ownerUserId') is not None or source.get('status') != 'ENABLED':
            raise ValueError('Only enabled public sources may enter shared index')
        if len(source['text']) > 12000 or source['sourceId'] in seen:
            raise ValueError('Duplicate source ID or excessive source length')
        seen.add(source['sourceId'])
        row = {k: source[k] for k in ('sourceId', 'sourceType', 'subject', 'gradeLevel', 'knowledgePoint', 'text', 'visibility', 'status')}
        row['contentHash'] = content_hash(row)
        result.append(row)
    return result


_BGE_DIGEST = '354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026'


@lru_cache(maxsize=1)
def load_bge(directory):
    from transformers import AutoModel, AutoTokenizer
    with (Path(directory) / 'model.safetensors').open('rb') as weights:
        if hashlib.file_digest(weights, 'sha256').hexdigest() != _BGE_DIGEST:
            raise ValueError('Unrecognized BGE weights')
    tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
    model = AutoModel.from_pretrained(directory, local_files_only=True, use_safetensors=True).eval()
    return tokenizer, model


def embed_bge(directory, texts):
    import torch
    tokenizer, model = load_bge(directory)
    batch = tokenizer(texts, padding=True, truncation=True, max_length=512, return_tensors='pt')
    with torch.inference_mode():
        matrix = model(**batch).last_hidden_state[:, 0].numpy()
    return normalized(matrix, len(texts))


class Embeddings:
    """Configured OpenAI-compatible embedding endpoint, no invented vectors."""

    def __init__(self):
        self.model = os.getenv('M1_EMBEDDING_MODEL', '')
        self.directory = os.getenv('M1_BGE_DIRECTORY')
        if self.directory:
            self.model = 'BAAI/bge-small-zh-v1.5@7999e1d3359715c523056ef9478215996d62a620'
        self.url = os.getenv('M1_EMBEDDING_BASE_URL', os.getenv('OPENAI_BASE_URL', 'https://api.openai.com/v1')).rstrip('/')
        self.key = os.getenv('M1_EMBEDDING_API_KEY', os.getenv('OPENAI_API_KEY', ''))

    async def embed(self, texts: list[str]) -> np.ndarray:
        if not 0 < len(texts) <= 32 or any(len(t) > 12000 for t in texts):
            raise ValueError('Embedding batch budget exceeded')
        if self.directory:
            try:
                return await asyncio.to_thread(embed_bge, self.directory, texts)
            except (ImportError, OSError, RuntimeError) as exc:
                raise ValueError('Local embedding unavailable') from exc
        if not self.model or not self.key:
            raise ValueError('EMBEDDING_NOT_CONFIGURED')
        async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
            response = await client.post(self.url + '/embeddings', headers={'Authorization': 'Bearer ' + self.key},
                                         json={'model': self.model, 'input': texts})
            response.raise_for_status()
            data = response.json()['data']
        if sorted(item['index'] for item in data) != list(range(len(texts))):
            raise ValueError('Embedding response indices mismatch')
        matrix = np.asarray([item['embedding'] for item in sorted(data, key=lambda item: item['index'])], dtype=np.float32)
        return normalized(matrix, len(texts))


def normalized(matrix: np.ndarray, rows: int) -> np.ndarray:
    if matrix.ndim != 2 or matrix.shape[0] != rows or not 1 <= matrix.shape[1] <= 8192 or not np.isfinite(matrix).all():
        raise ValueError('Invalid embedding matrix')
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if (norms <= 0).any():
        raise ValueError('Zero embedding')
    return matrix / norms


def tokens(text: str) -> set[str]:
    words = set(re.findall(r'[a-z0-9]+', text.lower()))
    for run in re.findall(r'[\u4e00-\u9fff]+', text):
        words.update(run[i:i+2] for i in range(max(1, len(run)-1)))
    return words


class BankIndex:
    def __init__(self, sources: list[dict], vectors=None, model='LEXICAL_FALLBACK'):
        self.sources = validate_sources(sources)
        self.vectors = None if vectors is None else normalized(np.asarray(vectors, dtype=np.float32), len(sources))
        if (self.vectors is None) != (model == 'LEXICAL_FALLBACK'):
            raise ValueError('Index model/vector mismatch')
        self.model = model
        self.version = hashlib.sha256((model + ''.join(s['contentHash'] for s in self.sources)).encode()).hexdigest()

    async def build_vectors(self, provider: Embeddings):
        blocks = []
        for offset in range(0, len(self.sources), 32):
            blocks.append(await provider.embed([s['text'] for s in self.sources[offset:offset+32]]))
        return BankIndex(self.sources, np.concatenate(blocks), provider.model)

    def save(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = json.dumps({'format': 1, 'sources': self.sources, 'model': self.model, 'version': self.version}, ensure_ascii=False).encode()
        # One atomic file prevents mixed metadata/vector generations after a crash.
        fd, temporary = tempfile.mkstemp(dir=path.parent, suffix='.npz')
        try:
            with os.fdopen(fd, 'wb') as handle:
                np.savez_compressed(handle, metadata=np.frombuffer(meta, dtype=np.uint8),
                                    vectors=self.vectors if self.vectors is not None else np.empty((0, 0)))
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @classmethod
    def load(cls, path: Path):
        with np.load(path, allow_pickle=False) as data:
            meta = json.loads(data['metadata'].tobytes())
            vectors = data['vectors'].copy()
        if meta['format'] != 1:
            raise ValueError('Unsupported index format')
        index = cls(meta['sources'], None if meta['model'] == 'LEXICAL_FALLBACK' else vectors, meta['model'])
        if index.version != meta['version']:
            raise ValueError('Index content hash mismatch')
        return index

    async def search(self, query: str, goal: dict, allowed_hashes: dict[str, str], provider=None, top_k=5) -> dict:
        """Java must pass current authorized source hashes to invalidate stale/deleted content."""
        if not 1 <= top_k <= 10 or not query.strip() or len(query) > 2000:
            raise ValueError('Invalid query budget')
        eligible = [(i, s) for i, s in enumerate(self.sources)
                    if allowed_hashes.get(s['sourceId']) == s['contentHash']
                    and all(goal.get(k) is None or s[k] == goal[k] for k in ('subject', 'gradeLevel', 'knowledgePoint'))]
        mode, vector = 'LEXICAL_FALLBACK', None
        if eligible and self.vectors is not None and provider is not None and provider.model == self.model:
            try:
                vector = (await asyncio.wait_for(provider.embed([query]), timeout=15))[0]
                if len(vector) != self.vectors.shape[1]:
                    vector = None
                else:
                    mode = 'VECTOR'
            except (httpx.HTTPError, ValueError, KeyError, TimeoutError):
                vector = None
        hits = []
        query_tokens = tokens(query)
        for i, source in eligible:
            lexical = len(query_tokens & tokens(source['text'])) / max(1, len(query_tokens))
            score = float(self.vectors[i] @ vector) if vector is not None else lexical
            if score > 0:
                hits.append({'source': source, 'score': score})
        hits.sort(key=lambda hit: -hit['score'])
        return {'hits': hits[:top_k], 'mode': mode, 'indexVersion': self.version}
