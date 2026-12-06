# 启动及验证

从项目根目录进入相应服务目录。使用 README 的 JDK 21、Maven、MySQL、Node 和 Python 环境。全量 Python 服务依赖以项目的 pyproject.toml 和 uv.lock 为准。Java 首次启动会执行 Flyway，请将联调的数据源明确指向隔离库。原有表上新增可空所有者列，无需修改旧题。

1. 在 Python 服务进程设置 M1_INTERNAL_TOKEN。Java 配置 m1.adaptive.enabled=true 和 m1.adaptive.internal-token，令牌与 Python 相同。Java 的 python.service.base-url 指向实际 Python 服务地址。默认开关关闭。
2. 配置现有生成 Provider，并设置 .env.m1.example 所列 Embedding 参数。内部令牌及模型密钥从进程环境或部署密钥管理器注入。缺少模型时仍可运行真实题库路径。
3. Python 服务的实际业务入口为 landppt.main:app。在 aitutor-backend-python 设置 PYTHONPATH=src 后运行 python -m uvicorn landppt.main:app --host 127.0.0.1 --port 8001。Java 在 aitutor-backend-java 执行 `mvn "-Dmaven.test.skip=true" package` 后用 `java -jar target/leapmind-tts-0.0.1-SNAPSHOT.jar` 启动。单独执行下文的回归脚本。前端在 aitutor-frontend 执行 npm install 和 npm run dev，将 JAVA_API_TARGET 指向 Java。进入首页「AI 做题」再选「AI 智能练习」。
4. 需要实际异步画像时，启用 m6.profile-engine.enabled、m6.profile-engine.projection-enabled 并配置 m6.profile-engine.base-url。学习事件先写库，投影完成后新会话才能使用可信掌握度。数据不足时按本轮作答调整。

本次验收使用 MySQL 13316 的 leapmind_m1_test、Java 18080、完整 Python 18001、Vite 15173。Java 隔离配置本机位于 D:/leapmind/runtime/application-m1.yml。禁用 Eureka client 时同时排除 org.springframework.cloud.netflix.eureka.server.EurekaServerAutoConfiguration。Python 使用隔离 SQLite 作为 DATABASE_URL，并将 MYSQL_HOST、MYSQL_PORT、MYSQL_USER、MYSQL_PASSWORD、MYSQL_DATABASE 指向隔离 MySQL。Python 依赖通过 uv sync --frozen 安装；需要 M1/M6 定向测试依赖时加 --extra test。

## 无云端密钥的模型复现

- 中文向量使用 [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5/tree/7999e1d3359715c523056ef9478215996d62a620)。固定该版本下载 config.json、tokenizer.json、tokenizer_config.json、special_tokens_map.json、vocab.txt、model.safetensors 到同一目录。权重 SHA-256 为 354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026，模型输出 512 维。设置 M1_BGE_DIRECTORY 指向该目录。使用现有 torch 和 transformers，推断仅加载本地文件。CPU 联调可设置 OMP_NUM_THREADS=4。
- 生成使用 [Qwen2.5-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9)，文件 qwen2.5-1.5b-instruct-q4_k_m.gguf，SHA-256 为 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e。使用 [llama.cpp b12977](https://github.com/ggml-org/llama.cpp/releases/tag/b12977) Windows Vulkan 版，验证压缩包 SHA-256 为 7eb25d19b6279242eadcd6bca45a1ffb2660b7de7fe074014ae6e2dc739c511f。
- 启动本机模型。替换模型路径及两个服务共享的本机令牌。使用相同的本机模型令牌配置 Python 的 OPENAI_API_KEY。保留原项目已配置 Provider 时，只需按第一节配置该 Provider。

~~~powershell
llama-server.exe -m <模型路径> --alias m1-qwen --host 127.0.0.1 --port 18991 --api-key <本机模型令牌> -c 4096 -ngl 99 -np 1
$env:DEFAULT_AI_PROVIDER='openai'
$env:OPENAI_BASE_URL='http://127.0.0.1:18991/v1'
$env:OPENAI_MODEL='m1-qwen'
~~~

在线索引在首次需要检索时基于当前 Java 公共题库构建，默认存于 .m1-index/live。设置 M1_INDEX_PATH 可指定预建索引；在线来源 ID 格式为 question:数据库ID，文本为题干加换行和「解析：」加解析。离线种子仅用于复现实验，来源 ID 属于另一命名空间。在 Python 目录执行下列命令。已有文件时用 rebuild 取代 build。需要向量索引时配置真实模型，移除 --lexical 并指定 --index .m1-index/vector.npz。执行 python scripts/evaluate_m1_retrieval.py --vector 重现向量报告。

~~~powershell
$env:PYTHONPATH='src'
python scripts/export_m1_seed_sources.py .m1-index/sources.json
python -m landppt.adaptive_practice.index_cli build --sources .m1-index/sources.json --lexical
python -m landppt.adaptive_practice.index_cli inspect
python scripts/evaluate_m1_retrieval.py
python -m pytest tests/test_adaptive_practice.py tests/test_adaptive_retrieval_generation.py tests/test_adaptive_graph.py tests/m6 -q
~~~

在 docs/m1-v2 运行 verify_live.py 验证真实 HTTP，verify_profile.py 验证普通答题与异步画像，compare_bank.py 对照题库，后者需要 PYTHONPATH 指向 Python 的 src。这些脚本仅面向上述隔离服务，会创建测试账号。compare_bank.py --vector 复现向量对照。verify_generated.py 使用本地测试 MySQL 验证真实生成、判题、难度和错题重做。Windows 下通过 M1_TEST_MYSQL 指定 mysql.exe 路径。画像实测使用默认 30 秒投影间隔，让同一测试学生的历史进入同一批次。verify_ui.cjs 通过 Playwright 和 Edge 操作真实页面，M1_PLAYWRIGHT 可指定已安装的 playwright-core 模块位置，执行 node verify_ui.cjs。配置了真实模型时在进程设置 M1_VERIFY_GENERATION=1，即可验证生成题并截图。Java 的 test-m1-baseline.ps1 临时排除基线已有的 PPT 测试编译错误。前端锁文件缺少依赖时，可用 npm install --package-lock=false --ignore-scripts 安装，再执行 npm run build。

关闭 m1.adaptive.enabled 并重启 Java 即可停止创建和操作智能会话。回退代码时保留 V28 的 Flyway 记录、私有题和会话，避免旧版本公共题库查询读取已生成私有行。需要回退时保留所有者过滤补丁或先隔离私有题数据；数据库处理须经维护者评审。
