"""Paired bank-only comparison using enabled single-choice questions from the isolated live seed."""
import itertools
import json
import random
import argparse
import asyncio
from landppt.adaptive_practice.retrieval import Embeddings
from verify_live import learner, EVIDENCE
from landppt.adaptive_practice.diversity import rank_candidates, ability, compare

# Engineering labels reviewed from repository stems: two methods recalled twice.
near={'重要极限','时间复杂度'}
points=['重要极限','时间复杂度','特征值','介词搭配','推理判断']
def duplicate(a,b):
    return a['knowledgePoint']==b['knowledgePoint'] and a['knowledgePoint'] in near

def evaluate():
    c,_=learner()
    rows=c.get('/api/practice/questions',params={'pageSize':100,'status':'ENABLED','questionType':'SINGLE_CHOICE'}).json()['data']['records']
    selected=[q for q in rows if q['knowledgePoint'] in points]
    parser=argparse.ArgumentParser()
    parser.add_argument('--vector', action='store_true')
    args=parser.parse_args()
    vectors={}
    if args.vector:
        matrix=asyncio.run(Embeddings().embed([q['content'] for q in selected]))
        vectors=dict(zip([q['id'] for q in selected],matrix))
    pairs=list(itertools.combinations(selected,2))
    errors=[];tp=fp=fn=0
    for a,b in pairs:
        label=duplicate(a,b)
        predicted=compare(a,b,(vectors[a['id']],vectors[b['id']]) if vectors else None).classification in ('EXACT_DUPLICATE','NEAR_DUPLICATE')
        tp+=label and predicted; fp+=predicted and not label;fn+=label and not predicted
        if predicted!=label: errors.append([a['content'],b['content']])
    results=[]
    for seed,point in itertools.product((11,29),points):
        pool=[q for q in selected if q['knowledgePoint']==point]
        random.Random(seed).shuffle(pool)
        goal={k:pool[0][k] for k in ('subject','gradeLevel','knowledgePoint','questionType')}
        served=[]
        for _ in pool:
            ranked=rank_candidates(pool,served,goal,'BASIC',vectors)
            if not ranked:break
            served.append(ranked[0]['question'])
        def stats(items):
            comparisons=list(itertools.combinations(items,2))
            return dict(count=len(items),pairs=len(comparisons),similar=sum(duplicate(a,b) for a,b in comparisons),abilities=len({ability(q) for q in items}-{'UNKNOWN'}))
        results.append(dict(seed=seed,point=point,baseline=stats(pool),adaptive=stats(served)))
    output=dict(scope='工程标注，当前隔离库，词法/结构规则，两个固定种子重复观察五个目标；规则开发样本，非独立盲测',labels=len(pairs),tp=tp,fp=fp,fn=fn,errors=errors,runs=results)
    for method in ('baseline','adaptive'):
        n=sum(r[method]['pairs'] for r in results);d=sum(r[method]['similar'] for r in results)
        output[method]={'similar':d,'pairs':n,'rate':d/n if n else None}
    output['mode']='VECTOR' if vectors else 'LEXICAL_FALLBACK'
    if vectors: output['scope']=output['scope'].replace('词法/结构规则','BGE 向量和结构规则')
    (EVIDENCE/('diversity-vector.json' if vectors else 'diversity-bank.json')).write_text(json.dumps(output,indent=2,ensure_ascii=False),encoding='utf8')
    print(len(pairs),tp,fp,fn,output['baseline'],output['adaptive'])
if __name__=='__main__':evaluate()
