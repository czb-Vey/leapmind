import { useEffect, useRef, useState } from 'react';
import QuestionCard from './QuestionCard';
import ProgressBar from './ProgressBar';
import { request } from '../../services/api';
import { createAdaptiveSession, restoreAdaptiveSession, nextAdaptiveQuestion, submitAdaptiveAnswer, completeAdaptiveSession } from '../../services/adaptivePracticeService';

const labels = { BASIC: '基础', ADVANCED: '进阶', HARD: '挑战' };
const strategyReasons = {
  PROFILE: '依据既有学情选择起始难度',
  PROFILE_INSUFFICIENT: '学情证据不足，按所选难度开始',
  CORRECT_STREAK: '连续两题答对，按难度范围调整',
  INCORRECT_STREAK: '连续两题答错，按难度范围调整',
};
const reasons = { LOCAL_BANK_FALLBACK: '智能服务暂不可用，已从本次目标范围内选取题库题', QUESTION_BANK: '从现有题库中筛选并去重', RAG_GENERATED: '根据题库知识依据生成并校验', AI_SERVICE_UNAVAILABLE: '智能服务暂不可用，请稍后重试', GENERATION_UNAVAILABLE: '暂时无法生成符合要求的新题', NO_ELIGIBLE_QUESTION: '当前范围没有更多合适题目' };

