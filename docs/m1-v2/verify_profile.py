"""Exercise two isolated learners through ordinary M1 and read the resulting M6 strategy."""
import time
import secrets
import json
import os
from verify_live import learner, ROOT, EVIDENCE, BASE

goal={'subject':'数学','gradeLevel':'大学','knowledgePoint':'导数定义','questionCount':2}
def run(correct):
    c,auth=learner()
    q=c.get('/api/practice/next',params=goal).json()['data']['question']
    # Use feedback from a real answer to choose the remaining controlled test responses.
    answer='A'
    for i in range(12):
        r=c.post('/api/practice/submit',json={'questionId':q['id'],'userAnswer':answer,'sessionId':'eval-'+secrets.token_hex(8),'durationSeconds':25})
        r.raise_for_status()
        result=r.json()['data']
        key=result['question']['correctAnswer']
        answer=key if correct else next(k for k in 'ABCD' if k!=key)
    for attempt in range(16):
        time.sleep(3)
        sid=c.post(ROOT,json=goal).json()['data']['sessionId']
        s=c.post(ROOT+'/'+sid+'/next?turn=0').json()['data']['strategy']
        if s['mastery'] is not None:
            if os.getenv('M1_CAPTURE_PROFILE') == '1':
                capture(auth,sid,correct)
            c.post(ROOT+'/'+sid+'/complete')
            break
        c.post(ROOT+'/'+sid+'/complete')
    return {k:s.get(k) for k in ('mastery','difficulty','reasonCode','degraded')}
def capture(auth, sid, strong):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1200,'height':900})
        auth_json=json.dumps(auth,ensure_ascii=True)
        page.add_init_script(f"""const auth = {auth_json};
            localStorage.setItem('auth_token', auth.token);
            localStorage.setItem('auth_token_expiry', String(Date.now()+3600000));
            localStorage.setItem('user_info', JSON.stringify(auth.userInfo));
            localStorage.setItem('m1_adaptive_session:' + auth.userInfo.id, '{sid}');""")
        page.goto(BASE)
        page.get_by_text('做 题',exact=True).first.click()
        page.get_by_role('button',name='AI 智能练习',exact=True).click()
        page.get_by_text('依据既有学情选择起始难度').wait_for()
        name='09-profile-strong.png' if strong else '10-profile-weak.png'
        page.screenshot(path=EVIDENCE/name)
        browser.close()

if __name__=='__main__':
    out={'strong':run(True),'weak':run(False)}
    print(out)
    assert out['strong']['difficulty']!=out['weak']['difficulty'] and all(not v['degraded'] for v in out.values())
    (EVIDENCE/'profile-comparison.json').write_text(json.dumps(out,indent=2))
