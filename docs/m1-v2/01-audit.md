# M1 V2 S0 源码审计（2026-12-02）

本文保留 S0 的当时记录。S1–S6 进度、已修复的基线问题和真实模型联调结果见 progress.md 与 04-test-report.md。

## 基线与覆盖范围

- 初始 `D:/leapmind` 仅有需求规范，不是 Git 仓库。经用户确认使用远程基线。
- 仓库工作目录：`D:/leapmind/source`；远程 `yangrui912/leapmind`。
- 基线 `integration/full`：`7003c8ce36dfa7c5b1caae3dcc8fcaf9762d39b7`。
- 开发分支 `feat/m1-adaptive-practice`；检出后 `git status --short --branch` 干净。
- 网络多次超时后通过浅克隆、部分对象下载成功。稀疏检出 Java、Python、docs、前端 src/tests 及根配置；其他模块媒体资产未下载，不是删除。GitHub 树共 1573 项，无截断。唯一 AGENTS.md 位于不在本次范围的 ai-image-to-3d。
- 已完整阅读用户需求规范；本报告依据当前源码而非历史通知。审计覆盖 M1 页面、API 封装、会话工具、控制器、实体、判题/记录/错题/积分入口、M6 查询/事件/投影、Python 入口/Provider/内部路由、迁移、相关测试。并非已完成全仓逐行安全审计或真实运行验收。

## 实际调用链与契约

1. `PracticePage.jsx` → `practiceService.generateSession()` → `GET /api/practice/questions`，一次取最多 100 题，由前端组题，sessionId 为浏览器生成值；恢复保存在 localStorage，而非服务器会话表。
2. 题目实体 `PracticeQuestion`：Long id、subject、gradeLevel、questionType、content、optionA-D、correctAnswer、analysis、chapter、knowledgePoint、difficulty、track、lessonId、status。题型 SINGLE_CHOICE/MULTIPLE_CHOICE/FILL_BLANK/SHORT_ANSWER；难度 BASIC/ADVANCED/HARD。
3. `POST /api/practice/submit`：JWT 过滤器设置 request.userId；控制器读取 Long 身份并校验 sessionId。`SubmitAnswerRequest` 无稳定请求 ID，无会话题目所有权字段。
4. `PracticeServiceImpl.submitAnswer()` 在事务中查启用题、判题、写 practice_answer_records、同步 practice_mistakes、计算积分和每日奖励、更新统计/Redis 榜单、采集 EXERCISE_SUBMITTED；返回答案、记录、旧模式下一题、dashboard。
5. 控制器随后尽力回写 M3，并用答题记录 ID 构造 `answer_question`。`WrongQuestionEventPublisher` 在事务提交后发送 `wrong_question_changed`。`finish_practice` 由 `/sessions/complete` 接收浏览器统计并按用户/会话生成稳定事件 ID。
6. EXERCISE_SUBMITTED 不在旧采集服务的标准画像事件映射内，不会自动再桥接成 answer_question。智能模式应保留 M1 后端为唯一生产者。
7. M6 实际入口在 `M6ContextController`：GET `/api/user-profile/{userId}`、`/knowledge-status?kpId=...`，通过 `UserProfileQueryService` 和 `ProfileActorResolver.authorizeSelf` 验证本人。summary 当前不接受 practice 场景，不能按建议接口名称猜用。
8. M1 kpId 由 `PracticeKnowledgePointIds.from(subject, knowledgePoint)` 的稳定 UUID 正整数得到，并非 M3 knowledge_points 自增 ID。必须沿用此函数查询 M1 的画像证据；名称联表可能为空，不应重新映射为同名 M3 ID。
9. M6 masteryScore/confidence 为 0—1；存在 NOT_READY、EMPTY、INSUFFICIENT_EVIDENCE。投影调度器需开启配置，默认间隔 30000ms，采用 CAS，不能要求答题后立即读到新画像。

## 已证实的预存风险

