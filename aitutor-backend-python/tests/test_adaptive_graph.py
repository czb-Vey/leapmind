"""Actual compiled graph with deterministic failure/LLM fixtures only in unit tests."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from landppt.adaptive_practice import graph
from landppt.adaptive_practice.router import router

def context():
    return {'sessionId': 'unit-session', 'goal': {'subject':'数学','gradeLevel':'大学','knowledgePoint':'导数计算'},
            'candidates':[{'id':1,'subject':'数学','gradeLevel':'大学','knowledgePoint':'导数计算','questionType':'SINGLE_CHOICE',
                           'difficulty':'BASIC','status':'ENABLED','content':'函数 f(x)=x^3 在 x=2 处的导数是多少？',
                           'options':{'A':'12','B':'4','C':'8','D':'16'},'correctAnswer':'A','analysis':'导数为3x²，代入得12。'}],
            'history':[], 'recentResults':[]}

@pytest.mark.asyncio
async def test_bank_path_does_not_call_llm(monkeypatch):
    async def forbidden(*args,**kwargs): raise AssertionError('LLM must not be called')
    monkeypatch.setattr(graph,'generate',forbidden)
    result=await graph.next_question(context())
    assert result['question']['id']==1
    assert [x['node'] for x in result['traceSummary']]==['plan','search_and_diversify','select']

@pytest.mark.asyncio
async def test_no_evidence_ends_without_generation():
    request=context(); request['candidates']=[]
    result=await graph.next_question(request)
    assert result['status']=='NO_ELIGIBLE_QUESTION'
    assert result['traceSummary'][-1]['node']=='fallback'

@pytest.mark.asyncio
async def test_generation_failure_has_two_attempts_and_safe_trace(monkeypatch,tmp_path):
    request=context(); request['history']=request['candidates'][:]
    monkeypatch.setenv('M1_INDEX_PATH',str(tmp_path/'bank.npz'))
    async def failure(*args,**kwargs): raise ValueError('SECRET_MUST_NOT_LEAK')
    monkeypatch.setattr(graph,'generate',failure)
    result=await graph.next_question(request)
    assert len([x for x in result['traceSummary'] if x['node']=='generate_validate'])==2
    assert 'SECRET_MUST_NOT_LEAK' not in str(result)
    assert result['status']=='NO_ELIGIBLE_QUESTION'

@pytest.mark.asyncio
async def test_evidence_reaches_generation_node(monkeypatch,tmp_path):
    request=context(); request['history']=request['candidates'][:]
    monkeypatch.setenv('M1_INDEX_PATH',str(tmp_path/'bank.npz'))
    async def fixture(sources,goal,difficulty,history,timeout):
        assert sources[0]['sourceId']=='question:1'
        assert '3x²' in sources[0]['text']
        return {'content':'UNIT TEST ONLY'}
    monkeypatch.setattr(graph,'generate',fixture)
    result=await graph.next_question(request)
    assert result['reasonCode']=='RAG_GENERATED'

def test_internal_auth_and_budget(monkeypatch):
    app=FastAPI(); app.include_router(router); client=TestClient(app)
    monkeypatch.setenv('M1_INTERNAL_TOKEN','unit-test-token')
    assert client.post('/api/internal/ai/adaptive/next',json=context()).status_code==403
    assert client.post('/api/internal/ai/adaptive/next',json=context(),headers={'X-M1-Internal-Token':'unit-test-token'}).status_code==200
