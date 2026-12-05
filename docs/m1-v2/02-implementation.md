# M1 V2 实现与评审范围

基线为 integration/full 的 7003c8ce36dfa7c5b1caae3dcc8fcaf9762d39b7。功能位于 feat/m1-adaptive-practice。

学生从原做题页切换到 AI 智能练习。浏览器通过 Java 登录会话选择科目、年级、知识点、题量和起始或固定难度。浏览器只缓存当前用户的会话标识。Java 从 MySQL 恢复题目、轮次、反馈及难度状态。

Java 在 /api/practice/adaptive/sessions 创建会话，GET /{id} 恢复，POST /{id}/next?turn=N 选题，POST /{id}/submit?turn=N 提交，POST /{id}/complete 结束。V28 在 practice_questions 增加可空 owner_user_id，在 practice_adaptive_sessions 保存会话。每次状态转换按用户和会话加行锁，生成期间释放事务，40 秒租期及请求标识阻止超时结果覆盖新轮次。生成题只对本人开放，普通题库和 M2 搜题过滤私有行。Java 在发题前复核候选与来源，在服务端从会话读取提交对象。答题沿用 M1 原有判分、错题、积分和 M6 事件生产者。答题前返回轮次引用，答案和解析仅在提交后返回。

Python 在现有 FastAPI 服务注册内部接口 /api/internal/ai/adaptive/next，校验 X-M1-Internal-Token。LangGraph 先读取 Java 提供的 M6 快照和最近提交，再按硬约束筛选题库。规范化指纹拒绝完全相同的题，结构识别覆盖有限的直角三角形、极限和幂函数导数表达。能力标签由题干线索推断，未知保留 UNKNOWN。配置 Embedding 后用同模型向量比较候选和相关历史。故障或缺配置时使用结构与关键词，并在轨迹标记 LEXICAL_FALLBACK。

题库耗尽时检索当前授权的公开题干和解析，最多五条。共享索引存储为 NPZ，加载禁用 pickle，并以内容哈希排除失效资料。默认按公开候选池内容版本缓存。LLM 通过现有 Provider 生成大学数学导数单选题参数，模型选择模板、整数、答案位置和干扰项间隔，服务端按三个已支持模板计算选项并验证唯一答案，拒绝重复模板、无效来源及错误选项。最多尝试两次，图调用总超时 28 秒。学生只看到阶段摘要，来源 ID 保存在 Java 会话中。

M6 可信掌握度、置信度和证据数决定起始难度。连续两次有效同向结果调整一级，记录 ID 防止重复调整。固定难度覆盖升降。针对联调发现的契约错误，M6 的 HTTP 序列化器按 Python 要求发送带时区的时间字符串并省略空字段。

建议 PR 标题为「M1 新增按学情选题、题目去重与可恢复的智能练习」。评审重点为 V28、Java 会话和判题边界、Python Agent、现有做题页入口及证据。本地 Qwen 与 BGE 的实测范围及限制见测试报告，提交前复核远程集成分支的迁移编号。


| 变更位置 | 评审内容 |
|---|---|
| Java adaptive controller / service | 新会话端点、所有者鉴权和轮次认领，接收并复核 Agent 结果 |
| V28、PracticeQuestion、PracticeServiceImpl、PracticeController | 私有题标记、复用判题与学习事件、旧题库和错题重做兼容 |
| Java QuestionMapper、M6 严格 JSON codec | M2 公共题库隔离、既有画像 HTTP 契约修正 |
| Python adaptive_practice / main.py | 注册 LangGraph、去同质化、BGE 或 HTTP 向量、NPZ 缓存、生成校验 |
| React PracticePage、AdaptivePractice 和请求封装 | 模式入口、策略解释、会话恢复、即时反馈，开发日志不输出请求头和请求体 |
| 定向测试及 docs/m1-v2 | Python 和 Java 测试、真实 API / UI 脚本、隔离环境报告和截图 |
