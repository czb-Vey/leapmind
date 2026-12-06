"""Ten explicit repository-seed relevance labels, evaluated without model credentials."""
import asyncio
import argparse
import json
from pathlib import Path
import time

from landppt.adaptive_practice.retrieval import BankIndex, Embeddings

QUERIES = [
    ('数学', '计算 sin(x)/x 在零点的极限', 'MATH-01'),
    ('数学', '乘积函数求导法则', 'MATH-02'),
    ('数学', '不定积分与原函数', 'MATH-03'),
    ('计算机', 'HTTP 资源未找到状态码', 'COMPUTER-07'),
    ('计算机', '数据库事务 ACID 原子性一致性', 'COMPUTER-08'),
    ('计算机', 'Git 创建并切换分支', 'COMPUTER-11'),
    ('物理', '牛顿第二定律与加速度', 'PHYSICS-01'),
    ('物理', '动能公式与质点速度', 'PHYSICS-02'),
    ('化学', '中性溶液的 pH', 'CHEMISTRY-03'),
    ('化学', '催化剂与活化能', 'CHEMISTRY-05'),
]


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--vector', action='store_true')
    args=parser.parse_args()
    index=BankIndex.load(Path('.m1-index/vector.npz' if args.vector else '.m1-index/bank.npz'))
    provider=Embeddings() if args.vector else None
    allowed = {s['sourceId']: s['contentHash'] for s in index.sources}
    rows = []
    for subject, query, suffix in QUERIES:
        expected = 'seed:V14:M1-BANK-20260809-' + suffix
        if expected not in allowed:
            raise ValueError('Evaluation label absent from index')
        start = time.perf_counter()
        result = await index.search(query, {'subject': subject, 'gradeLevel': '大学'}, allowed, provider)
        if args.vector and result['mode'] != 'VECTOR': raise RuntimeError('Vector search unavailable')
        ids = [hit['source']['sourceId'] for hit in result['hits']]
        rows.append({'query': query, 'subject': subject, 'expected': expected, 'returned': ids,
                     'hit': expected in ids, 'mode': result['mode'], 'elapsedMs': round((time.perf_counter()-start)*1000, 3)})
    report = {'labelOrigin': 'Engineer-defined relevance labels; not independent human evaluation',
              'dataset': 'Repository SQL seeds V10/V11/V14; not production data',
              'count': len(index.sources), 'indexVersion': index.version, 'queryCount': len(rows),
              'hitAt5': sum(row['hit'] for row in rows)/len(rows), 'results': rows}
    path = Path('../docs/m1-v2/evidence') / ('retrieval-vector.json' if args.vector else 'retrieval-lexical.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'queries': len(rows), 'hitAt5': report['hitAt5'], 'mode': index.model}))


if __name__ == '__main__':
    asyncio.run(main())