| 位置 | 证据与影响 | 本次处理边界 |
|---|---|---|
| PracticeServiceImpl.java:276 | 最后兜底只过滤 ENABLED，丢失科目、知识点、年级等条件 | 新模式严禁调用此兜底；必要共享修复需回归 |
| PracticeServiceImpl.java:1339 | `toQuestionMap(false)` 仍无条件返回 analysis | 智能题必须使用明确学生 DTO；原 next 也存在解析泄漏风险 |
| PracticeServiceImpl.java:140/153 | 列表/详情返回答案；前端 generateSession 使用含答案题目 | 私有题必须隔离于这些路径，不能仅隐藏 UI |
| submitAnswer:292 | 每次提交均插入新记录，attempt 是计数加一，未见业务请求唯一键 | 新会话提交需数据库幂等，事件幂等不能代替计分幂等 |
| V10/V11 + PracticeQuestion | 无私有题所有者、无练习会话表；记录/错题外键指向 practice_questions | 不能直接插入生成题后当公共题使用 |
| Python auth/middleware.py | `/api/internal/` 被认证中间件放行 | 新内部路由需要独立最小服务间鉴权 |
| Python OpenAIProvider | 内部重试可持续数分钟 | 新 Agent 必须外围总超时/预算约束，不改其他模块全局策略 |

## 数据、依赖与环境

- Spring Boot 3.1.5、Java 源码目标 17、MyBatis-Plus 3.5.4、MySQL 驱动 8.0.33；React 19/Vite 7；FastAPI；uv.lock 中 LangGraph 0.4.9（项目声明 >=0.2.0）。没有盲目升级依赖文件。
- `run.py` 默认 `PORT=8001`、`landppt.main:app`；Java PythonApiClient 默认 8001；根 README 的 8000 已过时。实际部署覆盖配置尚未联调。
- V10 自带 12 道题，V11 追加 3 道，V14 扩充多学科题库（静态 SQL，不等于当前数据库数量）。M1 有真实“导数定义”“导数计算”等种子；M3 有勾股知识点不等于 M1 有勾股题。首批建议导数相关知识点，最终以隔离库受控查询结果决定。
- 题库来源为仓库种子及现有导入；没有教材来源证明，不得标成教材库。尚未确认业务库实际题数、授权导入资料和真实向量检索样本。
- 迁移最新 V27，下一版本候选 V28，实施前再核对。未对运行中的 MySQL80 执行迁移或修改业务数据。
- 本机 Node 24.14.0、Python 3.11.9、Maven 3.9.15（使用 JDK21）；系统 java 命令为25，两者不同。
- 用户明确表示暂时没有模型配置；真实生成/Embedding 联调 BLOCKED。未发现可直接复用的 ai 包 Embedding Provider，需 S2 核实可用方案。

## 测试基线

- Python：独立 `.venv` 安装测试必要依赖，`PYTHONPATH=src .venv/Scripts/python.exe -m pytest tests/m6 -q`：227 passed，1 warning；不代表真实 AI/数据库验证。
- Java：执行选定 M1 六类测试的 Maven test 命令，testCompile 失败。预存 `PPTSlidesServiceImplTest.java:65,66,68` 引用当前 VO 不存在的 getSlideIndex/getSlideId/getContentType。测试尚未执行，不改其他成员 PPT 代码掩盖基线问题。
- 前端：`npm ci --ignore-scripts --no-audit --no-fund` 失败，锁文件缺 `@floating-ui/dom@1.8.0`；尝试不写锁文件的依赖安装以继续测试。
- 所有实际命令/阶段状态在 progress.md 继续更新。业务服务尚未启动，未产生真实运行截图。

## 最小变更设计（未实施，不代表完成）

- S1：Python 独立纯算法，题目指纹/保守结构识别/可选真实向量余弦、多样性排序、严格难度策略；未知结构不假装识别成功。
- S2：公开题库受控导出，本地 NumPy/JSON 持久索引及 CLI；真实来源→现有 Provider；单选题受控数学结构确定性校验；无凭据不标验收通过。
- S3：沿用 LangGraph 0.4.9，实际 StateGraph、两次生成上限、总预算、内部鉴权及真实 trace。
- S4：小型 adaptive controller/service/client；新增会话/轮次持久化。优先在原题表新增 owner/session 关系以保留外键和现有判题链路，但必须审查所有题目查询/导出/提交路径并统一隔离；若无法保证，采用私有存储薄适配，不能独立建设积分系统。最终方案在实施前落定。
- 前端只在 PracticePage 增加模式，复用 QuestionCard 等组件，智能模式改服务端 next/submit/restore，客户端不缓存标准答案。
- S5/S6：隔离 MySQL 验证迁移、权限、幂等、旧模式回归，真实生成闭环、对照实验与截图。工作量受完整环境和模型配置约束，不承诺本次静态审计即可交付。
