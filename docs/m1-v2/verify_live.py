"""Run against the isolated local Vite/Java/Python stack. Creates disposable learners."""
import secrets
import time
import json
import sys
from pathlib import Path
import httpx

BASE = 'http://127.0.0.1:15173'
ROOT = '/api/practice/adaptive/sessions'
EVIDENCE = Path(__file__).parent / 'evidence'

def learner():
    name = 'm1check' + secrets.token_hex(5)
    creds = {'username': name, 'password':secrets.token_hex(8)}
    c = httpx.Client(base_url=BASE,timeout=45)
    r = c.post('/api/auth/register',json=creds)
    if r.status_code != 200: raise RuntimeError(('register',r.status_code,r.json().get('message','')[:200]))
    r=c.post('/api/auth/login',json=creds);r.raise_for_status()
    auth=r.json()['data']
    c.headers['Authorization']='Bearer '+auth['token']
    return c,auth

def check():
    routes=httpx.get('http://127.0.0.1:18001/openapi.json',timeout=30).json()['paths']
    assert '/api/internal/ai/adaptive/next' in routes and '/api/internal/ai/build-profile' in routes
    full=any(path.startswith('/v1/') for path in routes)
    a,_=learner(); b,_=learner()
    goal={'subject':'数学','gradeLevel':'大学','knowledgePoint':'导数定义','questionCount':3}
    def post(path,body=None):
        r=a.post(path,json=body);r.raise_for_status()
        return r.json()['data']
    session=post(ROOT,goal); path=ROOT+'/'+session['sessionId']
    assert b.get(path).status_code==404
    started=time.monotonic()
    first=post(path+'/next?turn=0')
    assert first['status']=='READY',first.get('reasonCode')
    assert first['reasonCode']=='QUESTION_BANK'
    q=first['question']
    assert not {'analysis','correctAnswer','sourceIds'} & q.keys()
    assert post(path+'/next?turn=0')['question']==q
    r=post(path+'/submit?turn=0',{'userAnswer':'A','durationSeconds':12})
    assert r==post(path+'/submit?turn=0',{'userAnswer':'B'})
    assert a.get(path).json()['data']==r
    nxt=post(path+'/next?turn=1')
    if 'question' in nxt:
        assert nxt['question']['id']!=q['id'] and nxt['question']['content']!=q['content']
    end=post(path+'/complete'); assert end==post(path+'/complete') and end['answeredCount']==1
    empty=post(ROOT,{**goal,'knowledgePoint':'不存在的测试知识点'})
    assert post(ROOT+'/'+empty['sessionId']+'/next?turn=0')['status']=='NO_ELIGIBLE_QUESTION'
    ordinary_empty = a.get('/api/practice/next',params={'subject':'不存在的科目','gradeLevel':'大学'})
    ordinary_empty.raise_for_status()
    assert not ordinary_empty.json()['data']['question']
    invalid = a.post(ROOT,json={**goal,'initialDifficulty':'HARD','maxDifficulty':'BASIC'})
    assert invalid.status_code == 409
    evidence={'scope':'Vite, authenticated Java, MySQL, '+('landppt.main:app' if full else 'isolated M1/M6 host'),
              'first':first['reasonCode'],'next':nxt['reasonCode'],'answered':end['answeredCount'],
              'foreignSessionHttp':404,'repeatNextSubmitComplete':'PASS','restore':'PASS','emptyScope':'PASS','ordinaryEmptyScope':'PASS','invalidDifficultyBoundsHttp':409,
              'elapsedSeconds':round(time.monotonic()-started,2),'nextTrace':nxt['traceSummary']}
    (EVIDENCE/'live-session.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    print(evidence)
if __name__=='__main__': check()