export default function AdaptivePractice({ userId }) {
  const cacheKey = `m1_adaptive_session:${userId}`;
  const [session, setSession] = useState(null);
  const [filters, setFilters] = useState({});
  const [goal, setGoal] = useState({ subject: '', gradeLevel: '大学', knowledgePoint: '', initialDifficulty: 'BASIC', questionCount: 5 });
  const [answer, setAnswer] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const started = useRef(Date.now());
  const inFlight = useRef(false);
  const activeUser = useRef(userId);
  activeUser.current = userId;
  async function action(operation) {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setError('');
    try {
      const value = await operation();
      if (activeUser.current !== userId) return;
      if (value) {
        setSession(value);
        if (value.status === 'COMPLETED') localStorage.removeItem(cacheKey);
        else localStorage.setItem(cacheKey, value.sessionId);
      }
    } catch (e) { setError(e.message || '请求失败，请重试'); }
    finally { inFlight.current = false; setBusy(false); }
  }
  useEffect(() => {
    let cancelled = false;
    request('/api/practice/filters').then(r => { if (!cancelled) setFilters(r.data || {}); }).catch(e => { if (!cancelled) setError(e.message); });
    const id = localStorage.getItem(cacheKey);
    if (id) action(() => restoreAdaptiveSession(id));
    return () => { cancelled = true; };
    // Restore only when the authenticated user changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cacheKey]);
  useEffect(() => { setAnswer(null); started.current = Date.now(); }, [session?.turn, session?.sessionId]);

  const q = session?.question;
  const displayQuestion = q && { questionId: q.id, difficulty: { BASIC: 1, ADVANCED: 2, HARD: 3 }[q.difficulty], type: 'single_choice', content: { stem: q.content, options: Object.entries(q.options).map(([key, value]) => `${key}. ${value}`) }, correctAnswer: session.result?.correctAnswer, explanation: session.result?.analysis };
  const subjects = filters.practiceSubjects || filters.subjects || [];
  const points = filters.practiceKnowledgePointsBySubject?.[goal.subject] || filters.knowledgePointsBySubject?.[goal.subject] || filters.knowledgePoints || [];
  async function start() {
    await action(async () => {
      const created = await createAdaptiveSession(goal);
      localStorage.setItem(cacheKey, created.sessionId); setSession(created);
      return nextAdaptiveQuestion(created.sessionId, 0);
    });
  }
  const button = 'rounded-lg bg-indigo-600 px-4 py-2 text-white disabled:opacity-50';
  return <section className="mx-auto max-w-3xl space-y-4 p-4" aria-busy={busy}>
    <h2 className="text-xl font-semibold">AI 智能练习</h2>
    <p className="text-sm text-slate-600">根据你的学习情况选择题目，答题后调整下一题难度。</p>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">{error}</p>}
    {!session && <div className="grid gap-4 sm:grid-cols-2">
      <label>科目<select className="block w-full rounded border p-2" value={goal.subject} onChange={e => setGoal({ ...goal, subject: e.target.value, knowledgePoint: '' })}><option value="">请选择科目</option>{subjects.map(s => <option key={s} value={s}>{s}</option>)}</select></label>
      <label>知识点<select className="block w-full rounded border p-2" value={goal.knowledgePoint} onChange={e => setGoal({ ...goal, knowledgePoint: e.target.value })}><option value="">请选择知识点</option>{points.map(k => <option key={k} value={k}>{k}</option>)}</select></label>
      <label>年级<input className="block w-full rounded border p-2" value={goal.gradeLevel} maxLength={40} onChange={e => setGoal({ ...goal, gradeLevel: e.target.value })}/></label>
      <label>起始难度<select className="block w-full rounded border p-2" value={goal.initialDifficulty} onChange={e => setGoal({ ...goal, initialDifficulty: e.target.value })}>{Object.entries(labels).map(([v,l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label>最高难度<select className="block w-full rounded border p-2" value={goal.maxDifficulty || 'HARD'} onChange={e => setGoal({ ...goal, maxDifficulty:e.target.value, initialDifficulty:Object.keys(labels).indexOf(goal.initialDifficulty)>Object.keys(labels).indexOf(e.target.value)?e.target.value:goal.initialDifficulty })}>{Object.entries(labels).map(([v,l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label><input type="checkbox" checked={!!goal.fixedDifficulty} onChange={e => setGoal({ ...goal, fixedDifficulty: e.target.checked })}/> 固定所选难度</label>
      <label>目标题量<input type="number" min="1" max="10" className="block w-full rounded border p-2" value={goal.questionCount} onChange={e => setGoal({ ...goal, questionCount: Number(e.target.value) })}/></label>
      <button className={button} disabled={busy || !userId || !goal.subject || !goal.knowledgePoint} onClick={start}>开始智能练习</button>
    </div>}
    {session && <>
      <p>已答 {session.answeredCount}/{session.targetCount} 题 · 答对 {session.correctCount} 题</p>
      <ProgressBar current={Math.min(session.turn + 1, session.targetCount)} total={session.targetCount} answerStatuses={session.answerStatuses || []}/>
      {session.strategy && <div className="rounded-lg bg-indigo-50 p-3 text-sm">
        当前难度：{labels[session.strategy.difficulty]} · 初始难度：{labels[session.strategy.initialDifficulty]}<br/>
        掌握度：{session.strategy.mastery == null ? '暂无足够数据' : `${Math.round(session.strategy.mastery * 100)}%`}<br/>
        {session.goal.difficulty ? '本次练习使用固定难度' : strategyReasons[session.strategy.reasonCode]}
      </div>}
      {session.traceSummary?.some(t => t.mode === 'LEXICAL_FALLBACK') && <p role="status" className="text-sm text-amber-700">向量检索暂不可用，已使用关键词和题目结构筛选。</p>}
      {session.reasonCode && <p className="text-sm text-slate-600">{reasons[session.reasonCode] || '按本轮学习情况调整选题'}</p>}
      {session.status === 'COMPLETED' ? <div className="rounded-xl border p-5"><h3>练习已结束</h3><p>完成 {session.answeredCount} 题，正确率 {session.answeredCount ? Math.round(session.correctCount/session.answeredCount*100) : 0}%</p><button className={button} onClick={() => setSession(null)}>开始新练习</button></div> : <>
        {displayQuestion && <QuestionCard question={displayQuestion} selectedAnswer={answer} onSelectAnswer={setAnswer} isSubmitted={!!session.result} isCorrect={session.result?.correct}/>}
        {session.result && <div role="status" className="rounded-lg bg-slate-50 p-3"><strong>{session.result.correct ? '回答正确' : '回答错误'}</strong><p>正确答案：{session.result.correctAnswer} · 本题积分：{session.result.points}</p></div>}
        <div className="flex flex-wrap gap-3">
          {q && !session.result && <button className={button} disabled={busy || !answer?.selected} onClick={() => action(() => submitAdaptiveAnswer(session.sessionId, session.turn, { userAnswer: answer.selected, durationSeconds: Math.floor((Date.now()-started.current)/1000) }))}>提交答案</button>}
          {(!q || session.result) && session.answeredCount < session.targetCount && <button className={button} disabled={busy} onClick={() => action(() => nextAdaptiveQuestion(session.sessionId, session.turn + (session.result ? 1 : 0)))}>{session.status === 'GENERATING' ? '检查生成结果' : q ? '下一题' : '获取题目 / 重试'}</button>}
          <button className="rounded-lg border px-4 py-2" disabled={busy} onClick={() => action(() => completeAdaptiveSession(session.sessionId))}>结束练习</button>
        </div>
      </>}
      {session.traceSummary?.length > 0 && <details className="text-sm"><summary>本轮选题过程</summary><ul>{session.traceSummary.map((t,i) => <li key={i}>{t.node}：{t.status || t.mode || '完成'}{t.count != null ? ` · ${t.count} 个候选` : ''}</li>)}</ul></details>}
    </>}
    {busy && <p role="status">正在处理，请稍候…</p>}
  </section>;
}
