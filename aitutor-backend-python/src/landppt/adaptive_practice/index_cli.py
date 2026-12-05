"""Build/rebuild/inspect a public-source export; never connects to business MySQL."""

import argparse
import asyncio
import json
from pathlib import Path

from .retrieval import BankIndex, Embeddings


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['build', 'rebuild', 'inspect'])
    parser.add_argument('--index', type=Path, default=Path('.m1-index/bank.npz'))
    parser.add_argument('--sources', type=Path)
    parser.add_argument('--lexical', action='store_true', help='Explicitly build a lexical fallback, not semantic vectors')
    args = parser.parse_args()
    if args.action == 'inspect':
        index = BankIndex.load(args.index)
    else:
        if args.action == 'build' and args.index.exists():
            parser.error('Index exists; use rebuild')
        if args.sources is None:
            parser.error('--sources required')
        index = BankIndex(json.loads(args.sources.read_text(encoding='utf-8')))
        if not args.lexical:
            index = await index.build_vectors(Embeddings())
        index.save(args.index)
    print(json.dumps({'count': len(index.sources), 'model': index.model, 'version': index.version,
                      'dimensions': 0 if index.vectors is None else index.vectors.shape[1]}))


if __name__ == '__main__':
    asyncio.run(main())
