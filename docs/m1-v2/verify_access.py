"""Verify private visibility and concurrent scoring in the isolated database, using an explicitly owned bank copy."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
from verify_live import learner, EVIDENCE, ROOT

def sql(statement):
    binary=os.environ.get('M1_TEST_MYSQL','mysql')
    args=[binary,'--no-defaults','--host=127.0.0.1','--port=13316','--user=root','--database=leapmind_m1_test','--batch','--raw','--default-character-set=utf8mb4','--skip-column-names','--execute='+statement]
    return subprocess.check_output(args).decode('utf8').strip()

def main():
    a,auth=learner(); b,_=learner(); user=int(auth['userInfo']['id'])
    cols='title,content,option_a,option_b,option_c,option_d,correct_answer,analysis,chapter,knowledge_point,difficulty,track,subject,grade_level,question_type,status'
    qid=int(sql(f"INSERT INTO practice_questions ({cols},owner_user_id) SELECT {cols},{user} FROM practice_questions WHERE owner_user_id IS NULL AND question_type='SINGLE_CHOICE' AND status='ENABLED' ORDER BY id LIMIT 1;SELECT LAST_INSERT_ID()"))
    detail=b.get('/api/practice/questions/'+str(qid))
    assert detail.status_code>=400
    public=b.get('/api/practice/questions',params={'pageSize':100}).json()['data']['records']
    assert all(q['id']!=qid for q in public)
    forbidden=b.post('/api/practice/submit',json={'questionId':qid,'userAnswer':'B','sessionId':'test-private'})
    assert forbidden.status_code>=400
    sid=a.post(ROOT,json={'subject':'数学','gradeLevel':'大学','knowledgePoint':'导数定义','questionCount':1}).json()['data']['sessionId']
    path=ROOT+'/'+sid
    assert a.post(path+'/next?turn=0').json()['data']['question']['id']==sid+':0'
    with ThreadPoolExecutor(4) as executor:
        replies=list(executor.map(lambda _:a.post(path+'/submit?turn=0',json={'userAnswer':'A'}).json()['data'],range(4)))
    assert all(x==replies[0] for x in replies)
    a.post(path+'/complete');a.post(path+'/complete')
    records=int(sql(f'SELECT COUNT(*) FROM practice_answer_records WHERE user_id={user}'))
    events=sql(f"SELECT event_type,COUNT(*) FROM user_events WHERE user_id={user} GROUP BY event_type")
    assert records==1 and 'answer_question\t1' in events and 'finish_practice\t1' in events
    out={'concurrentSubmits':4,'answerRecords':records,'eventCounts':dict(line.split('\t') for line in events.splitlines()),'privateDetailHttp':detail.status_code,'privateSubmitHttp':forbidden.status_code,'privateInBank':False,'fixture':'Private copy of a public seed, for access tests only'}
    (EVIDENCE/'access-concurrency.json').write_text(json.dumps(out,indent=2))
    print(out)
if __name__=='__main__':main()
