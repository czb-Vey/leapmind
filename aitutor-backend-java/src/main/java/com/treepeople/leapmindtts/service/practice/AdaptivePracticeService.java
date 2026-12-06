package com.treepeople.leapmindtts.service.practice;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.treepeople.leapmindtts.controller.PracticeController;
import com.treepeople.leapmindtts.mapper.PracticeQuestionMapper;
import com.treepeople.leapmindtts.pojo.entity.PracticeQuestion;
import com.treepeople.leapmindtts.service.PracticeService;
import com.treepeople.leapmindtts.service.profile.UserProfileQueryService;
import com.treepeople.leapmindtts.util.PracticeKnowledgePointIds;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.util.*;

/** Database row lock owns each transition; AI HTTP calls never hold a transaction. */
@Service
public class AdaptivePracticeService {
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final TransactionTemplate tx;
    private final PracticeQuestionMapper questions;
    private final PracticeService practice;
    private final UserProfileQueryService profiles;
    private final PracticeController bridge;
    private final HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(3)).build();
    @Value("${m1.adaptive.enabled:false}") private boolean enabled;
    @Value("${m1.adaptive.internal-token:}") private String token;
    @Value("${python.service.base-url:http://localhost:8001}") private String pythonUrl;

    public AdaptivePracticeService(JdbcTemplate db, ObjectMapper json, PlatformTransactionManager manager,
            PracticeQuestionMapper questions, PracticeService practice, UserProfileQueryService profiles, PracticeController bridge) {
        this.db=db; this.json=json; this.tx=new TransactionTemplate(manager); this.questions=questions;
        this.practice=practice; this.profiles=profiles; this.bridge=bridge;
    }
    private void enabled() { if (!enabled) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "智能练习尚未开启"); }
    private ResponseStatusException invalid(String message) { return new ResponseStatusException(HttpStatus.CONFLICT, message); }
    private ObjectNode parse(String value) { try { return (ObjectNode)json.readTree(value); } catch(Exception e) { throw new IllegalStateException("Invalid persisted session", e); } }
    private String encode(Object value) { try { return json.writeValueAsString(value); } catch(Exception e) { throw new IllegalStateException(e); } }
    private ObjectNode read(long user, String id, boolean lock) {
        var rows=db.queryForList("SELECT state_json FROM practice_adaptive_sessions WHERE id=? AND user_id=?"+(lock?" FOR UPDATE":""), String.class, id,user);
        if(rows.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "练习不存在");
        return parse(rows.get(0));
    }
    private void save(long user, String id, ObjectNode state) { db.update("UPDATE practice_adaptive_sessions SET state_json=? WHERE id=? AND user_id=?",encode(state),id,user); }
    private int turn(JsonNode state) { return state.path("turn").asInt(); }

    public ObjectNode create(long user, JsonNode input) {
        enabled();
        ObjectNode goal=json.createObjectNode();
        for(String field:List.of("subject","gradeLevel","knowledgePoint")) {
            String value=input.path(field).asText("").trim();
            if(value.isEmpty() || value.length()>120) throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"请填写科目、年级和知识点");
            goal.put(field,value);
        }
        String difficulty=input.path("initialDifficulty").asText("BASIC");
        if(!Set.of("BASIC","ADVANCED","HARD").contains(difficulty)) throw invalid("难度无效");
        if (input.path("fixedDifficulty").asBoolean(false)) goal.put("difficulty",difficulty);
        List<String> levels=List.of("BASIC","ADVANCED","HARD");
        int lo=levels.indexOf(input.path("minDifficulty").asText("BASIC"));
        int hi=levels.indexOf(input.path("maxDifficulty").asText("HARD"));
        if(lo<0 || hi<lo || levels.indexOf(difficulty)<lo || levels.indexOf(difficulty)>hi)
            throw invalid("起始难度须在所选范围内");
        goal.put("minDifficulty",levels.get(lo)); goal.put("maxDifficulty",levels.get(hi));
        goal.put("initialDifficulty",difficulty); goal.put("questionType","SINGLE_CHOICE");
        int count=input.path("questionCount").asInt(5);
        if(count<1 || count>10) throw invalid("题量应为1—10");
        String id=UUID.randomUUID().toString();
        ObjectNode state=json.createObjectNode(); state.put("sessionId",id); state.set("goal",goal);
        state.put("targetCount",count); state.put("turn",0); state.put("status","IN_PROGRESS");
        state.putArray("history"); state.putArray("recentResults"); state.put("startedAt",System.currentTimeMillis());
        db.update("INSERT INTO practice_adaptive_sessions(id,user_id,state_json) VALUES(?,?,?)",id,user,encode(state));
        return view(state);
    }
    public ObjectNode get(long user,String id) { enabled(); return view(read(user,id,false)); }

    public ObjectNode next(long user,String id,int requestedTurn,HttpServletRequest servlet) {
        enabled();
        String claim=UUID.randomUUID().toString();
        ObjectNode state=tx.execute(status -> {
            ObjectNode s=read(user,id,true);
            if("COMPLETED".equals(s.path("status").asText())) return s;
            if(turn(s)==requestedTurn && s.has("question")) return s;
            if("GENERATING".equals(s.path("status").asText()) && s.path("leaseUntil").asLong()>System.currentTimeMillis()) return s;
            int expected=s.has("question")?turn(s)+1:turn(s);
            if(requestedTurn!=expected || (s.has("question")&&!s.has("result"))) throw invalid("当前题尚未提交或轮次已变化");
            if(requestedTurn>=s.path("targetCount").asInt()) throw invalid("已达到目标题量，请结束练习");
            if(s.has("question")) { s.withArray("history").add(s.get("question")); s.remove(List.of("question","result")); }
            s.put("turn",requestedTurn); s.put("status","GENERATING"); s.put("claim",claim); s.put("leaseUntil",System.currentTimeMillis()+40000);
            save(user,id,s); return s;
        });
        if(!claim.equals(state.path("claim").asText())) return view(state);
        ObjectNode request=json.createObjectNode(); request.put("sessionId",id); request.set("goal",state.get("goal"));
        request.set("history",state.get("history").deepCopy()); request.set("recentResults",state.get("recentResults"));
        if(state.has("strategy")) request.set("strategy",state.get("strategy"));
        var pool=questions.selectList(new QueryWrapper<PracticeQuestion>().isNull("owner_user_id").eq("status","ENABLED")
                .eq("subject",state.path("goal").path("subject").asText()).eq("grade_level",state.path("goal").path("gradeLevel").asText())
                .eq("knowledge_point",state.path("goal").path("knowledgePoint").asText()).eq("question_type","SINGLE_CHOICE").orderByAsc("id").last("LIMIT 100"));
        var candidates=request.putArray("candidates"); pool.forEach(q -> candidates.add(question(q)));
        // History comes only from this authenticated learner, same goal and last 30 days.
        var recent=db.queryForList("SELECT q.id FROM practice_answer_records r JOIN practice_questions q ON q.id=r.question_id WHERE r.user_id=? AND r.answered_at>=? AND q.subject=? AND q.knowledge_point=? GROUP BY q.id ORDER BY MAX(r.answered_at) DESC LIMIT 30",
                user,java.sql.Timestamp.from(java.time.Instant.now().minus(Duration.ofDays(30))),state.path("goal").path("subject").asText(),state.path("goal").path("knowledgePoint").asText());
        for(var row:recent) {
            PracticeQuestion q=questions.selectById(((Number)row.get("id")).longValue());
            if(q!=null && (q.getOwnerUserId()==null || q.getOwnerUserId().equals(user))) request.withArray("history").add(question(q));
        }
        try {
            long kp=PracticeKnowledgePointIds.from(state.path("goal").path("subject").asText(),state.path("goal").path("knowledgePoint").asText());
            var profile=profiles.knowledge(user,List.of(kp),servlet);
            if(!profile.knowledge().isEmpty()) {
                ObjectNode snapshot=json.valueToTree(profile.knowledge().get(0));
                if("AVAILABLE".equals(snapshot.path("status").asText())) snapshot.put("status","READY");
                request.set("profileSnapshot",snapshot);
            }
        } catch(RuntimeException ignored) { request.set("profileSnapshot",json.createObjectNode()); }
        ObjectNode outcome;
        try {
            if(token.isBlank()) throw new IllegalStateException("Internal token not configured");
            var response=http.send(HttpRequest.newBuilder(URI.create(pythonUrl+"/api/internal/ai/adaptive/next"))
                    .timeout(Duration.ofSeconds(30)).header("Content-Type","application/json").header("X-M1-Internal-Token",token)
                    .POST(HttpRequest.BodyPublishers.ofString(encode(request))).build(),HttpResponse.BodyHandlers.ofString());
            if(response.statusCode()!=200 || response.body().length()>200000) throw new IllegalStateException("AI response unavailable");
            outcome=parse(response.body());
        } catch(Exception e) {
            if(e instanceof InterruptedException) Thread.currentThread().interrupt();
            outcome=json.createObjectNode().put("status","NO_ELIGIBLE_QUESTION").put("reasonCode","AI_SERVICE_UNAVAILABLE").put("degraded",true);
            outcome.putArray("traceSummary").addObject().put("node","java_fallback").put("status","AI_SERVICE_UNAVAILABLE");
            // Without the diversity service only a learner with no relevant history can safely start anew.
            if(request.path("history").isEmpty()) {
                for(PracticeQuestion candidate:pool) {
                    if(!state.path("goal").path("initialDifficulty").asText().equals(candidate.getDifficulty())) continue;
                    ObjectNode q=question(candidate);
                    Set<String> options=new HashSet<>();
                    q.path("options").forEach(o -> options.add(o.asText("").trim()));
                    if(!q.path("correctAnswer").asText("").matches("[A-D]") || q.path("content").asText("").isBlank()
                            || options.size()!=4 || options.contains("")) continue;
                    outcome.set("question",q); outcome.put("status","READY"); outcome.put("reasonCode","LOCAL_BANK_FALLBACK");
                    break;
                }
            }
        }
        ObjectNode result=outcome;
        return tx.execute(status -> {
            ObjectNode s=read(user,id,true);
            if(!claim.equals(s.path("claim").asText()) || "COMPLETED".equals(s.path("status").asText())) return view(s);
            s.remove(List.of("claim","leaseUntil"));
            for(String field:List.of("strategy","traceSummary","reasonCode","degraded")) if(result.hasNonNull(field)) s.set(field,result.get(field));
            JsonNode chosen=result.get("question");
            if(chosen!=null && !chosen.isNull()) {
                List<String> levels=List.of("BASIC","ADVANCED","HARD");
                int level=levels.indexOf(chosen.path("difficulty").asText());
                if(level<levels.indexOf(s.path("goal").path("minDifficulty").asText("BASIC")) ||
                        level>levels.indexOf(s.path("goal").path("maxDifficulty").asText("HARD"))) throw invalid("题目超出难度范围");
                PracticeQuestion selected;
                if(chosen.has("id")) {
                    long qid=chosen.path("id").asLong();
                    if(pool.stream().noneMatch(q -> q.getId()==qid)) throw invalid("AI返回了候选池之外的题目");
                    selected=questions.selectById(qid);
                    if((s.path("goal").has("difficulty") && !s.path("goal").path("difficulty").asText().equals(chosen.path("difficulty").asText())) || !matchesPublicScope(selected,s.get("goal")) || !question(selected).equals(question(pool.stream().filter(p -> p.getId()==qid).findFirst().orElseThrow()))) throw invalid("题目已失效");
                } else selected=persistGenerated(user,chosen,s.get("goal"),pool);
                ObjectNode q=question(selected);
                for(String field:List.of("generationTemplate","abilityTag","sourceIds")) if(chosen.has(field)) q.set(field,chosen.get(field));
                s.set("question",q); s.put("status","READY");
            } else s.put("status","NO_ELIGIBLE_QUESTION");
            save(user,id,s); return view(s);
        });
    }

    private boolean matchesPublicScope(PracticeQuestion p, JsonNode goal) {
        return p != null && p.getOwnerUserId() == null && "ENABLED".equals(p.getStatus())
                && "SINGLE_CHOICE".equals(p.getQuestionType())
                && goal.path("subject").asText().equals(p.getSubject())
                && goal.path("gradeLevel").asText().equals(p.getGradeLevel())
                && goal.path("knowledgePoint").asText().equals(p.getKnowledgePoint());
    }

    private PracticeQuestion persistGenerated(long user,JsonNode q,JsonNode goal,List<PracticeQuestion> pool) {
        if(!"DETERMINISTIC_POWER_DERIVATIVE_V1".equals(q.path("validation").asText())) throw invalid("生成题未验证");
        for(String field:List.of("subject","gradeLevel","knowledgePoint")) if(!goal.path(field).equals(q.path(field))) throw invalid("生成题超出范围");
        if(!"SINGLE_CHOICE".equals(q.path("questionType").asText()) || !Set.of("BASIC","ADVANCED","HARD").contains(q.path("difficulty").asText())) throw invalid("生成题类型无效");
        if(goal.has("difficulty") && !goal.get("difficulty").equals(q.get("difficulty"))) throw invalid("生成题难度不匹配");
        if(!q.path("sourceIds").isArray() || q.path("sourceIds").isEmpty()) throw invalid("生成题缺少来源");
        for(JsonNode source:q.path("sourceIds")) {
            PracticeQuestion original = pool.stream().filter(p -> ("question:"+p.getId()).equals(source.asText())).findFirst().orElseThrow(() -> invalid("生成题来源无效"));
            PracticeQuestion current = questions.selectById(original.getId());
            if (!matchesPublicScope(current,goal) || !question(current).equals(question(original))) throw invalid("生成题来源已失效");
        }
        if(!q.path("correctAnswer").asText().matches("[A-D]") || q.path("content").asText().isBlank() || q.path("content").asText().length()>4000) throw invalid("生成题格式无效");
        Set<String> options=new HashSet<>();
        for(String letter:List.of("A","B","C","D")) { String option=q.path("options").path(letter).asText(); if(option.isBlank()||option.length()>500) throw invalid("选项无效"); options.add(option); }
        if(options.size()!=4) throw invalid("选项重复");
        PracticeQuestion p=new PracticeQuestion(); p.setOwnerUserId(user); p.setSubject(q.path("subject").asText()); p.setGradeLevel(q.path("gradeLevel").asText());
        p.setKnowledgePoint(q.path("knowledgePoint").asText()); p.setChapter(p.getKnowledgePoint()); p.setTrack(p.getSubject()); p.setQuestionType("SINGLE_CHOICE");
        p.setDifficulty(q.path("difficulty").asText()); p.setTitle("AI智能练习"); p.setContent(q.path("content").asText()); p.setStatus("ENABLED");
        p.setOptionA(q.path("options").path("A").asText()); p.setOptionB(q.path("options").path("B").asText()); p.setOptionC(q.path("options").path("C").asText()); p.setOptionD(q.path("options").path("D").asText());
        p.setCorrectAnswer(q.path("correctAnswer").asText()); p.setAnalysis(q.path("analysis").asText()); questions.insert(p); return p;
    }

    public ObjectNode submit(long user,String id,int requestedTurn,PracticeController.SubmitAnswerRequest body,HttpServletRequest servlet) {
        enabled();
        return tx.execute(status -> {
            ObjectNode s=read(user,id,true);
            if(turn(s)!=requestedTurn || !s.has("question")) throw invalid("轮次无效");
            if(s.has("result")) return view(s);
            if("COMPLETED".equals(s.path("status").asText())) throw invalid("练习已结束");
            if(body.getUserAnswer()==null || !body.getUserAnswer().matches("[A-D]")) throw invalid("请选择一个有效选项");
            body.setQuestionId(s.path("question").path("id").asLong()); body.setSessionId(id); body.setMode("FREE_PRACTICE");
            Map<String,Object> result=practice.submitAdaptiveAnswer(user,body);
            JsonNode record=json.valueToTree(result.get("record"));
            ObjectNode feedback=json.createObjectNode().put("correct",Boolean.TRUE.equals(result.get("correct"))).put("points",((Number)result.get("points")).intValue());
            feedback.put("correctAnswer",s.path("question").path("correctAnswer").asText()); feedback.put("analysis",s.path("question").path("analysis").asText());
            s.set("result",feedback); s.withArray("recentResults").addObject().put("recordId",record.path("id").asLong()).put("correct",Boolean.TRUE.equals(result.get("correct")));
            s.put("status","IN_PROGRESS"); save(user,id,s);
            // Existing event producers remain the sole owners; failures stay best-effort as in M1.
            org.springframework.transaction.support.TransactionSynchronizationManager.registerSynchronization(new org.springframework.transaction.support.TransactionSynchronization() {
                @Override public void afterCommit() { bridge.recordSubmission(user,body,result,servlet); }
            });
            return view(s);
        });
    }
    public ObjectNode complete(long user,String id,HttpServletRequest servlet) {
        enabled();
        return tx.execute(status -> {
            ObjectNode s=read(user,id,true);
            if("COMPLETED".equals(s.path("status").asText())) return view(s);
            int count=s.withArray("recentResults").size(), correct=0;
            for(JsonNode r:s.withArray("recentResults")) if(r.path("correct").asBoolean()) correct++;
            if(count>0) {
                var body=new PracticeController.CompleteSessionRequest(); body.setSessionId(id); body.setQuestionCount(count); body.setCorrectCount(correct);
                body.setDurationSeconds((int)Math.min(86400,Math.max(0,(System.currentTimeMillis()-s.path("startedAt").asLong())/1000)));
                bridge.completeSession(servlet,body);
            }
            s.put("status","COMPLETED"); s.remove(List.of("claim","leaseUntil")); save(user,id,s); return view(s);
        });
    }
    private ObjectNode question(PracticeQuestion q) {
        ObjectNode n=json.createObjectNode(); n.put("id",q.getId()); n.put("subject",q.getSubject()); n.put("gradeLevel",q.getGradeLevel()); n.put("knowledgePoint",q.getKnowledgePoint());
        n.put("questionType",q.getQuestionType()); n.put("difficulty",q.getDifficulty()); n.put("content",q.getContent()); n.put("status",q.getStatus());
        n.put("analysis",q.getAnalysis()); n.put("correctAnswer",q.getCorrectAnswer());
        n.putObject("options").put("A",q.getOptionA()).put("B",q.getOptionB()).put("C",q.getOptionC()).put("D",q.getOptionD());
        return n;
    }
    private ObjectNode view(ObjectNode s) {
        ObjectNode out=json.createObjectNode();
        for(String field:List.of("sessionId","goal","turn","targetCount","status","result","reasonCode","degraded","traceSummary")) if(s.has(field)) out.set(field,s.get(field));
        if(s.has("strategy")) {
            ObjectNode strategy=((ObjectNode)s.get("strategy")).deepCopy(); strategy.remove("processedRecordIds"); out.set("strategy",strategy);
        }
        if(s.has("question")) {
            ObjectNode q=((ObjectNode)s.get("question")).deepCopy();
            q.remove(List.of("correctAnswer","analysis","sourceIds","validation","generationTemplate"));
            // Existing bank details include solutions; the student UI needs only a stable turn reference.
            q.put("id", s.path("sessionId").asText() + ":" + turn(s));
            out.set("question",q);
        }
        int count=s.withArray("recentResults").size(),correct=0;
        for(JsonNode r:s.withArray("recentResults")) if(r.path("correct").asBoolean()) correct++;
        var statuses = out.putArray("answerStatuses");
        for (JsonNode r : s.withArray("recentResults")) statuses.add(r.path("correct").asBoolean() ? "correct" : "wrong");
        while (statuses.size() < s.path("targetCount").asInt()) statuses.addNull();
        out.put("answeredCount",count); out.put("correctCount",correct); return out;
    }
}
