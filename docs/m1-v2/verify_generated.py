from verify_live import learner, ROOT, EVIDENCE
from verify_access import sql
import time
import json

def verify():
    a,auth=learner()
    b,_=learner()
    sid=a.post(ROOT,json={'subject':'数学','knowledgePoint':'导数定义','gradeLevel':'大学','questionCount':3,'initialDifficulty':'ADVANCED'}).json()['data']['sessionId']
    p=ROOT+'/'+sid
    def post(t,body=None):
        r=a.post(p+t,json=body);r.raise_for_status();return r.json()['data']
    first=post('/next?turn=0')
    assert first['reasonCode']=='QUESTION_BANK'
    assert not post('/submit?turn=0',{'userAnswer':'A'})['result']['correct']
    start=time.monotonic(); turn=post('/next?turn=1'); elapsed=time.monotonic()-start
    print('generation status',turn['reasonCode'],[(t.get('node'),t.get('status'),t.get('errorType')) for t in turn['traceSummary']])
    assert turn['reasonCode']=='RAG_GENERATED'
    assert not {'analysis','correctAnswer','sourceIds'} & turn['question'].keys()
    state=json.loads(sql(f"SELECT state_json FROM practice_adaptive_sessions WHERE id='{sid}'"))
    q=state['question']
    qid=int(q['id'])
    uid=int(auth['userInfo']['id'])
    wrong=next(option for option in 'ABCD' if option!=q['correctAnswer'])
    result=post('/submit?turn=1',{'userAnswer':wrong,'durationSeconds':20})
    assert not result['result']['correct']
    following=post('/next?turn=2')
    assert following['strategy']['difficulty']=='BASIC' and following['strategy']['reasonCode']=='INCORRECT_STREAK'
    post('/complete')
    rows=int(sql(f'SELECT COUNT(*) FROM practice_answer_records WHERE question_id={qid} AND user_id={uid}'))
    mistakes=int(sql(f'SELECT COUNT(*) FROM practice_mistakes WHERE question_id={qid} AND user_id={uid}'))
    answer_events=int(sql(f"SELECT COUNT(*) FROM user_events WHERE user_id={uid} AND event_type='answer_question'"))
    assert rows==1 and mistakes==1 and answer_events==2
    assert int(sql(f'SELECT owner_user_id FROM practice_questions WHERE id={qid}'))==uid
    details=a.get(f'/api/practice/questions/{qid}').json()['data']
    assert details['id']==qid and 'correctAnswer' not in details and 'analysis' not in details
    assert b.get(f'/api/practice/questions/{qid}').status_code==400
    redo=a.post('/api/practice/submit',json={'questionId':qid,'userAnswer':q['correctAnswer'],
        'mode':'MISTAKE_REDO','sessionId':'m1-generated-redo'})
    redo.raise_for_status()
    grading=redo.json()['data']
    assert grading['correct'] and grading['points']>0
    assert q['sourceIds'] and all(x.startswith('question:') for x in q['sourceIds'])
    out={'generation':'RAG_GENERATED','elapsedSeconds':round(elapsed,3),'sourceIds':q['sourceIds'],
         'template':q['generationTemplate'],'privateAnswerRecords':rows,'privateMistakes':mistakes,
         'answerEvents':answer_events,'submittedCorrect':result['result']['correct'],'points':result['result']['points'],
         'difficultyAfterTwoWrong':following['strategy']['difficulty'],'ownerRedoPoints':grading['points'],
         'foreignDetailHttp':400,'trace':turn['traceSummary']}
    (EVIDENCE/'generated-live.json').write_text(json.dumps(out,indent=2),encoding='utf8')
if __name__=='__main__':verify()
