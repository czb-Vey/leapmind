"""A real bounded LangGraph; Java supplies all authorized business context."""
import asyncio
import httpx
import os
from pathlib import Path
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .diversity import rank_candidates
from .generation import generate
from .retrieval import BankIndex, Embeddings
from .strategy import advance, initial_strategy


def setting(name, default, low, high):
    try:
        value = int(os.getenv(name, default))
    except ValueError:
        value = default
    return max(low, min(value, high))


class State(TypedDict, total=False):
    request: dict
    strategy: dict
    trace: list
    candidates: list
    sources: list
    retries: int
    deadline: float
    question: dict | None
    reason: str


def step(state, node, **facts):
    return [*state.get('trace', []), {'node': node, **facts}]


def plan(state):
    request = state['request']
    strategy = request.get('strategy') or initial_strategy(request['goal'], request.get('profileSnapshot'))
    strategy = advance(strategy, request.get('recentResults', []))
    return {'strategy': strategy, 'trace': step(state, 'plan', difficulty=strategy['difficulty']), 'retries': 0}


async def bank(state):
    request = state['request']
    pool = [q for q in request.get('candidates', []) if q.get('ownerUserId') is None
            and q.get('correctAnswer') in ('A','B','C','D')
            and all(str((q.get('options') or {}).get(k) or '').strip() for k in 'ABCD')]
    history = request.get('history', [])
    provider = Embeddings()
    vectors = {}
    if provider.model and (provider.directory or provider.key):
        rows = list({q['id']: q['content'] for q in [*pool, *history] if q.get('id') and q.get('content')}.items())
        async def embed_rows():
            result = {}
            for offset in range(0, len(rows), 32):
                batch = rows[offset:offset+32]
                values = await provider.embed([text for _, text in batch])
                result.update(zip((key for key, _ in batch), values))
            return result
        try:
            vectors = await asyncio.wait_for(embed_rows(), timeout=5)
        except (ValueError, KeyError, TimeoutError, httpx.HTTPError):
            pass
    candidates = rank_candidates(pool, history, request['goal'], state['strategy']['difficulty'], vectors)
    return {'candidates': candidates, 'trace': step(state, 'search_and_diversify', count=len(candidates),
            mode='VECTOR' if vectors else 'LEXICAL_FALLBACK')}


def select(state):
    return {'question': state['candidates'][0]['question'], 'reason': 'QUESTION_BANK', 'trace': step(state, 'select', status='PASS')}


async def retrieve(state):
    request = state['request']
    raw_sources = [{'sourceId': 'question:' + str(q['id']), 'sourceType': 'PUBLIC_QUESTION_BANK',
                    'subject': q['subject'], 'gradeLevel': q['gradeLevel'], 'knowledgePoint': q['knowledgePoint'],
                    'text': q['content'] + '\n解析：' + q['analysis'], 'visibility': 'PUBLIC', 'status': 'ENABLED'}
                   for q in request.get('candidates', []) if q.get('analysis') and q.get('status') == 'ENABLED'
                   and q.get('ownerUserId') is None]
    if not raw_sources:
        return {'sources': [], 'trace': step(state, 'retrieve', status='NO_SOURCE')}
    current = BankIndex(raw_sources)
    allowed = {s['sourceId']: s['contentHash'] for s in current.sources}
    # Each authorized public pool has its own content version; never reuse another pool's vectors.
    provider = Embeddings()
    configured = os.getenv('M1_INDEX_PATH')
    path = Path(configured) if configured else Path('.m1-index/live') / (current.version + '.npz')
    try:
        index = BankIndex.load(path)
    except (OSError, ValueError, KeyError):
        index = current
    built_vectors = False
    if index.model == 'LEXICAL_FALLBACK' and provider.model and (provider.directory or provider.key):
        try:
            index = await asyncio.wait_for(current.build_vectors(provider), timeout=5)
            built_vectors = True
        except (ValueError, KeyError, TimeoutError, httpx.HTTPError):
            index = current
    if not configured and (not path.exists() or built_vectors):
        try:
            index.save(path)
        except OSError:
            pass  # The authorized in-memory index is still usable on a read-only volume.
    top_k = setting('M1_RETRIEVAL_TOP_K', 5, 1, 5)
    result = await index.search(request['goal']['knowledgePoint'], request['goal'], allowed, provider, top_k)
    if not result['hits']:
        # Changed sources are usable now, but never reuse stale vectors.
        result = await current.search(request['goal']['knowledgePoint'], request['goal'], allowed, top_k=top_k)
    return {'sources': [h['source'] for h in result['hits']],
            'trace': step(state, 'retrieve', count=len(result['hits']), mode=result['mode'], indexVersion=result['indexVersion'])}


async def generate_node(state):
    retries = state['retries'] + 1
    remaining = state['deadline'] - time.monotonic()
    try:
        if remaining <= .1:
            raise TimeoutError()
        question = await generate(state['sources'], state['request']['goal'], state['strategy']['difficulty'],
                                  state['request'].get('history', []), timeout=min(setting('M1_GENERATION_TIMEOUT_SECONDS', 12, 1, 20), remaining))
        return {'question': question, 'reason': 'RAG_GENERATED', 'retries': retries,
                'trace': step(state, 'generate_validate', status='PASS', attempt=retries)}
    except Exception as error:
        # Never publish provider messages/prompts/credentials in trace.
        return {'question': None, 'retries': retries, 'reason': 'GENERATION_UNAVAILABLE',
                'trace': step(state, 'generate_validate', status='REJECTED', attempt=retries, errorType=type(error).__name__)}


def fallback(state):
    return {'question': None, 'reason': state.get('reason', 'NO_ELIGIBLE_QUESTION'),
            'trace': step(state, 'fallback', status='NO_ELIGIBLE_QUESTION')}


def generation_route(state):
    if state.get('question'):
        return END
    return 'generate' if state['retries'] < setting('M1_GENERATION_MAX_ATTEMPTS', 2, 1, 2) and time.monotonic() < state['deadline'] else 'fallback'


builder = StateGraph(State)
for name, function in [('plan', plan), ('bank', bank), ('select', select), ('retrieve', retrieve), ('generate', generate_node), ('fallback', fallback)]:
    builder.add_node(name, function)
builder.add_edge(START, 'plan')
builder.add_edge('plan', 'bank')
builder.add_conditional_edges('bank', lambda s: 'select' if s['candidates'] else 'retrieve')
builder.add_edge('select', END)
builder.add_conditional_edges('retrieve', lambda s: 'generate' if s['sources'] else 'fallback')
builder.add_conditional_edges('generate', generation_route)
builder.add_edge('fallback', END)
workflow = builder.compile()


async def next_question(request: dict):
    try:
        result = await asyncio.wait_for(workflow.ainvoke({'request': request, 'deadline': time.monotonic()+27,
                                                         'trace': []}, config={'recursion_limit': 16}), timeout=28)
    except TimeoutError:
        return {'question': None, 'status': 'NO_ELIGIBLE_QUESTION', 'reasonCode': 'BUDGET_EXHAUSTED', 'degraded': True, 'traceSummary': []}
    return {'question': result.get('question'), 'strategy': result['strategy'],
            'status': 'READY' if result.get('question') else 'NO_ELIGIBLE_QUESTION',
            'reasonCode': result['reason'], 'degraded': (result['strategy']['degraded'] or not result.get('question')
                or any(t.get('mode') == 'LEXICAL_FALLBACK' for t in result['trace'])), 'traceSummary': result['trace']}
