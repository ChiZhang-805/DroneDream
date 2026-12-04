# DroneDream 架构、资产与运行规范

更新日期：2026-12-04。

本文合并旧的存储说明、地图与资产交接、运行环境说明和已经稳定的架构结论。它说明当前应遵守的系统边界，不代表所有列出的能力都已完成验收。用户要求和界面细节的最新记录仍以 `DroneDream/docs/product/PROJECT_MEMORY.md` 为准。

## 1. 系统目标与执行链

DroneDream 把用户的模糊自然语言任务转化为可确认、可执行、可中途调整并能形成证据的无人机任务。正常执行链为：

1. 从当前桌面版本的 Chatbot 接收自然语言。
2. 结合会话、当前地图、当前机型和账户状态理解目标。
3. 查询地图中的建筑、用途、入口、交接点和导航网络；缺少真正必要的信息时才自然追问。
4. 由模型生成任务阶段，并从当前实际注册的规划工具目录按地图、机型、风险和时限选择一至四种算法；确定性规划器只执行模型选中的算法并生成三维候选路径。
5. 对车辆包络、建筑占地、净空、定位、碰撞和执行权限做一次职责明确的校验。
6. 用户确认后，由 PX4、Gazebo、Runtime 服务和 Agent Core 执行；模型在规定的任务尺度持续参与。
7. 保存模型判断、路径、遥测、碰撞、载荷动作、完成状态和落地证据。

模型负责语义理解、任务状态、工具选择、阶段规划和重规划。高频姿态稳定、电机控制、硬碰撞边界和紧急处置由确定性组件负责。不得用一次关键词匹配或预写路线冒充模型参与，也不得为假设性异常堆叠重复关卡。

路线工具目录必须区分搜索算法与目标配置。当前算法至少包括 Dijkstra、A*、Weighted A*、双向 Dijkstra、3D A* 和 3D Theta*；最短距离、净空优先、能耗代理和稳定优先属于目标或代价配置。模型只能选择本次地图、机型和冻结插件快照中实际装配的工具；初始规划和运行中重规划均按模型给出的选择及顺序执行，宿主不得静默换成默认算法。模型选择不授予飞控或安全权限，所有候选仍须经过确定性净空、碰撞、轨迹和执行门控。

可选工具路由向模型提供全部已安装且具备当前调用权限的工具目录，包括用途、参数来源及输入输出 schema。每轮执行后，实际输出和参数错误返回下一轮，让模型补齐依赖查询或修正参数；已完成调用不重复执行。结果同时交给任务拆解与语义路线规划，不能只记入执行记录而遗漏模型输入。参数优化则向模型提供当前可用优化器及适用条件，模型分配候选生成工具，比较实际候选，再由 Runtime 仿真评分，结果反馈后续代次；候选假设不等于已验证的改进。

## 2. 代码与组件边界

| 区域 | 职责 |
| --- | --- |
| `Agent-Core` | 自然语言任务、地图语义、规划、安全仲裁、仿真执行适配和证据链。此目录本身就是正式核心仓库，开始工作前检查 Git 状态。 |
| `DroneDream` | 五个桌面版本共用的前端、桌面宿主、后端服务及项目记忆。 |
| `Build` | 构建输出、发布暂存、正式插件和模型包；不是源码事实源。 |
| `TestRuns` | 跨工作树验收证据和复验收据。每次真实运行使用新目录，禁止覆盖失败证据。 |
| `Q:\DroneDream\Runtime` | 应用管理的 DroneDreamRuntime WSL/VHDX。不是源码树，只能通过产品的 Runtime installer/manager 修改。 |
| `Q:\DroneDream\Downloads` | Runtime 可续传下载缓存，必须与 Runtime 导入目录分开。 |

五个桌面版本为 Universal、SIM、LAB、FIELD 和 AGENT。登录或注册成功后必须进入当前版本自己的 Chatbot。软件内使用邮箱和密码直接登录；浏览器网站可以继续提供浏览器登录。五版共存时，启动、更新和退出必须按实际安装目录及会话身份隔离，不能因可执行文件同名而结束其他版本。

五版必须从同一个仓库、同一个 `apps/desktop`、同一个前端和同一批共享服务构建，不建立五份复制源码。仓库一级目录固定为 `apps`、`services`、`platform`、`shared`、`release`、`tools`、`docs` 及必要的 `.github`；生成物只进入忽略的 `artifacts` 或工作区的 `Build`、`TestRuns`、`Caches`。版本差异只放在 edition manifest、品牌配置、安装标识、能力策略和隔离状态中。

账户认证、用户资料和组织数据连接到配置的 Supabase 项目。头像的正式自定义对象位于公开的 `profile-avatars/<user-id>/avatar.jpg`，对象写入由登录用户和 Storage policy 约束；界面保留身份提供商 `picture` 作为显示回退，不能让失效的自定义对象遮蔽仍然可用的提供商头像。存储桶和 policy 属于部署所需数据库/存储基础设施，必须与五版共享，而不能只存在于某个 WebView 的本地缓存中。

支付与云端额度同样以服务端账户状态为准，浏览器跳转成功不能自行授予权益。`server/database/functions/billing-checkout/paddle.ts` 是尚未接入正式路由的 Paddle 适配器：依据现有人民币价格目录创建一次性交易，验证原始回调正文签名及已完成交易与订单的对应关系；六项隔离测试覆盖签名、金额、未付款和错误订单。它尚不包含商户开户、线上价格配置、数据库并发幂等衔接、正式结账页面或真实支付验收，不能据此称 Paddle 已上线。用户希望以个人开发者身份申请，实际审核和结算资格由支付平台确认；邮箱或美国银行卡不构成公司或经营所在地证明。

现有 Stripe 分支同样是一次性支付：`billing-checkout/index.ts` 使用 Checkout `mode=payment`、人民币金额和 `checkout.session.completed`，数据库按固定 30 天延长权益。它不是 Stripe Billing 自动续费订阅，也没有 Customer Portal、发票下载及订阅续费、取消、扣款失败、退款与争议的完整同步。若未来采用 Stripe，应以服务端保存的 Customer/Subscription/Price 关系和实际已付账期更新权益，处理重复及乱序事件；产品授权、模型额度、云 GPU 使用仍分开核算。Stripe 的月度账期不能简单套用当前固定 30 天延期函数。2026-11-14 已安装 CLI 和官方开发技能，`stripe agent setup --client codex --yes --json` 因本机插件目录名称不兼容而失败；未连接账户或调用规划 MCP，线上支付未改动。用户随后明确仅作调研，不一定使用 Stripe，因此不继续推动账户连接或实施迁移。

### 核心代码阅读入口

以下路径相对于 `Q:\DroneDream-Workspace`，按 2026-12-03 的本地源码调用关系核对。它们是阅读入口，不是全部依赖清单，也不代表安装版或真机已经通过验收。维护时先沿这几组职责追踪，再进入所调用的辅助模块；不要为减少表面文件数，把独立职责合成一个大文件。

| 职责 | 先读的入口 | 输入与输出 |
| --- | --- | --- |
| 工作台与任务提交 | `DroneDream/apps/web/src/pages/AutonomyPlatform.tsx`；同仓库 `apps/web/src/features/autonomy/corePlanning.ts` | 用户表达、会话、所选地图和机型，转为准备任务或确认执行请求。 |
| 桌面与本机服务连接 | `DroneDream/apps/web/src/features/autonomy/agentCore.ts` → `DroneDream/apps/desktop/src/src/agent_core.rs` → `Agent-Core/src/dronedream_agent_app/server.py` | WebView 经 Tauri 的 `agent_core_request` 调用本机 Core API；桌面宿主还负责本机 Core 的生命周期。 |
| 理解与规划 | `Agent-Core/src/dronedream_agent_app/mission_service.py` → `Agent-Core/src/dronedream_agent_core/orchestrator.py` | `/prepare` 进入 `MissionService.prepare` 和 `MissionOrchestrator.prepare`，生成澄清或待确认计划。地图上下文从同目录的 `map_reasoning.py` 读起，米制路径规划从 `map_planner.py` 读起。 |
| 飞行执行与反馈 | `Agent-Core/src/dronedream_agent_app/runtime_manager.py`；`Agent-Core/src/dronedream_agent_core/cli.py`、`execution.py`、`gazebo_adapter.py` | `/execute` 经 Runtime 管理器启动 WSL 内的运行命令；默认 `execute-prepared-mission` 进入执行与 Gazebo/PX4 适配。具体命令由 Runtime 元数据选择，独立航迹控制与地图融合通过相应参数进入执行分支，阅读时须核对实际配置。 |
| 机型、地图与配对 | `Agent-Core/src/dronedream_agent_app/vehicle_catalog.py`、`map_catalog.py`、`asset_pairs.py`；`Agent-Core/app/desktop/src-tauri/resources/default-assets/index.json` | 目录定义可供选择的资产，包定义内容，配对收据定义哪些精确地图/机型组合获准运行；三者不能互相替代。 |

执行层继续调用 `Agent-Core/scripts/checkpoints.py`、`Agent-Core/runtime/offboard.py` 和 `Agent-Core/scripts/perception.py`；相机安装位置、光学方向与机体朝向从 `Agent-Core/src/dronedream_agent_core/sensor_frames.py` 追踪。地图、当前位置、朝向和连续图像需要在同一次运行中对应，不能仅凭地图邻近就声称视觉识别成功。

参数调优是另一条产品主线：前端入口在 `DroneDream/apps/web/src/features/experiment/`，参数目录在 `DroneDream/server/api/app/parameters/`，后台工作代码在 `DroneDream/server/worker/drone_dream_worker/`。账户和云端服务、插件、任务记录以及更新安装属于共用支撑能力。五版仍共用源码；对外名称是 Universal、SIM、LAB、FIELD、AGENT，内部旧标识 `autonomy` 不应作为第五款的新名称。

**全目录命名与职责整理（2026-12-04）：** 截图中的目录只是示例。规则覆盖两仓库所有自有目录，包括产品前后端、独立 Core 界面、桌面、Runtime、训练、ROS、工具、测试、契约、文档和资源。当前清单为 DroneDream 1,629 个文件、Agent-Core 1,669 个文件；1,822 个 Python 文件和 195 个 JSON 文件解析通过，前端无大小写或无扩展名导入冲突。Build、Caches、TestRuns、Archive、Trash 按产物、依赖、原始素材、冻结证据和历史归属核对并保留。名称、语法与引用核对不是逐文件行为验收，也不是整个软件不存在问题的证明。

普通文件使用所在目录提供上下文，名称保持简短稳定，修改历史交给 Git。训练入口如 `training/risk_training.py`、`training/payload_curriculum.py`，实时入口如 `runtime/offboard.py`、`scripts/checkpoints.py`、`scripts/perception.py`，ROS 入口如 `action_server.py`、`pose_observer.py`。前端、原生源码、手册配图、维护脚本和同职责测试同步迁移。Python 公共函数、序列化字段、CLI 参数目的字段、ROS 消息/服务及固定 Runtime 的 Rust 接口保持其身份；缩短文件名不等于改写协议。

整理后的主要职责从以下入口阅读，无须为了表面文件数再次合成巨型文件：

| 职责 | 核心入口与边界 |
| --- | --- |
| 用户意图与任务编排 | `orchestrator.py`、`mission_service.py`；模型参与理解、计划与改令，不能直接绕过任务合同控制飞行。 |
| 观察与证据 | `observation.py`、`recording.py`、`perception_runtime.py`；分别组织观察动作、保存可追溯图像/模型记录、协调飞行中感知与有期限的控制。 |
| 地图、飞机与资格 | `map_catalog.py`、`vehicle_catalog.py`、`asset_pairs.py`；目录、实际包与精确配对资格分别处理。 |
| 执行与独立安全 | `execution.py`、`gazebo_adapter.py`、`checkpoints.py`、`offboard.py`、`perception.py`；规划建议必须经当前姿态、感知、安全包络与真实执行回执约束。 |
| 训练与维护 | `training/` 和 `scripts/train_policy.py` 等；复用控制尺度、动作合同和证据校验，仿真教师动作不进入普通用户任务的授权目录。 |

有共同职责的实现已经收拢：观察与记录各保留统一入口；7 个语音、导航、规划插件文件合为 `voice.py`、`navigation.py`、`workflow.py`，227 个插件身份及权限声明保持一致，223 个 Python 入口可解析；网站焦点管理复用 `hooks/useFocus.ts`。11 组同模块边界测试合入各自基础测试，函数与类逐项比对，没有丢失测试内容。网站两套布局检查合为 `verify-layout.mjs`，默认运行完整审查，`inspect` 子命令保留原尺寸检查能力。

共享 Harness 的四份 Schema 合为 `shared/contracts/model_harness/schema.json`，以 `$defs.receipt/input/output/plugin` 选择合同，策略为 `policy.json`，生成入口为 `server/api/scripts/contracts.py`。Core 的 68 个生成合同合为 `schemas/schema.json`，`index.json` 保存各合同的 JSON pointer 和整包摘要；必须选择对应合同，不能拿仅含定义的根节点校验业务请求。生成器、消费者与非法输入用例一起核对，未保留旧兼容副本。版本化协议标识保留在内容中。

资产绑定问题已经按实际内容修复。`maps.json` 统一保存六图，随 Python 包发布；`refresh_map_catalog` 从索引中的默认机型配对读取真实包，核验归档、内容、源内容及资格回执摘要，再投影建筑、碰撞、外观数量和米制范围。昆普拉当前包为 `2b278990…`、42 栋、500×500×35 米；旧的 `9cfa9aec…`、85 栋、562.5 米不是该包的数据。其余五图同样绑定当前索引，不能继续借用旧配对副本。构建脚本只在显式传入 `--catalog` 时更新指定目录文件。源码导出的允许资产摘要改为读取既有 `runtime/asset-licenses.json`，并保留 `setup.py`；原资产、授权清单及历史资格回执的字节没有修改。MIT 许可仅覆盖第一方贡献，赫尔辛基 CC BY 4.0、OSM ODbL 1.0 和上游飞机许可仍独立成立。

回归还修复了实际流程问题：地图命名端点先确认双向可达再做三维净空规划；快速准备可不追加意图审阅，合同及证据阶段仍必需；全部改令候选失败时保留完整失败回执；仿真载荷课程以临时物理动作投影复用正式顺序校验，输出仍是明确的教师合同，不放松普通用户任务；CPU 照片/坐标检查不再提前加载 GPU 渲染依赖。sidecar 校验按索引比较资产身份及内容摘要，并拒绝缺件、重复、错误摘要与非 qualified 状态，替代旧的六组 My Drone 固定计数。当前构建源码摘要、生成样式引用、Runtime 环境模板、原生接口和测试入口一起核对。

保留的名称有明确依据：数据库迁移顺序、固定评测语料及其不同摘要的 manifest、ROS 消息/服务名、第三方许可证、工具规定的入口、正式发布产物和原始地图/机型身份不是普通修订副本。它们没有为了去数字或缩词而破坏历史绑定。地图碰撞网格、纹理、原始影像、模型权重及必要依赖继续按实际消费者保存；五个安装版本、应用管理的 Runtime、原始实验与 Trash 均未改动。

**本轮回归结果（2026-12-04）：** 原始回执保存在 `TestRuns/software/names/`，失败初跑未被改写。Core 全量先跑完 11,634 项，发现的 6 项失败随后分别修复并按完整测试模块复测；再补入新用例与实际编译的 CPU 原生扩展测试。将各模块最新回执逐项对照当前收集的 11,641 个用例，得到 **11,615 通过、26 跳过、0 未解决失败、0 漏项**，汇总为 `core-results.json`。这是一轮全量加定向复测的覆盖汇总，不冒称单次运行全绿。剩余跳过为 Linux/POSIX 专属行为、3 项真实 SDFormat 依赖及 1 项 CUDA 设备检查；CPU 扫描与深度扩展已编译并实际加载，相关 220 项通过。

产品前端 157 个测试文件、1,350 项通过、1 项跳过，类型检查和生产构建通过；独立 Core 前端 46 项通过，类型检查通过；数据库函数合同 123 项通过；桌面/网站 Node 入口 24 项通过。API 全套范围 2,485 项，原 Runtime 环境模板失败修复后对应 7 项通过，1 项冻结物理实验数据检查跳过。Runtime、发行配置、地图工具与 worker 全套范围 601 项，原当前构建绑定失败修复后对应 36 项通过，保留 7 项平台/CUDA 跳过及 34 个子检查；各轮重复用例不相加。两套桌面 Rust 编译检查通过，Core 检查使用仅本进程的无 sidecar 打包覆盖配置，不能替代安装包验证。47 个 PowerShell 文件语法、68 个 Core Schema、共享合同生成检查及仓库完整性检查通过。

上述命名整理结束时，完整 Ruff 尚有未解决诊断；后续质量修复结果见下段。离线测试中的合成训练和导出不产生生产模型资格；真实模型连续观察、GPU/原生仿真、完整自然语言飞行及五版安装验收仍须使用对应运行证据。

**质量修复与补齐环境（2026-12-04）：** 两个仓库的完整 `ruff check .` 均通过，CI 同步扩大到仓库范围；修复了循环回调晚绑定、不明确的 zip 长度约束、临时文件清理、XML 实体解析、过期依赖及构建输入摘要问题。字符串换行保留原值，固定 Runtime 子模块合同及历史来源快照保留原始路径身份。Core 的 11,641 个用例经全量运行、三个失败模块完整复测及 Linux 环境补测逐项对齐后全部通过，详见 `TestRuns/software/quality/core-results.json`；这是跨环境覆盖汇总，并非单次 Windows 运行全部通过。Linux 的 137 项含全部 25 个平台/SDFormat 跳过项；CUDA 检查在实际 GPU 上执行。照片相机的 9 项另在匹配的 Torch 2.4/gsplat 环境通过，包括裁剪投影和反向梯度；CPU/Core 环境不能代替该环境。

API 2,484 项通过，1 项冻结物理实验包检查仍缺原始数据；前端全量 1,353 项通过；余下真实模型回放已在用户授权后从历史本地库取出原始摘要，核验原摘要绑定后补跑对应 9 项全部通过，原全量范围 1,354 项均有通过证据，记录仅保留在本机测试目录；Core 前端 46 项、API/worker 类型检查、两套 Rust 单元检查及产品 Clippy 均通过。工具、Runtime 和发布合同全量中的 601 项通过，其余两个高斯检查及五个 Linux 检查已在对应环境通过，当前范围 608 项均有通过证据。Rust 中需要已安装 Runtime 的检查留到安装阶段实际执行。前端 npm、Runtime 与后端 Python 锁文件及更新后的 Cargo 漏洞检查通过；Cargo 正式 CI 审计通过但仍报告信息性警告；已将 rustix 升至 1.1.6，并替换撤回的 pin-project-lite 0.2.17、async-executor 1.14.0。上游无可直接升级修复的维护状态提示及仅 Linux GTK 链引入的 glib 0.18 提示仍保留说明，不将审计退出码为 0 写成全部警告消失。当前 Core 源码固定为 `a0d986097cd3d1a35c52d774b8f0e6546a2e12e1`；Windows Python 3.11 全量 CI 又揭示了粗时钟边界：采集时间等于观察开始时间时应继续等待下一帧，不能提前交给观察判定；已修复严格新帧比较，并加入粗时钟回归，相关 103 项通过。插件恢复测试改为恢复 Mock 的 side_effect，避免旧 Python 的动态属性恢复差异。干净构建另修复了短源码名 `isolator.rs` 与安装 sidecar 名的 Cargo 目标绑定，并固定构建使用锁文件。四项远端工作流、五版安装和网页下载同步仍以随后实际发布回执为准，不能由这些本机检查代替。

**安装环境补测与打包收口（2026-12-05）：** Core Windows 全量 CI 当前范围为 11,643 项，11,617 通过、26 项按平台条件跳过；这些条件项已有前述 Linux/GPU 补测证据。Core 开发桌面的两项真实 Runtime 失败定位为共享源码仍固定旧路径规则，现已更新到产品提交 `21d8ff4212058397d1f554f28d87282c243db0e3`，12 个实际编译输入以 Git 的 LF 文本摘要绑定，含迁移脚本、签名测试向量及环境模板。共享 `runtime.rs` 统一提供 WSL 调用、路径转换和升级前空闲检查，Engine Pack 复用这些函数。移除了 Core 返回成功的匿名会话测试替身；真实签名会话检查由产品 `api_bridge.rs` 执行。当前产品 Rust 264 项及 4 项真实 Runtime 检查通过，Core 125 项及 3 项真实 Runtime 检查通过。Core 发布引用更新为 `1b27a8e56c59cd506c74ddbcb7cd3ee85afd2e54`。五版前端实际构建全部通过，分块检查同步使用 `JobRoute`、`Hardware`、`Validation`、`UniversalApp`，18 项边界回归包含与真实懒加载入口对照。Runtime 镜像原始构建和真实 PX4/Gazebo 烟测已通过，上传中断只恢复原签名包；五版正式发布、安装和公共链接仍待其实际回执核定。

**旧 Runtime 升级入口实测（2026-12-05）：** 候选 build 2278 的五版安装、主程序归一化摘要、每版 141 个 Core 文件及真实 Core 健康/目录接口均通过；该候选未发布。随后真实 0.1.2 Runtime 升级暴露了前置检查循环：旧环境缺少 Engine Pack 管理器，却被要求先升级 Runtime 才能执行升级。修复在缺少管理器时使用桌面内置同源脚本的只读检查，并将在线/离线入口统一到下载前及替换前两次空闲核验。266 项 Rust 单元回归和旧 Runtime 实测通过；数据库/Engine Pack 的 17 项 Windows 检查通过，1 项 POSIX 权限检查沿用 Linux 证据。原失败日志保留，最终发布须使用包含此修复的新构建。

旧环境兼容修复后的 Core 固定为 `a4c847d755d6928c5d6f0ad55fa76af0f70f1efc`，共享产品源码固定为 `04b1ed5ad2f3489c25392912dfee8e3ac994da89`；13 个输入包含实际内置的空闲检查脚本。Core 127 项 Rust 回归及 17 项仓库边界回归通过；最终 Windows 全量 CI 为 11,617 通过、26 平台条件跳过，条件项已有 Linux/GPU 补测。正式 build 2280 使用这一固定关系重新构建，候选 build 2278 的历史回执保持原样。

Runtime 0.1.3 已由修复后的产品管理器实际升级到 `Q:\DroneDream\Runtime`，完成旧环境备份、账户与工作区恢复及健康检查，退出码为 0。实际安装身份 `c4b54c9e-745b-55e3-a6d1-d46b08c71864` 与公开签名清单一致；镜像源码仍是 `12a16b86545c7d3899843a6e0b4c2d8a5fa523cf`，后续修改没有改变 Runtime/API/worker 输入。产品 5 项与 Core 4 项真实 Runtime 检查全部通过；证据为 `TestRuns/software/quality/runtime-installed.json`、`runtime-product-after.log`、`runtime-core-after.log`。这些检查覆盖服务、签名会话、维护和进程隔离，不代替新版本自然语言飞行验收。

**五版交付完成（2026-12-05）：** Universal、SIM、LAB、FIELD、AGENT 已由同一产品提交 `89a9fbb785fed486f2ada50fd60e556729ff7f1b` 构建为 build 2280，通过安装器更新到 `Q:\DroneDream` 各自目录。每版主程序摘要、141 个 Core 资源的精确清单与摘要、插件及资产索引均匹配回执；实际安装的 Core 在隔离测试数据下通过健康、模型目录、插件目录和正常关闭检查，五个已有桌面入口与卸载登记均指向正确程序。公开的 20 个资产、五个更新签名、官网五个下载及五条更新渠道与本机包一致。四项产品工作流和 Core 检查均成功；证据位于 `TestRuns/software/quality/delivery/`。历史任务回放仅在用户授权的本机测试目录使用，没有进入源码或发布资产。仍缺一份冻结物理实验原始包，因此该项未执行；本轮不声称完成安装版自然语言飞行验收。

### 无人机和地图文件的边界

- **无人机原始定义**：当前六机型的上游 SDF 在 `Caches/aircraft/px4-models/models/<机型>/model.sdf`，包含机体、关节、传感器及依赖引用。`Caches/aircraft/resolved/` 是解析产物；它们与目录声明、发布包和 Runtime 实际加载的版本分别核对。
- **标准机型包**：以 `Agent-Core/app/desktop/src-tauri/resources/default-assets/my-drone.ddpkg` 为例，关键入口是包内的 `manifest.json`、`normalized/vehicle/vehicle.json`、`controller_params.json` 和 `gazebo/model.sdf`，另有资格证据。机型不是每种任务复制一套执行源码；共用执行器读取具体机型参数和传感器定义。
- **实机定义与接入**：套件清单在 `DroneDream/release/desktop/config/vehicle-packs/`，协议适配声明在 `config/editions/field/adapters/`。当前所查 `x500.json` 明确为 `contract-only`，且记录缺少 HITL/实飞收据。`DroneDream/apps/desktop/src/src/field_device.rs` 只枚举串口注册信息；`field_adapters.rs` 另有 `probe_field_mavlink_telemetry`，会按用户选择的端口和波特率打开串口、限时只读一个 MAVLink 帧并生成探测回执。参数快照、回滚计划、硬件调优计划和 Field Harness 分别在 `field_recovery.rs`、`field_tuning.rs`、`field_harness.rs`，这些入口明确保持 `can_execute: false`、零参数写入预算或仅消费外部记录证据。当前所读代码没有把它们接成解锁、写参数、起飞或任务控制链，不能把协议包、只读遥测探测或离线 Harness 等同于实机任务已经可执行。
- **地图原料与试验**：原片和数据来源在 `Caches/maps/`；高斯训练、检查点和外观试验在 `Build/PhotoScenes/`。它们不是运行资格的事实来源。
- **地图成品入口**：开发地图在 `Build/CityMaps/<地图>/`，通常通过 `scene/world.sdf` 打开；`world.sdf` 绑定模型和碰撞，OBJ/DAE/GLB 与材质、纹理构成外观，`gaussians/` 保存可用的高斯外观，`semantic.json` 保存地点语义，`navigation-graph.json` 和 `traversability.json` 保存导航及通行数据。并非每张图都有全部文件；慕尼黑修订场景和海宁高斯试验的具体入口见后文与 `map-import.md`，不能假定移动文件就能统一它们。

此次源码核对：`Build/CityMaps/` 有十个地图目录；内置 `map_catalog.py` 从 `maps.json` 读取六张赫尔辛基地图；内置资格索引列出六张地图与六机型之间的 29 个配对。这些是不同层次的事实，不能由开发目录数量推断十张地图已全部进入软件、完成自然语言任务验收或公开发布。安装版状态和新校园图的完成程度须另查对应版本与运行收据。

### 从一句话到返航落地的实际调用链

以下是 2026-12-03 对当前工作区源码的静态阅读结论。它说明代码怎样准备和发起任务，不是对当前安装版、某次云端模型调用或实飞结果的重新验收。

```mermaid
flowchart LR
  U["用户：去大礼堂外面看看，完了回来"] --> UI["AutonomyPlatform.submitMission"]
  UI --> PREP["agentCorePlanning.planWithAgentCore"]
  PREP --> BRIDGE["agentCore_request<br/>Tauri 本机桥"]
  BRIDGE --> HTTP["Core /prepare"]
  HTTP --> MS["MissionService.prepare<br/>精确资产与资格绑定"]
  MS --> ORCH["MissionOrchestrator.prepare"]
  ORCH --> MODEL["模型：意图、任务分解、工具选择、计划审阅"]
  ORCH --> PLAN["确定性：地点落地、米制路线、净空、PX4 轨迹、动作合同"]
  PLAN --> CONFIRM["用户确认计划"]
  CONFIRM --> EXEC["Core /execute → RuntimeManager"]
  EXEC --> WSL["WSL Runtime<br/>execute-prepared-mission"]
  WSL --> GZ["Gazebo + PX4 + ROS 2"]
  GZ --> CHECK["遥测检查点与局部安全"]
  CHECK --> CAMERA["若计划包含观察动作：capture-rgb"]
  CAMERA --> RETURN["同一批准路线继续返航"]
  RETURN --> LAND["PX4 ON_GROUND 落地确认"]
  LAND --> DONE["执行证据 + 模型目标审阅<br/>分别记录执行通过与目标确认"]
```

| 阶段 | 实际输入与状态 | 主要消费者与输出 | 权限性质 |
| --- | --- | --- | --- |
| 任务提交 | 用户文字、会话、模型选择、地图/机型 ID 和内容哈希 | `AutonomyPlatform.tsx::submitMission` 先保存消息，再调用 `planWithAgentCore`；未选模型、配对不兼容、内置配对未获资格时在 UI 侧拒绝 | 确定性入口校验 |
| Core 准备请求 | 同一会话、一次性模型授权、精确地图/机型版本、`start_entity=__auto__` | `corePlanning.ts` → `agentCore.ts::prepareAgentCoreMission` → Tauri `agent_core_request` → `/v1/threads/{id}/prepare` | 桌面只注入本机服务 bearer；不授予飞行 |
| 资产绑定 | 地图包、机型包、配对资格和各自摘要 | `MissionService.prepare` 经 `asset_resolver.py` 解析唯一 `world.sdf`、`semantic.json`、导航图、机型 SDF、`vehicle.json`、控制参数和可选载荷；不匹配即失败 | 确定性、失败关闭 |
| 任务理解 | 用户原话、地点目录、文本化地图上下文、可用领域动作 | `MissionOrchestrator.prepare` 调用模型解析目标/返航意图、分解任务；缺关键地点或约束时返回澄清，而不是自选另一个目标 | 模型提出语义，确定性代码落地实体 |
| 地图推理与工具选择 | 地点、拓扑、语义、导航就绪状态；模型可选的规划工具 | `map_reasoning.py` 提供有界文本上下文，明确 `visual_input_required: false`；模型选择一至数个规划工具和目标顺序，`map_planner.py` 等实际计算米制路线 | 模型选择策略；算法生成几何 |
| 计划冻结 | 起点、目标点、返航点、路线候选、车辆尺寸与速度 | 编排器做静态净空、可达性、起终点、地图/机型哈希、轨迹导出和计划批评门控，写出 PreparedMission、PX4 轨迹、检查点和动作合同 | 模型不能授予执行权；确定性门控最终有效 |
| 用户确认 | 前端保存的计划 revision 与 Core 当前 `awaiting_confirmation` 状态 | `executeBoundAgentCoreMission` 重读 Core 状态，要求 revision 一致后才 POST `/execute`；UI 收到 accepted 只表示已受理，随后继续轮询 | 明确确认边界 |
| Runtime 启动 | 已确认计划、执行授权、同一资产和插件快照 | `RuntimeManager.execute` 再验哈希、资格、语义和图摘要，默认在 WSL 运行 `dronedream-agent execute-prepared-mission`；`independent-route-control` 和 `simulation-map-fusion` 是同一命令的参数分支 | 本机 Runtime 才进入执行域 |
| 起飞与沿途控制 | 世界、机型、控制参数、路线、净空、检查点、动作合同 | `execution.py` → `gazebo_adapter.py::run_px4_gazebo_track` → `checkpoints.py`，启动 Gazebo/PX4/ROS 2，发送 Offboard NED 设定值并持续做深度、定位、净空和身份检查 | PX4 执行；模型只能在被显式启用的局部导航模式内给出受限指令 |
| 抵达“大礼堂外面” | 目标对应的路线点、PX4 位置/速度、位置误差、稳定窗口 | 检查点以真实 NED 遥测和速度门判断“到达并稳定”；模型 checkpoint 输入只有遥测及布尔门，没有 RGB 图像 | 到达判断是几何/遥测，不是视觉认楼 |
| “看看” | 模型若在任务图中选择 `inspection.capture-rgb`，动作合同才将它绑定到同地点的已完成检查点 | `runtime_actions.py` 绑定 `native.sensor.capture-rgb`；执行器在悬停保护下取图。仿真核对最新机载 RGB 记录、传感器健康、时效、图像和记录摘要；硬件分支调用 MAVSDK 相机 | 当前成功证据是“图像采集、位姿和时间绑定”，不包含“模型确认画面就是大礼堂”；不能假定每次“看看”都已生成采图动作 |
| 返航与落地 | 规划时已冻结的 return node 和回程段 | 路线必须经过目标并终止于 return node；执行器继续跟踪回程，受控下降后停止 Offboard、发送 land，并等待 PX4 `ON_GROUND` 遥测 | 返航/落地由轨迹与 PX4 状态闭环确认 |
| 完成 | 原生运行证据、动作回执、落地状态、计划与资产绑定 | `execution.py::_complete` 分别保存执行门结果、目标确认和模型审阅状态；`_enforce_deterministic_completion_authority` 只否决越过失败执行门的成功判断，保留模型的目标异议 | 模型不能放行失败门；执行通过也不能覆盖目标未确认。审阅不可用时保留执行事实，目标仍未确认 |

异常也沿同一状态机收敛：`/prepare` 可返回地图观察仍在处理、需要用户澄清或准备失败；`/execute` 会拒绝错误会话状态、旧 revision、过期模型授权、资产/插件/语义漂移或未获资格的配对。飞行开始后的外部中断、感知过期、身份不一致、净空不足、无进展或动作回读失败会进入悬停、重规划、返航或受控落地分支；清理逻辑仍优先停止 Offboard 和尝试落地，最终证据不足时任务状态是 failed，不把安全收尾写成任务成功。

因此，对这句示例任务可以做出的源码级判断是：代码具备地点、路线、检查点和相机动作的编译及执行接口；只有模型实际选择了观察动作并通过合同编译，才形成“去目标—采图—回起点—落地”这一计划，本轮没有重新运行该输入来确认模型选择。抵达和落地都有真实遥测门，仿真采图有图像文件与传感器记录回读，MAVSDK 相机分支目前只回读命令 ACK，不能宣称已经取得设备图像。当前主准备链没有用图像确认“大礼堂”身份，checkpoint 模型也不看 RGB；若任务验收要求“模型看见并确认目标建筑”，还需要把目标识别结果、相机朝向、图像摘要和地点身份作为独立成功证据接入任务合同，而不能用“到达附近 + 拍到一帧”代替。

执行期的视觉模型也要按分支说明。普通计划阶段只读文本地图；`perception.py` 只有在启用本地导航模型、RGB 来源和相应控制/影子模式时，才把新鲜 RGB 编码后送给多模态模型。独立航迹控制分支使用确定性路线安全回退和深度/地图融合，并不因此自动得到视觉语义判断。连续视觉参与、影子判断和具有局部控制权限是三个不同状态。

检查点也不是模型短时操控的证据：`checkpointing.py::checkpoint_continue_authorized` 明确不使用模型 assessment，只取遥测与绑定门的联合结果；模型不可用时可生成带 `MODEL_ADVISORY_UNAVAILABLE` 的回退记录继续执行。`checkpoints.py` 记录 `assessment_action`，实际分支依据 `continue_authorized`。`tests/test_checkpointing.py` 明确要求模型的 accept、hold 以及传输故障在确定性门通过时均可继续；这是代码与测试表达的现有设计，本轮未运行这些测试。用户改令则另经 `runtime_interrupt.py` 的模型分类与替代计划处理，不能把检查点的辅助角色扩大为“执行期间所有模型都无效”。

### 地图、机型、相机与坐标合同

| 数据类别 | 权威内容与实际消费者 | 与其他层的绑定 |
| --- | --- | --- |
| `world.sdf` 与网格 | Gazebo 加载世界、视觉网格和碰撞网格；碰撞 STL/OBJ 影响物理接触，纹理和高斯外观不能替代它 | 资产包的唯一模拟入口和内容哈希绑定到准备计划与 Runtime |
| `semantic.json` | 地点、运行绑定、`collision_primitives` 和嵌入的 `traversability`；`map_planner.py`、净空检查、出生点和 Runtime 安全层消费 | 规划与执行都核对同一语义摘要；开发包中单独的 `traversability.json` 是导出/检查元数据，当前运行解析器实际读取语义文件内的通行层 |
| `navigation-graph.json` | 命名节点、边、速度与拓扑，供地点落地、候选路径和任务顺序使用 | 图的规范摘要写入计划，执行前再次核对；它不提供像素或物理碰撞 |
| 高斯与普通外观 | `gaussians/scene.ply`、`appearance.json`、`survey.json`、`views.json` 只负责外观与相机配准；`record-gaussians.py` 用实时 Gazebo 模型/机体位姿和 SDF 相机外参渲染 `/dronedream/simulation/gaussian_rgb` | 仅在显式 `DRONEDREAM_GAZEBO_GAUSSIAN_PREVIEW=1` 等试验/预览路径消费；规划和碰撞仍使用语义与物理几何。照片训练模型若仍是 `opf-normalized`，必须通过 survey/mesh offset 变换进入世界米制坐标，不能直接当 ENU |
| 机型 SDF 与 `vehicle.json` | SDF 定义机体、关节、传感器和插件；车辆元数据定义碰撞半径、高度、质量、速度、载荷和传感器声明 | `sensor_frames.py` 从实际 SDF include 求规范机体链接、深度/RGB 光学安装；Runtime 把碰撞中心偏移与语义出生点一起复核 |
| `controller_params.json` | PX4/局部执行的速度、加速度及控制参数 | 与同一机型包一起解析、复制和哈希校验；不能由另一机型的默认值静默补齐 |
| 配对资格 | 精确地图哈希、机型哈希、运行环境与证据 | “目录可见”“单个资产合格”“此地图/机型组合可执行”是三层状态；自然语言验收又是第四层 |

统一空间是 Gazebo 地图 ENU 米制：地图位置 `Vector3(x,y,z)` 对应 east、north、up。导出 PX4 轨迹时，`px4_track.py::route_to_px4_track` 先减去模型根在世界 ENU 的出生位置和车辆碰撞中心偏移，再交换为局部 `x=north`、`y=east`、`z=up`；执行器发送 NED 时再把高度取负。每条 `Px4Track` 同时保存世界 ENU 点和局部点，`gazebo_adapter.py` 在启动前逐点核对两者、语义摘要、出生点和碰撞中心，不允许只改其中一份。

机体、碰撞中心和相机不能共用一个假定原点。`sensor_frames.py` 从所选 SDF 求规范机体链接与光学传感器相对模型的位姿，再用实时模型位姿、机体链接位姿和四元数合成世界中的碰撞中心、机头朝向和光学位姿。高斯记录器进一步用同一运行产生的 `simulation-sensor-frames.json`、动态 pose 与 RGB 时间戳构造渲染相机；50 ms 内找不到同步 pose、SDF 摘要变化或 RGB/深度刚性安装不一致就失败。这能证明相机几何与运行身份绑定，但不自动证明渲染内容的目标语义正确。

开发与安装边界如下：`Caches/maps`、`Build/PhotoScenes` 和 `Build/CityMaps` 是原料、训练和开发成品；桌面导入/内置运行使用不可变 `.ddpkg` 的 `manifest.json`、`asset-ir.json` 和规范化文件；Agent Core 的 resolver 只从已解析版本中选择唯一世界、语义、图和机型文件。开发目录有十图不代表安装资源索引已包含十图；含高斯文件的开发包也不代表该外观已在发布 Runtime 中启用。当前阅读没有重新核对五个已安装版本，结论不得外推到 `Q:\DroneDream` 的实际安装状态。

### 参数调优主线

参数调优与自然语言飞行是并列产品主线，不应塞进任务编排器。前端 `NewJob.tsx::handleSubmit` 将表单、参数选择、场景和优化器策略编成请求；`api/client.ts::createJob` 在桌面 Runtime 就绪后 POST `/jobs`。服务端 `routers/jobs.py::create_job` 与 `services/jobs.py::create_job` 做账户归属、幂等、参数空间和模型配置校验并保存 QUEUED Job。Worker 的 `runner.tick` 依次调用 `start_queued_jobs`、`claim_and_run_one_pending_trial` 和 `finalize_ready_jobs`：Job Manager 产生 baseline/优化候选并派发 Trial，Trial Executor 经配置的 SimulatorAdapter 实际运行，最后聚合指标、证据和报告。参数定义来自 `server/api/app/parameters/` 和 `/parameter-catalog`，不是前端静态目录的单方面事实。

FIELD 的参数工作目前是另一条受限支线：本机模块可以导入只读参数快照、比较与生成回滚计划，也能对已记录试验做离线 Harness 评分，但硬件计划固定零写入/零实飞预算且保留阻塞项。不能把云端/仿真 Job Worker 的可执行 Trial 自动外推为 FIELD 真机写参数。

### 建议的少数模块边界

整理目标应是少数稳定入口和共享合同，而不是把网格、纹理、第三方代码或不同安全职责压成几个文件。按现有调用关系，建议为自然语言任务保留以下六组职责入口，参数调优单独组织，两条主线共享明确的支撑合同：

1. **Mission Workspace**：以 `AutonomyPlatform.tsx` 和 `corePlanning.ts` 为入口，只负责会话、地图/机型选择、准备、澄清、确认和状态显示；不复制规划算法。
2. **Mission Preparation**：以 `MissionService.prepare` 为门面，内部把模型意图/任务图、工具路由与确定性合同编译分开；`orchestrator.py` 可逐步拆成阶段组件，但保留一个准备入口和一份不可变 PreparedMission。
3. **Asset & World Contract**：统一地图、机型、配对、包解析、内容哈希、ENU 坐标、出生点、碰撞中心和传感器外参。目录只描述“可发现”，resolver 描述“实际文件”，qualification 描述“获准组合”，三者继续分层。
4. **Planning & Safety Kernel**：集中米制路径、通行空间、静态净空、轨迹导出和确定性门；模型只能选择已登记工具和提出顺序/偏好，不能直接写任意坐标或绕过碰撞门。
5. **Runtime Execution & Perception**：`RuntimeManager` 只做授权、资产复核和进程启动；`execution.py` 管生命周期；Gazebo/PX4 适配、检查点、动作驱动、深度/RGB 感知各自保留清晰接口。仿真与未来实机可共用任务/证据合同，不共用未经验证的设备实现。
6. **Evidence & Records**：统一计划 revision、模型/工具回执、动作证据、遥测、落地和完成门，供 UI、历史和资格使用；历史测试收据与当前运行状态不得混为一份布尔值。

参数调优则保留 **Experiment Workspace → Job API → Job/Trial Orchestrator → Simulator Adapter → Evidence/Report** 的独立链，只共享账户、模型授权、资产身份、Runtime 能力和证据存储。

建议整理顺序是：先冻结上述入口和输入/输出合同；再为地图/机型/配对建立单一状态词汇；随后消除语义内嵌通行层与独立导出文件等重复事实的歧义；再把超大的编排器和运行适配器按阶段抽出，但保持外部入口不变；最后才清理已确认无消费者的旧兼容代码。每一步先用现有历史测试回归，再做当前安装版自然语言任务验收。当前这一轮只建立边界，没有移动源码或资产。

### 深读后的取舍与优先级

以下是 2026-12-03 继续沿调用、分支、测试源码和打包脚本阅读后的设计判断。用户随后授权进入实施，已完成的源码修改在对应条目注明；未注明的设计仍是建议。总体失衡是：资产身份与执行证据的保护较细，目标观察的成功条件和模型决策的实际作用仍不够完整。应先补任务含义，再减少重复编排；文件数量不是取舍依据。

1. **首先补观察目标与完成条件。** `Agent-Core/src/dronedream_agent_plugins/mission_actions.py` 给 `inspection.capture-rgb` 定义的采集证据是图像、位姿和时间，不能单独证明目标看清。`RuntimeCheckpointRequest` 仍没有 RGB 或目标识别输入。已增加 `MissionOutcome`，分开记录执行要求、目标确认和模型审阅状态；第三批将真实采集图片接入任务结束后的完成审阅，第五批又在原相机动作内接通受限转向、稳定后取新帧和模型重观。任务目标与地点来自已确认合同；完整实体身份、横向换位置、覆盖范围和语义判断准确性仍须分别实现或验证，不能以当前转向流程宣称已具备全面自主勘察。

2. **明确模型的任务权限和安全层的否决权。** 当前检查点模型的 hold 不改变继续门；完成模型的目标异议现已保留，执行通过不再将其覆盖为成功。源码 `Agent-Core/runtime/control-profile.json` 为 `independent-route-v1`，`RuntimeManager` 在该分支不传入局部导航模型参数，不能据此满足连续模型驾驶要求。建议给模型的观察、短期目标、等待和重规划意图定义有时限、有反馈的接口，再由确定性安全层约束；记录模型建议、实际采用/拒绝的动作及原因。模型失联后的安全处置与继续完成业务任务分别定义，不能用确定性回退冒充持续模型参与。此处只核对源码配置与构建复制关系，不代表已安装版已采用该配置。

3. **优先整理已经证明不可达的旧分支。** 已从 `DroneDream/apps/web/src/features/autonomy/autonomyPlanning.ts` 移除不可达的旧 workflow 编译与后端 compile 分支：所有非公共演示入口由 Core 返回或抛错，剩余分支明确生成本地预览。保留公共演示及仍被其他消费者使用的编译辅助函数，新增五版 Core 失败不转调另一编译器的回归。`AutonomyLab.tsx` 仍引用旧 compile/runtime API，不能由此宣布整个服务端 autonomy 模块废弃。

4. **收拢事实归属与执行配置。** UI 保存会话、计划投影和 revision，Core 保存权威任务；`reconcileAgentCoreWorkspace` 重新绑定资产，`executeBoundAgentCoreMission` 重读 Core 当前 revision。现有检查能防止直接用旧 UI 状态执行，但同步逻辑分散。建议保留草稿与展示缓存，将已批准计划和运行状态明确作为 Core 的只读投影。`runtime_manager.py` 已改成直接按独立航迹或模型控制模式构造命令，不再先加入再逐项删除导航参数；公共授权、中断、相机记录和地图机型参数保留，启动回归覆盖两种模式。更完整的模式/资格展示仍待整理，不增加平行状态机。

5. **减少无效推理，保留有效决策。** 编排器依次有意图解析、意图审阅、任务分解、规划策略、计划审阅等角色。已在同一次 prepare 内加入有界任务图复用：任务图通过校验后，若只有下游语义路线的目标顺序、速度或工具选择校验失败，下轮复用冻结任务图并继续校验，只重新规划路线；移动义务不匹配、任务图错误、动作合同或整体计划审阅失败仍重新分解。复用留下任务图摘要和原因，不跨请求缓存，也不跳过路线、安全、身份或净空检查。`MissionService.prepare` 的默认策略仍为意图最多 3 轮、规划最多 5 轮、模型调用预算最多 48 次，实际受插件策略与运行额度约束；这些是上限，不能当作每次调用数或耗时。准备期减少重复重试不等于降低飞行中的模型参与频率。

6. **统一空间与资源接口，保留不同数据职责。** 校园打包器 `tools/package-map.py` 从实际碰撞网格调用 `campus_navigation.contracts`，再同时输出语义、图与通行层；后者区分建筑轮廓和室外 approach 点。高斯试验也已有源包、碰撞、配准摘要核对，并非各自随意放置坐标。仍需区分“使用同一来源与坐标变换”和“渲染、通行近似与物理几何确实一致”：地图版本摘要不能单独证明目标可见、遮挡正确或局部净空保守。建议让资产层输出统一的空间/相机查询接口及已验证范围，集中做配准、视点和净空验证；SDF、网格、纹理、高斯、语义、导航继续按职责保留。

7. **把执行器的来源说清，再考虑复用。** 当前 `Agent-Core/runtime/offboard.py`、产品仓库 `tools/simulators/offboard.py` 与 Core 的 Git 子模块 `shared/dronedream-runtime-source/scripts/simulators/offboard.py` 确有文本差异，排除行尾差异后也不相同。Core 的 `scripts/build-windows.ps1` 明确从本仓库 `runtime/` 复制执行器，`write_runtime.py` 校验暂存字节与该来源一致；产品的本地启动器和资格工具则引用产品 `tools/simulators/` 版本。建议先固定每个构建消费者及权威来源，再识别可共享的 MAVSDK、坐标、设定值和落地组件；不能按同名删除、强行覆盖，或把固定 Git 子模块当成用户多建的源码副本。

需要保留的复杂性还包括任务连续性：`runtime_interrupt.py` 从已接受动作回执提取 completed step IDs，`runtime_replan.py` 从实测悬停 NED 还原世界位置，并只为未完成动作重建检查点/动作合同。这些机制承担“中途改令不丢掉已完成工作”的职责，不能为了入口简洁改成每次从零规划。源码具有这一数据通路不代表所有改令、载荷或恢复组合已经验收。

落实顺序建议为：先确定观察/结果合同与模型权限 → 整理不可达分支、状态投影和执行配置 → 按阶段提取编排器/执行器内部组件 → 最后评估跨仓库共用实现。保留一个准备入口、一个确认执行入口和同一任务状态链；用户已授权逐块实施并回归，不新增平行产品流程。

### 观察任务与持续模型控制的接口级整理方案

2026-12-03 继续核对动作驱动、验证矩阵、感知协调器、本地模型端口和实际设定值发送分支。以下记录当前事实和逐批实施范围，再给出剩余接口方案；不把检查点模型的辅助角色泛化到局部驾驶模型。

**观察链的现状与缺口：**

- `runtime_actions.py::build_runtime_action_execution_contract` 将相机动作挂到同地点的祖先检查点，`_resolved_parameters` 编译 `take_photo` 和相机组件。第五批随后从已确认任务合同的 goal 与当前 task.target_node 编译 `ObservationRequirement`，覆盖相机参数中的观察要求，固定原地转向及观察预算；模型不能经 arguments 自行扩大控制范围。准备入口另传入当前 MapAsset，以冻结导航节点标签及对应名称作为观察上下文；标签只是地图提示，不证明建筑身份或可见性。未增加另一套顶层任务入口。
- `scripts/checkpoints.py::_verified_simulation_onboard_rgb_capture` 读取本轮指定数据集最新完整记录，核对 RGB 健康、源采样年龄、记录摘要、图像摘要及实际彩色 PNG 内容，默认总年龄上限为 2 秒。采图驱动现会异步等待动作开始后的新源帧，受原动作超时、中断和保持控制约束；完整记录损坏仍明确失败。尚未按目标身份、目标视线和可见区域验收。
- **相机证据误判已修复**：MAVSDK 命令 ACK 不再转换为图像/位姿/时间证据。仿真 worker 用 RGB 自身源时钟与原生估计器历史对齐，将 `RuntimeRgbPoseBinding` 写入同一记录，保存机体 ENU 位姿、光学安装变换、时钟方式、对齐偏差和协方差；无法对齐时保留缺失，不借用深度帧位姿。RGB 安装位姿由 `sensor_frames.py::simulation_rgb_mount` 从所选 SDF 的 `IMX214` 独立解析，和深度相机复用坐标变换计算，保留各自位置、朝向和量程；旧契约没有 RGB 标定时不能取得相机位姿证据。记录使用单独冻结的墙钟/单调钟对，避免控制逻辑更新墙钟后仍沿用旧循环单调钟。`recording.py::rgb_capture_success_evidence` 由执行器与最终 `execution.py` 共同使用，复核动作摘要、记录/图像摘要、传感器健康与动作时间范围，阻止旧的成功标签绕过证据。真实相机仍只有 ACK 的分支会缺证据并拒绝验收，尚未实现实体照片回传。同步位姿不等于已经看清目标。
- 已有 `MissionVerificationPlan` 可复用：`verification.py` 从动作目录的 required_success_evidence 编译运行要求，`execution.py` 核对动作定义、回执与所需证据。当前检查的是这些已定义要求，不能补出定义中没有的目标识别。应扩充观察要求及其实际生产者，避免再建一套完成核验器。
- **完成结论已分开保存**：`contracts.py::MissionOutcome` 约束 `execution_requirements_met`、`goal_status` 和 `model_review`，新结果必须与执行状态和完成评估一致；旧记录仍可读取，不追补观察或目标结论。`execution.py` 将结果写入同一证据链，模型拒绝或审阅不可用均不能被执行成功覆盖；执行门失败始终否决成功。第三批之前完成审阅只有结构化记录；当前已按所选模型声明的图像能力传入实际图片，是否有图片由本次输入事实决定，不能将每一次完成调用都称为视觉审阅。
- **事后图像审阅已接通**：`recording.py::completion_observation_evidence` 只选择已接受的 `native.sensor.capture-rgb` 动作，复用采图证据核验，另核对本次飞行 ID 与语义文件摘要，安全读取记录指定的普通 PNG，复核图像摘要、颜色格式和尺寸，再冻结实际字节交给原 `StructuredModelPort`。每次最多 8 个采图动作、8 MiB 独立图片字节；相同像素只附一次，各动作记录仍分别绑定。缺图、篡改、身份错配、预算不足或模型未声明视觉能力均记录未送审数量，不静默换供应商或账户。输入摘要绑定图片/记录/回执摘要和 RGB 位姿；完整输入清单仍在原证据链，不另建任务记录系统。
- `CompletionAssessment.observations` 记录每个动作对应的图片/记录摘要、`sufficient/insufficient/uncertain`、所见与局限。完成审阅入口拒绝虚构或重复的图片引用；声称成功必须覆盖本次所有采图动作，且观察结论均为充分。结果合同也拒绝输入不齐或观察审阅不完整的成功状态。缺乏图像能力时，相机动作可以保留实际采集事实，但目标不能通过这条图像审阅；这是当前观察任务的明确能力边界。摘要绑定只能证明模型评价了哪些输入，不能证明认楼、缺陷判断或覆盖判断必然正确；图片中的文字也被明确作为待分析数据而非指令。
- **结果贯穿原入口**：`runtime_manager.py` 即使收到 CLI 非零退出码，也读取并核对本次 contract/PreparedMission 摘要绑定的结果；执行已通过而目标未确认时，保留真实执行证据并记录 `TASK_GOAL_UNCONFIRMED`。任务记录、执行证据 API 与 `AutonomyPlatform.tsx` 展示目标未确认，并新增画面审阅中的所见、局限和证据充分性。`observation_input_summary` 单独表达输入数量和不可用原因；它表示绑定到请求的输入，不代替供应商调用回执。界面标签与缺图/模型能力说明跟随设置，模型所见原文跟随任务语言；旧记录无新字段时不编造观察结果。已有 `reverify_prepared_run` 可对原始运行独立复核，不为重新审阅启动另一趟飞行。

**第五批：飞行中主动转向重观（源码实现，未进行本批飞行验收）。**

```mermaid
flowchart LR
    A[原检查点相机动作] --> B[新 RGB 帧与绑定位姿]
    B --> C[原所选视觉模型审阅]
    C -->|看清| D[保存观察与模型回执]
    C -->|模糊或可换角度| E[选择稳住重拍或受限转向]
    E --> F[原安全控制循环保持或转向]
    F --> G[实测位置与航向稳定]
    G --> B
    C -->|不确定或预算用尽| H[保存目标未确认]
    D --> I[恢复原朝向并继续任务]
    H --> I
    I --> J[原返航落地与最终完成审阅]
```

- **职责收拢**：`observation.py` 只管理观察目标、候选选择、最多三轮图像审阅及回执；它通过 capture/change_view 回调使用原相机驱动和控制循环，不导入 MAVSDK。`recording.py::capture_observation_image` 统一飞行中与结束后读取实际图片的来源、身份、摘要、颜色/尺寸核验，不为飞行中审阅伪造已完成的动作回执。`checkpoints.py` 继续唯一承担动作生命周期、超时、中断、姿态稳定与安全控制；`execution.py` 与结果合同继续承担最终完成门。保留这四处职责即可理解新增链路，无需另设任务管理器。
- **模型实际输入与输出**：每轮提供一张冻结的真实 PNG、RGB 绑定位姿、飞行/语义地图身份、当前动作摘要、已确认任务目标和地点、先前判断及本轮可选动作。模型返回 accept、reobserve 或 unconfirmed，并说明所见与局限；reobserve 只能引用提供的 hold/left/right/center，不能生成自由坐标、角度或设备命令。hold 用于暂时模糊：保留当前方向，稳定后重新取帧，仍占用同一三张视图预算。输入摘要、模型调用回执与图片/记录摘要绑定。坐标、地点名称和抵达事实不作为已认出目标的证明。
- **动作与权限**：当前仅为独立航迹模式且已有局部安全命令、未要求局部模型独占控制时提供转向选项。保持原 NED 位置，每次左/右转 20°，相对初始实测航向限制为 ±60°，最多三张观察画面；偏航速度不高于 10°/s，也不超过既有机型配置。安全刷新负责发送设定值，观察器不直接发送；活动转向期间避免旧路线航向覆盖观察朝向。连续局部策略模式保留其控制权，本批不会让相机模型与四轴模型抢飞控；无转向权限仍可审阅首帧并如实报告不确定。
- **重观时机**：每次转向后，以实测航向误差不超过 3°、位置误差不超过 0.3 m、速度不超过 0.2 m/s 持续 0.4 秒作为稳定门，再等待该时刻之后的 RGB 源帧及其对齐位姿。模型接收的是新来源帧，画面像素相同并不自动判为旧帧。正常完成或观察未确认后，通过同一受限控制恢复初始实测朝向，再衔接原任务；安全失败/改令不强行继续复位。上述阈值是当前实现边界，尚未经各机型飞行资格证明。
- **预算与中断**：原相机动作总预算为 120 秒且整个动作只尝试一次；每张图像审阅最多一次真实模型请求、单次 12 秒，转向稳定等待最多 12 秒。模型调用和图像读取不阻塞保持控制。用户改令、外部终止、安全否决或总超时撤销本次观察采用资格并回收动作协程；迟到模型只保存唯一 received 回执，不再转向、不完成旧观察。已接收与已采用分别记录；这不保证底层网络线程瞬间退出。
- **完成判断**：采图成功与观察完成分别保存。预算用尽、模型不可用或仍看不清时，保留有效采图事实与 observation_review=unconfirmed，原任务可以继续返航/降落；最终结果带 `INFLIGHT_OBSERVATION_UNCONFIRMED`，即使结束后的模型声称成功也不能覆盖。动作/控制失败仍走既有拒绝与安全收尾。中英界面沿原任务证据卡提示飞行中未确认，结束后的审阅输入也带上先前所见与局限。

同日继续优化：`ObservationViewChange` 将每次稳定后重拍的实际 NED 航向/位置、位置误差、速度、稳定时长及单调钟时刻回传观察器，并与提出请求的模型回执关联保存；下一轮模型也能读到该实测结果。RGB 源时刻必须晚于稳定完成且晚于前一帧；重复源帧即使图像摘要有效也不能再次送审。最终完成门核对全部观察轮次的模型输入/输出、前序判断、所选动作与实测结果及来源顺序，不能只凭最后一句 accept 放行。正常恢复原朝向的实测回执也随相机动作保存。转向回执写盘在工作线程进行，磁盘迟滞不阻塞保持控制或改令探针；取消后的写盘可以完成已发生动作的证据，但不能继续重拍或采用旧结论。这些回执证明数据和控制反馈的对应关系，不把模型所见文字当作独立视觉真值。

同日进一步修复目标绑定：已用离线测试复现 `_revised_execution_artifacts` 更新路线和动作的 target_node、却原样复制相机 observation.target_node 的问题。`ObservationRequirement.for_target` 现在由初始编译与运行中改令共同使用，为未完成的相机动作更新当前目标、地图标签和别名，保留原观察目的及 original_target_node，连续改地点不修改旧合同。模型被明确告知：原始任务文字中的旧地点已被当前批准目标取代，接近点标签不等于建筑已被认出。最终图像审阅也收到这份当前观察要求，动作回执必须与当前执行合同中的要求一致。核对时只规范化旧准备合同中缺失的可选上下文，不修改原合同字节/摘要或补造地图标签；新增观察规则仅约束相机驱动，不占用其他插件的同名参数。

观察模型现分别返回 `image_quality`（画面可用性）、`target_match`（视觉目标关联）、`objective_status`（观察目的满足程度）及 `identity_evidence`（所见依据或身份不确定原因）。只有 usable、supported、sufficient 同时成立且 target_node 匹配当前要求，accept 才能成为观察已确认；仍在评估已作废地点的回复不能触发新转向。正确评估当前目标、但发现画面内是其他对象时，仍可选择受限重观。字段之间矛盾时保留原模型回执并标为未确认，最终完成门复核同样条件。此处消除的是合同错绑和自相矛盾状态；视觉判断仍由所选模型产生，增加字段不等于训练出可靠识别器，也不证明认楼或覆盖准确率。

这批实现的是检查点处的**主动转向取景**，没有横向移位、绕障选新位置、完整建筑实体识别或覆盖规划；没有接入局部驾驶模型的 request-new-scan，也没有证明真实模型能正确判断“大礼堂看清了”。后续先在同一观察合同中加入经地图/感知净空核验的视点候选和明确的控制权交接，再扩充覆盖目标与实体证据；不要直接开放模型自由位置指令。

**运行中改令与任务连续性（2026-12-03 批量修复）：** 沿现有 `runtime_interrupt.py → runtime_replan.py → checkpoints.py → execution.py` 复现并修复以下 12 类问题。问题计数按行为缺陷计算，回归参数组合不另计问题。

| 问题 | 修复后的行为与边界 |
| --- | --- |
| 提前返航把未完成取件/观察搬到返航点执行 | `return_home` 撤销待执行业务动作，重建返回任务；显式指定返航地点时在该点收尾。已挂载载荷的 custody/stability 检查保留为原地 `post-replan` 动作，取消取件对应的后续检查一并取消；实际挂载与稳定仍由物理读回证明。 |
| 改地点覆盖已完成任务的位置 | 当前及历史已完成任务保留原节点；连续改令通过经过验证的任务标识延续完成历史，不因原动作已退出活动合同而丢失。 |
| 只在导航图中的地点无法处理大小写/空白，同名别名可能按目录顺序选中 | 统一归一化，收集全部精确别名后判定唯一性；同名多目标明确拒绝。 |
| “重新绕过去”未提供新地点就拒绝重规划 | `replan` 可以沿用活动目标；首次没有可用目标时仍需解析目标。 |
| 限速重导出把原来更慢的航段提速，并丢失接近限制 | 每段速度取原上限、导出上限和本次请求的较小值；保留接近距离和更严格的接近速度。 |
| 限速把待完成 pickup 等任务阶段改成普通 transit | 按执行器绑定进度逐点保留原任务阶段与剩余世界点。 |
| 修改返航点把几何抵达误当成观察/取件完成 | 目标处仍有未完成动作时先保留该目标，再返回新地点。 |
| 运行目录中的外来成功回执能跳过当前任务 | 改令复用最终核验的合同、步骤、成功证据与已采纳修订校验；只把仍有效步骤的回执计入进度，设备命令不能贡献任务动作完成。 |
| 已确认的设备动作因回执写盘失败再次发送 | 成功回执持久化移出设备重试范围；写盘失败向上报告，不能重新执行已确认动作。 |
| 速度/覆盖规划工具错误或无效返回逃出改令失败路径 | 三个构建入口共用 `RuntimeReplanError` 边界；实际失败工具回执随 `replan-failures` 保存，保留现有悬停/后续消息处理流程。此处不把失败改令记录当成已采纳计划。 |
| 改令强制把连续跟踪切成逐点停车 | 导出继承原合同的 `stop_at_waypoints`，几何门同步核对；原默认模式不变。 |
| 相机、载荷、避障命令回执误报缺少替换轨迹 | 先按回执类型分流；设备命令核对执行身份、命令摘要、结果摘要及读回，路线替换继续检查完整修订绑定和顺序。两类回执可存在同一运行目录。 |

这轮只收拢现有职责：`runtime_interrupt` 负责会话与已验证进度，`runtime_replan` 负责修订任务/轨迹，执行器负责真实动作与回执，`execution` 负责统一证据读取和最终核验；未另建任务入口、状态机或代码副本。新增回归集中在 `Agent-Core/tests/test_continuity.py`，与原观察、动作、载荷、改令、完成核验测试一起验证。源码修复与离线回归不证明真实模型看清目标、物理飞行通过或安装版已经包含这些变化；主动取景的控制范围仍是上文记录的有界原地转向。

本批验证：首批 11 个独立缺陷测试在修复前全部失败，随后通过；设备命令回执分类问题另用相机/载荷/避障三种命令复现。最终新增用例共 30 项；相关大组 373 项通过，补充回执分类、规划异常和结果核验组 106 项通过（两组有重叠，不相加计数），Ruff 与两仓差异检查通过。补充组唯一警告来自既有“字符串 false 不能冒充布尔门控”的故障注入测试。未调用外部模型、未启动飞行、未生成或发布新桌面构建、未更新已安装五款软件；原素材、Runtime 和 Trash 未改动。

**观察闭环批量修复（2026-12-03）：** 本批在既有相机动作内复现 12 类问题，16 个回归组合用于覆盖它们，不把参数组合当作独立问题。

| 缺陷 | 当前修复与归属 |
| --- | --- |
| 其他模型角色或错误输出合同在飞行中可触发重观，结束时才被拒绝 | `observation.py` 的同一调用绑定检查用于实时采用和最终验收，先验证 execution_monitor、ObservationAssessment、输入/输出摘要及尝试次数，再允许调整视点。 |
| 动作目标与嵌套观察要求不一致时仍开始采图 | 采图前核对当前动作目标，旧目标不能启动新的观察。 |
| 回调返回了另一偏航量，仍被当作已完成所选动作 | 实测回执绑定请求偏航量、初始朝向、连续位置与时序；错误回执不能启动第二次采图。 |
| 新时间戳掩盖画面位姿仍朝向旧方向 | 将 RGB 绑定的 ENU/FLU 四元数转换为 NED 航向，与已稳定的目标航向比较；不只检查时间戳。 |
| 模型输入中的图像位姿、地图或飞行身份与采图记录不一致 | 每轮保留真实采图回执；最终核验逐轮对照记录摘要、图像摘要、位姿、地图和飞行身份，不能仅信重新计算过摘要的输入包。 |
| 最终核验固定允许三轮，忽略准备时更小的预算 | 使用该动作准备好的 maximum_views 上限。 |
| 转向后缺失恢复原朝向的回执，或恢复到另一原点，仍能通过 | 最终核验要求非零偏航后的复位与同一原朝向、位置连续性及末帧时序绑定。 |
| rounds 为 null 等损坏结构使结束流程崩溃 | 汇总和确认入口有界读取，标为观察未确认，不能崩溃或升级完成。 |
| PNG 的 CRC 错误抛出 SyntaxError，逃出图像错误边界 | 图像入口统一归为无效证据，保留任务结果与失败原因。 |
| 多相机环境按数组首项取相机，或可选相机退化阻塞健康主相机 | 根据 RGB 位姿里的 sensor_id 选择唯一对应来源；整体运动就绪和该传感器健康检查继续生效。 |
| 首张图未等待稳定，只有重拍等待 | 在已获准原地转向的动作内，首帧也经相同稳定控制；无转向权限的连续控制模式不被新增控制者接管。 |
| 安全刷新后的第二次改令探针已收到消息，旧观察仍继续运行 | 该探针立即抛出原中断，回收观察协程，旧动作不能再采纳模型结果。 |

新旧照片是否真正包含所需细节仍由实际模型与真实场景验收；这里证明的是证据和控制对应关系。候选仍只有原地 hold/left/right/center，没有新增横移或绕建筑视点。首帧稳定、转向、复位继续共用原执行器与安全循环；观察逻辑、记录、执行和最终核验四处职责保持一致。旧的多轮回执若没有各轮采图来源，不能补造证据后升级为通过。

额外核对配置引用后，修正 Universal 交接文件指向错误目录的问题，并移除 LAB 清单中不存在且无消费者的 closedLoopContract 声明。新增版本清单引用存在性回归，先复现 LAB 悬空路径再修复；未把空缺合同伪造为已实现。前述 12 类观察缺陷不包含这些命名迁移或声明修正。

本批验证：Agent Core 观察/记录/改令/执行/完成/决策管线组 411 项通过、3 项因本机没有 Runtime 的 sdformat14 跳过；产品配置、后端授权、schema、Runtime 打包和管理器组 496 项通过、1 项 Linux 符号链接替换测试跳过，另有 8 个子用例通过。最后修复 LAB 悬空声明后，版本引用、前端目录、后端授权与 Runtime 组 74 项复验通过（与前述组重叠，不累计）。合并 schema 的 URN/嵌套引用与生成一致性、前端 TypeScript、57 个 Rust 静态嵌入路径及 Ruff 均已检查。仅使用离线替身，没有调用真实模型、运行仿真或实机；不能据此宣称“看看”视觉准确率或安装版验收通过。

**模型能力跨 Runtime 的一致性：** 第四批修复桌面连接的 `supports_image_input` 未传到 WSL 的缺口。`runtime_manager.py` 将本次连接声明写入原有一次性会话文件的 `<PREFIX>_SUPPORTS_IMAGE_INPUT=true/false`，`model_harness/model_port.py::ProviderSettings.from_env` 优先读取严格布尔声明。明确 false 可以覆盖旧 OpenAI 名称推断，明确 true 可以支持已声明能力的新模型或自定义兼容服务；协议兼容本身不授予视觉能力。没有显式声明的独立 CLI 保留原有默认行为，此处不宣称已经移除所有历史名称推断，也不修改模型目录或 Windows 持久环境。云端局部视觉导航同时要求执行策略允许供应商、所选连接支持图像；本地策略继续依据自身 `perception-encoder` 判断，不能与云端能力混用。

**持续模型控制的真实路径：**

`perception.py` → `RuntimePerceptionFusion` / RGB 编码与传感器注册 → `EventDrivenIndoorNavigationCoordinator.schedule/poll` → `LocalPolicyPort` 或结构化模型端口 → `TextNavigationDecision` → `NavigationControlDirective` → `body_control_intent_for_pilot_control` → `evaluate_runtime_local_safety` → `RuntimeLocalSafetyCommand` → `checkpoints.py::_dispatch_motion_or_brake` → MAVSDK NED 设定值 → `ControlApplicationRecord`。

- `_model_cycle_trigger` 已有初始、周期、目标改变、动态障碍与无进展触发；目标变更现可优先触发新判断，不再等待旧的周期时刻。动态/停滞事件继续限频，降落和终止阶段不重新调度驾驶。协调器异步推理，冻结输入及目标 epoch，结果返回后再次核对新鲜度、目标和感知健康。连续模式的四轴输出是前进、侧移、升降、偏航的归一化量，安全层将其转换并约束为物理速度/偏航率；候选路径选择是另一种兼容模式，两者不能混用。
- 目标坐标或语义 epoch 在推理/路径重验期间改变，`poll` 现会立即撤销旧控制租约、隔离旧工作并返回改令回执，不再等旧调用结束才撤销采用资格。运行中的线程不能强杀，因此旧工作实际退出前不启动替代推理；连续本地模型不并发改写时序状态，候选模式按既有接口复位传输。迟到的真实模型调用仍保存证据，动作永不重新采用；路径重验不复位模型连接。该修改避免旧意图继续授权，不承诺底层阻塞推理立即退出。
- 第四批进一步补齐模型端口层的迟到回执：`StructuredModelPort` 和 `FailoverStructuredModelPort` 在拒绝已作废连接的成功回包时，通过 `ModelInvocationError.model_call_record` 保留已完成调用。原导航 worker 与隔离工作回收路径接收该回执；不返回可采用产物、不更新当前 Responses 上下文、不额外调用备用模型。此前协调器能够保留替身返回的回执，并不等于真实端口抛错时也已经贯通；本次补充了真实端口、主备包装器与协调器的联合离线测试。
- 训练数据构建器排除 `superseded` 回执，不把作废请求编成监督标签；资格审计只将带明确改令原因、尚无调用 ID 的撤销事件排除于有效决策计数，真实迟到调用若没有正确关联仍报 `TRIAL_UNLINKED_LOCAL_POLICY_CALL`。撤销动作权限不等于删除调用证据，也不降低资格要求。
- worker 在启用 RGB 时选择新鲜帧并将实际像素送入模型；连续模式允许侧滑时的前视图像提供信息，`forward_rgb_can_inform_control` 不要求其一定与运动方向一致。因此“相机/运动方向检查”不能解读为已经对准任务目标。局部输入含状态、几何、目标方向、阶段、车辆/负载等；目前没有完整的“目标建筑是否看清、还缺哪个视角”的任务观察状态。
- 连续模型授权分支确实把通过安全判断的 ENU 速度转换为 NED 并发送，再记录对应模型调用、观测、命令、原始期限和传输接受时刻。模型 hold/过期会撤销运动授权并在实测位置制动保持，这与 checkpoint 的辅助 hold 不同。`ControlApplicationRecord` 证明命令已发送/被传输接受；还要与后续遥测和感知对应才能证明实际效果。`gazebo_adapter.py` 已消费这些记录核对控制参与与期限，应用时应复用该证据链。
- `request-new-scan` 当前走非运动决策，清除路径/四轴授权并建立有界 hold；未看到它在这条链上自动生成目标取景、转向扫描和重新观察流程。需要把这个意图接入任务观察调度，而非只换一条原因文字。
- 模式必须分开：独立航迹控制没有局部模型控制；影子模型不拥有运动权；连续本地策略才走四轴控制；有界混合衔接是独立仲裁来源。`LocalPolicyPort` 已支持 ONNX、连续观测历史、推理截止时间与包资格，外部小模型可沿这条边界适配，但现有特征合同、传感器和输出形式必须匹配，不能仅改包名就视为可用。

**完整观察合同的剩余整理方向：** 普通“去大礼堂外面看看，完了回来”应生成“到安全外侧视点，观察建筑与周边，带回能说明所见的画面，再返回”的可确认计划。第五批已落实固定预算的 `ObservationRequirement` 和转向重观子流程；下表的完整实体/区域合同、横向视点和连续模型协同仍待扩展。无需用户填写相机角度、模型或阈值；“拍一张”“看看周边”“检查裂缝”分别编成不同目标，不默认承诺完整立面覆盖或缺陷检测。

| 职责/合同 | 基于现有代码的具体落点 | 必须表达的内容 |
| --- | --- | --- |
| 观察目标 `ObservationGoal`（拟定） | `contracts.py`、动作目录、`orchestrator.py` / `runtime_actions.py` 编译边界 | 稳定目标身份/候选区域、观察目的、地图已知程度、所需证据、允许视点区域、时间/动作预算；建筑实体与室外接近节点分别保存。 |
| 观察证据 `ObservationEvidence`（拟定） | 复用 `recording.py`、传感器帧合同与相机动作回执 | 同一任务/目标 revision、曝光时间、图像摘要、传感器、内外参、光学位姿及其来源/不确定性、质量与遮挡信息、语义判断和依据。ACK 不填充图像证据；语义置信度须经过独立样本校准，不由模型自报概率直接放行。 |
| 观察过程 | 先作为 `runtime_actions.py` 的复合动作职责整理，必要时抽出单一内部观察协调器；不另建用户任务入口 | 接近→稳定取景→采样→评估→接受或有界换视点重观。目标不在视野、遮挡和模糊触发旋转/移位；通过现有控制授权或替代计划执行，不从观察器直接写 MAVSDK。只重做未完成观察，保留已完成动作。 |
| 局部驾驶/规划 | `LocalPolicyPort`、`perception_runtime.py`、`runtime_safety.py` 与原执行器 | 高频小模型持续用真实观测提出动作；高层模型持续维护目标、观察结论与战术调整。轨迹输出模型先经有界轨迹适配与跟踪，不能把多项式系数或姿态/推力伪装为四轴速度。 |
| 结果核验与展示 | `verification.py`、`execution.py`、Core 任务记录和 UI 投影 | 分别记录观察证据是否满足、飞行是否完成、安全收尾如何发生；重观预算用尽后如实给出目标未确认，并按既定安全处置返回/降落。复用原线程与 revision，不增加第二套顶层状态机。 |

“看看”接受条件建议是：来源/时空绑定有效；至少有满足该观察目的的可用视图；地图关联与视觉证据足以支持目标判断；观察结果和未确认内容有对应帧；需要返航时完成实际返航落地。几何与来源校验不能证明视觉语义必真，模型文字也不能代替图像。对看不清、认错相似建筑和遮挡应保留 uncertain/reobserve 分支。

### 借鉴外部自主飞行工作的选择

用户于 2026-12-03 明确要求调研浙江大学高飞团队及相关成熟工作，利用小模型形成陌生环境中的自主感知与行动能力，与持续高层任务推理协同。下表核对的是论文、作者项目页和仓库的公开状态；论文指标属于作者的设备与实验，不是 DroneDream 测量结果。没有下载或运行外部模型，未取得的权重/实现不写成已接入。

| 工作与一手来源 | 已核实的能力/开放边界 | 对 DroneDream 的取舍 |
| --- | --- | --- |
| 高飞等： [Neural-Primitive](https://arxiv.org/html/2608.20948v3)；[作者仓库](https://github.com/ZhitaoLiu/neural-primitive) | 紧凑模仿学习局部规划器，约 0.355M 参数、1.38 MiB 模型存储；点云与运动/目标状态输入，输出多项式系数。所查仓库为展示页资源，未确认训练实现与权重发布。 | 重点跟踪其轻量局部轨迹设计；不能把展示页当可导入模型，也不把模型文件大小当运行总内存。 |
| 高飞等： [Safety-Shielded RL](https://arxiv.org/html/2602.08653v2) | 深度与本体状态驱动策略，输出姿态参考和归一化推力，配合 HOCBF 安全修正。所查论文与作者页未确认可用代码/权重入口。 | 借鉴“学习策略＋确定性安全修正”；动作空间与现有机体系速度不同，首轮不替换 PX4 控制接口，论文安全结论也不直接继承到本项目。 |
| 高飞等： [Monocular RGB + 3DGS](https://arxiv.org/html/2512.17349v1) | Actor 使用 RGB 与本体/目标状态，时序策略通过 3DGS、域适配与随机化训练；Critic 可用训练特权深度。所查一手入口未确认训练代码/权重。 | 与现有高斯相机和物理场景对应：外观、碰撞、相机配准后用于训练和验证；Actor 与评估/训练真值隔离。RGB 导航并不自动具备建筑语义识别。 |
| 高飞等： [Learning Agility Adaptation](https://learning-agility-adaptation.github.io/) | 学习敏捷性与传统轨迹规划结合；项目页仍标注 Code coming soon，链接指向团队主页。 | 适合研究按感知与障碍调整速度/机动性，不据此宣称有现成策略包可用。 |
| 浙大 [EGO-Planner / EGO-Swarm](https://github.com/ZJU-FAST-Lab/ego-planner) | 开源几何局部规划，非神经小模型；作者推荐 EGO-Swarm，并提供 ROS 2 分支入口；所查仓库为 GPL-3.0。 | 作为已观测局部地图的规划对照与潜在教师；具体分支、依赖许可和 ROS 2/PX4 接口在实际引入时固定，不能把其仿真器整体替换本项目。 |
| 天津大学 [YOPO](https://github.com/TJU-Aerial-Robotics/YOPO)；[MIT LICENSE](https://github.com/TJU-Aerial-Robotics/YOPO/blob/YOPO-Simple/LICENSE)；[推理入口](https://raw.githubusercontent.com/TJU-Aerial-Robotics/YOPO/YOPO-Simple/YOPO/test_yopo_ros.py) | 实际公开训练/推理代码，README 提供预训练权重路径与部署说明；本轮未下载验证权重。深度/状态输入，预测轨迹终端状态及评分，再生成位置/速度/加速度指令。它属于天津大学团队，不能归给高飞团队。 | 作为首批可复现的小模型候选：先离线/影子比较，再适配有界轨迹提案。要处理 ROS 1→现有 ROS 2、NWU→ENU/NED、深度单位、相机 FOV、机型动力学和耗时；不能直接复用上游 ROS 飞控发布器。 |

陌生环境需要另外定义信息边界。当前 worker 加载语义碰撞/通行层；启用局部导航提供者、学习观测记录或独立航迹控制时，还会读取合格路线并初始化已知静态地图。因此当前代码存在传感器闭环也不能被描述为“纯陌生地图自主飞行”。建议保留三种明确验收范围：已知地图辅助；未知几何但有目标方向（策略只能得到机载观测/在线地图）；未知目标位置与身份（还需探索、语义检索、重观及记忆）。仿真器可以掌握完整世界用于渲染、碰撞和评估，运行策略不能偷偷读取未观测障碍、完整参考路线或目标真值。训练教师/Critic 的特权输入与部署 Actor 的可用输入分别留证。

具体实施顺序（尚未执行）：

1. **证据合同先行**：区分相机 ACK/产物/同步位姿，补观察目的和结果合同；回归旧帧、目标错配、视角背向、遮挡、模糊、只有 ACK 的情况，保证缺证据不会变成观察完成。
2. **打通一个观察闭环**：在同一现有会话中，从自然语言到目标取景、重观、结果和返航；重观利用原安全和执行接口，包含“到达附近但看错建筑”和“预算用尽后安全返回”的负例。
3. **并列比较现有局部策略、EGO 系列几何基线与 YOPO 候选**：相同传感器、可用地图信息、动力学与任务预算；先比较原始输出和接口转换，再进入独立仿真。Neural-Primitive 等待实际可用实现，先借鉴方法；不能用另一算法冒称复现该论文。
4. **验证真实影响与陌生环境泛化**：记录观测→模型决策→安全采用/修改→实际发送→后续遥测/图像；有界修改模型动作应改变可测飞行或被安全层明确拒绝。固定地图/场景种子划分，测试未知障碍、死胡同、相似目标、图像延迟/断流、途中改令、模型迟到和返航预算；同时报告任务/观察成功率、误确认率、碰撞、干预比例、有效模型控制间隔与端到端延迟，而非只比较推理毫秒数。
5. **证据通过后再整理实现**：统一观察帧消费者，抽出动作观察协调与局部策略适配，复用现有包/传感器/资格/回执合同。高层模型按周期和事件持续处理任务与视觉语义，机载小模型处理及时的局部动作，安全/飞控保持独立；不新增一套平行规划、执行、历史或安装入口。

### 无人值守的模型体系、参数共享与训练路线

用户于 2026-12-03 进一步要求从无人值守的最终形态反推模型体系：谁持续接收感知、维护任务认知和决定动作，单模型或多模型怎样选择，权重共享到哪一层，以及能力如何从预训练逐步建立。以下是源码核对与拟定方案，不是已训练完成的模型规格。

**现有训练与部署基础：**

- `Agent-Core/src/dronedream_agent_core/vision_training.py::build_local_vision_model` 使用共享视觉骨干，包含分割、视觉嵌入、通行性、场景与图像质量输出；`training/vision_initialization.py` 支持 LR-ASPP/MobileNetV3 的 COCO/VOC 分割预训练和 ImageNet 骨干初始化，记录来源和摘要。默认先冻结骨干 2 个 epoch，再解冻；这是训练配置，不代表本机存在一份通过任务验收的对应权重。
- `training/causal_policy.py::CausalPilotPolicy` 是观测编码器、GRU、控制融合层及模式/四轴/风险输出头。`scripts/train_ensemble.py` 分别训练导航、精细机动、恢复三种权重；相同网络结构不等于共享参数。`initialize_sensor_encoder` 支持复制观测编码器/GRU 初始化新专家，复制后仍独立训练，不是绑在一起的共享权重。
- 按 `training/control/baseline.json`（64/64/128 宽度、139 维视觉特征）与当前特征常量静态核算：历史行宽度为 939，单个控制专家为 **128,265 参数**，FP32 纯参数为 **513,060 字节**，三个专家共 **384,795 参数**。不含视觉骨干、独立顾问、部署缓存/激活或导出文件开销，也不是当前安装包实测。基线的 16 行历史只表示短期控制记忆；GRU 从本次有界窗口重新编码，视觉特征在时序编码后拼入，尚非长程任务记忆或完整视频时序编码。
- `expert_routing.py::route_local_experts` 根据语义工况选定一个运动专家及相关顾问；`policy_port.py::OnnxLocalPolicyBackend.infer` 读取同次视觉特征、执行选定策略，再消费顾问。这是明确路由，不是训练出来的软混合专家网络，也不是三个模型同时向飞控写指令。
- `scripts/train_control.py` 已有基座权重、编码器迁移及 DAgger 数据入口；`training/dagger.py` 区分学生提案、教师纠正、选定动作和实际应用动作。`training/causal_ppo.py` 复制已有策略，冻结编码器、循环层、控制主干与风险头，只训练模式/四轴头及训练专用价值头；它不是全视觉网络端到端强化学习。`training/flight_environment.py::FlightReward` 从独立执行证据计算进展、阶段/任务、失败、耗时、能耗、动作变化和安全干预奖励，不接受 actor 自报成功。以上只核对实现，未运行采集、训练或资格验证。

**初步结构选择：少量模型协作，共用任务与世界记忆。** 高层视觉语言模型持续处理目标、观察、探索和战术；及时的视觉/几何编码与局部策略承担短时运动；确定性安全与 PX4 维持原边界。一个逻辑上的自主代理可以由若干网络构成，不要求只有一个权重文件。全端到端统一模型作为后续对照，不提前认定其必然优于可解释的分层基线。

共享应分清三个层次：复用同一预训练初始化、多个任务实际共用一组参数、部署时复用同次特征计算。前两者不会自动实现第三者，也不等于不同飞机共用运行记忆。拟定对照为：A 保留现有独立控制专家；B 共享观测/时序骨干并使用独立任务头；C 一个工况条件化策略。先固定输入、数据、计算预算和任务集合再比较。只有共享方案在精细机动、恢复、尾部延迟和泛化上不退化，才将它作为整理依据；避免为节省很小的控制权重引入更复杂的路由和训练耦合。

同一架飞机内，先复用已经有的共享视觉编码，评估导航/精细机动的时序骨干共享；恢复策略与独立动作风险顾问先保留各自边界。共享骨干的语义识别误差可能同时影响控制和评价，独立几何/时序安全证据不能被一个共享的神经风险分数替代。高层语义模型与快速控制模型先分开权重、调度和期限，通过目标、观测证据与状态联系；不把大模型推理阻塞加入快速控制周期。

不同飞机可部署同一份合格通用权重，每架仍保有自己的历史、任务、定位、标定和控制权限。机型差异通过明确的动力学/载荷条件与输入输出适配表达，并继续遵守现有精确机型/传感器资格绑定；不能由共享模型推断跨机型已经可飞。四旋翼与固定翼/VTOL 不直接共享未经适配的动作头。单架机飞行中的经验先更新在线世界/任务记忆；权重更新在离线训练和验证后发布，不边执行边无资格地改变控制器。

**规模选择是试验预算，不是预定能力：**

| 部分 | 第一轮候选范围（拟定） | 决定依据 |
| --- | --- | --- |
| 局部控制网络，不含视觉 | 现有约 0.13M 基线；必要时比较约 0.5M、2M 的候选 | 长时闭环成功、恢复/精细控制、欠拟合与数据覆盖；扩大网络需修改并验证结构，不能只改模型包标识。 |
| 快速视觉编码 | 先核对现有 MobileNetV3 多头网络的真实参数和目标设备耗时，再对比约 3–20M 的候选 | 可见性/质量、运动与障碍感知、分辨率、时序历史及端到端控制效果；视觉特征数不等于模型参数数。 |
| 机载语义/任务模型 | 复用约 0.5–3B 规模的开放预训练候选，按硬件预算筛选 | 建筑/目标理解、探索和重观、记忆利用、长程任务与误确认；此范围不保证能力或实时性，也不表示已选定底座。 |
| 训练教师/离线评价模型 | 可使用更大模型或几何教师，不受部署同一规模约束 | 合法来源、可核验标签、示范实际执行与学生可见输入；训练特权与部署信息边界分开。 |

必须分别报告总参数、每次激活参数、纯权重字节、峰值内存、图像/历史长度、预处理与排队、推理和发送的 p50/p95/p99、连续功耗与热降频、超期比例。FP16 权重约为参数量乘 2 字节，4 bit 纯权重理论约乘 0.5 字节，均不含量化元数据、缓存、激活与运行库；不能把磁盘模型大小当机载内存需求。在目标机载算力未选定前，不承诺固定参数量、频率或训练时长。无人工操控与无云连接是不同范围：本地应能完成其已声明的任务能力；云端不可用时若只能恢复/返回，记录为能力降级和原任务未完成。

**从预训练到任务能力的递进路线（待执行）：**

1. **固定数据与能力边界。** 统一指令、观察目标、曝光时间/位姿、机体状态、目标 revision、提议/安全修改/实际动作和后续结果。按完整地点/重建源/任务族/机型分训练、验证、最终测试，不能将同次飞行相邻帧或同一场景的高斯/网格两种渲染拆到训练和测试冒充泛化。现有 mission/source 分组继续复用并补足场景级覆盖。
2. **继承通用预训练能力。** 视觉骨干从现有合法预训练来源起步；高层模型复用开放视觉语言底座。先冻结骨干训练必要输出或适配层，再小步解冻与保留通用数据回放。预训练分割不等于会认“大礼堂”，通用 VLM 不等于会飞；各自增加领域与动作监督。兼容的无人机动作预训练可作对照，机械臂动作权重不能直接当无人机控制器。
3. **领域感知与短时驾驶。** 使用已配准的真实素材/仿真视图，训练遮挡、模糊、目标对应、局部几何和时序变化；逐步从稳定、转向、通行扩展到障碍避让、精细取景与恢复。用几何规划器或合格策略产生可核验示范，行为克隆训练当前控制网络。教师可以有训练特权，但部署学生只读许可观测；若教师依赖学生无法推断的隐藏事实，应补观测/历史或标注不确定，不能强逼学生猜出真值。
4. **让学生经历自己的偏差。** 在有安全约束的仿真中运行学生，用 DAgger 聚合偏航、临界遮挡、绕行失败等真实到访状态的纠正；同时保留学生提案、安全干预与实际结果。不要只学习完美路线，也不要把安全层代为修正后的成功全部算成学生能力。
5. **学习长程任务与受约束改进。** 给高层模型提供带帧证据的目标选择、重观、探索、改令、返航和不确定结果示范；将观察合同接入独立阶段核验，再用现有 PPO 小范围改进控制头。任务、观察质量与安全分项度量；不会因为更快靠近坐标或自报完成而得到观察成功奖励。若研究联合视觉/控制训练，作为单独实验与现有冻结主干基线比较。
6. **压缩并重新闭环验收。** 有能力的教师/多专家可蒸馏为更小的条件策略或共享骨干，量化与导出后重测。比较整段任务、误确认、碰撞/干预、恢复率、有效模型控制间隔、延迟、能耗与断网表现；固定最终留出集，不用它选 checkpoint。先离线与仿真、再按另行批准范围进入硬件验证，权重通过原模型包/资格/版本机制部署。

架构借鉴还包括 [GR00T N1](https://arxiv.org/html/2503.14734v2) 的视觉语言模块与动作模块联合训练、机体专用输入输出映射，以及 [SmolVLA](https://huggingface.co/blog/smolvla) 的 450M 规模预训练 VLA 和异步推理设计。它们的主要验证对象是操作机器人，不能当作无人机权重或飞行验收；作用是比较“共享表示、动作适配、分时推理”的设计。学生在自身状态分布中收集纠正的依据可参照 [DAgger 原论文](https://arxiv.org/abs/1011.0686)。外部论文不证明当前 DroneDream 已完成这些训练阶段。

### 证据等级

- **已读代码证据**：以上入口、状态、哈希/坐标校验、遥测检查点、相机动作和落地门已从当前工作区源码核对。
- **2026-12-03 源码修改回归**：相机证据、独立相机坐标、记录线程、深度上下文、动作回执和多模态数据集组 163 项通过，3 项实际 SDFormat 解析集成测试因 Windows 环境缺少该 Runtime 依赖而跳过。运行管理器、深度上下文和训练执行生命周期组 120 项通过后，另 4 项补齐工作区测试用 ONNX 依赖后复跑通过；相机/载荷/执行边界与完整性组也通过。前端相关三组 17 项通过、1 项需要外部真实回放记录的既有测试跳过；TypeScript、ESLint、Ruff 和前端生产构建通过。测试使用合成输入，证明这些软件边界，不能替代自然语言或飞行验收。本轮未发布新版本，也未更新已安装五版。
- **同日第二批实现回归**：准备管线、执行完整性、完成模型输入与运行管理组 62 项通过；新增结果合同/运行监控组 15 项通过，覆盖中英、模型拒绝/不可用、成功、旧记录和错误任务绑定；感知、观察边界和生命周期组 156 项通过，包含推理/路径重验中坐标或 epoch 改变、撤销旧租约、禁止并发替代与保留迟到回执；训练数据和模型资格组 35 项通过，覆盖作废事件不产生训练标签、不计为决策、迟到未关联调用仍拒绝资格。后端合计 268 项，前端任务会话组 35 项通过；TypeScript、ESLint、Ruff 与生产构建通过。生产构建仍提示既有大 chunk。使用离线模型与合成执行证据，尚未对自然语言飞行、真实视觉识别或安装版取证。
- **同日第三批实现回归**：图像、执行完整性、完成输入、多模态记录、结果合同与宿主组 117 项、生产准备/几何/重新审阅组 9 项通过；前端任务会话组 37 项通过。覆盖真实 PNG 字节进入模型端口与媒体编码器、输入冻结后文件变化、错误飞行/地图、无效图片、预算/能力限制、模型不确定和虚构引用、历史结果兼容及中英投影。TypeScript、ESLint、Ruff 和生产构建通过。模型响应均为明确的离线测试替身；没有在线视觉准确率、主动重观或真实飞行证据，没有发布或更新安装版。
- **同日第四批实现回归**：模型配置、端口与桌面桥接组 83 项，模型调用完整性、感知调度、观察证据、任务结果、运行状态和完成输入组 183 项通过；另 13 项定向复核通过，含部分重复检查。覆盖独立航迹/本地策略/云端导航与图像声明的组合、显式 false 覆盖旧默认、未列名及自定义视觉模型、非法能力配置、真实端口迟到成功保留回执，以及改令后通过主备包装器回收记录而不恢复控制权。Ruff 与差异检查通过；本批未改前端，未运行在线模型、飞行或发布安装流程。
- **历史运行证据**：29 个地图/机型配对和既有校园图试验仍以对应收据为准；其中多项明确 `natural_language_acceptance: false`。历史慕尼黑观景运行虽到达、返航、落地并对沿途帧做过模型描述，抵达时画面未充分显示目标建筑特征，不能改写为视觉认楼已经通过。
- **仍未验证**：本轮未启动 GPU、Gazebo、PX4、五个已安装桌面版或实机；未重新验证当前源码能完成示例任务，也未证明连续视觉模型、发布包高斯外观或 FIELD 真机链在当前安装中可用。

## 3. 语言与本地化

- 首次启动统一使用英文，不按国家或系统区域自动切换。
- 用户可以在 Settings 主动切换中文，选择应持久化。
- 界面语言和对话语言是两条独立链路。界面、地图卡片和机型卡片跟随设置；AI 回复、澄清、计划和运行状态跟随本轮自然语言及会话最近明确语言。
- 中文任务使用中文地点、建筑和机型名称；英文任务使用英文名称，即使界面采用另一种语言。
- Kumpula Campus 的中文名为“赫尔辛基大学昆普拉校区”；Chemicum、Dynamicum、Exactum、Physicum 分别显示为化学楼、气象楼、信息科学楼、物理楼。

## 4. 地图导入契约

地图导入采用逐项弹窗，而不是点击 Import 后立即打开一个无上下文的文件选择器。导入契约管理以下四组内容：

| 组 | 内容 |
| --- | --- |
| Map scene | 可加载的场景或完整地图包，例如产品支持的 `.ddpkg`、`.zip`、`.sdf`、`.world`。 |
| Models & textures | 场景依赖的模型、材质、纹理和资源目录。 |
| Places & entrances | 建筑、设施、别名、用途、入口、出口、门号和交接点。 |
| Navigation network | 可通行网络、坐标绑定、限制区域和路线语义。 |

每项在前端只显示图标、短标题、已选文件和状态。等待为空圈，上传处理中旋转，文件收到后打勾；文件选择器按该项限制格式。上传成功只表示文件已经接收，不能和解析、资格检查或飞行成功混为一谈。取消选择保留上一份文件。AI 生成缺失材料必须由用户主动触发并明确消耗其额度。

完整地图包已经包含的依赖不重复索取。必要文件、数量、可省略项和组合关系留在导入契约中，不把工程说明段落塞进前端。

## 5. 地图预处理与地点语义

导入或升级地图时，应一次性建立可复用的地图索引：

- 逐栋识别建筑或设施，保留英文名、中文名、别名、真实地址、用途和部门。
- 记录全部有来源的入口、出口、门号、入口用途和室外交接位置；一栋多门不得压成一个点。
- 区分一栋建筑的分块、共享市政记录和真正独立的建筑。
- 建立物品、服务和地点之间带依据的候选关联，用于理解“去拿化学仪器”一类表达；关联只用于候选推断，不能伪造库存事实。
- 检查入口或交接点确实属于对应建筑，检查建筑到点的连线不会穿过自身或邻近建筑，并验证无人机三维可达性。
- 没有真实入口来源时，只能称为室外立面交接点，不得冒充已测绘门位。
- 后续导入新地图时，逐点、逐路段记录坐标、来源、置信度和其实际证明的事实；普通几何存在不能自动证明某条纹理是道路。路线端点必须与节点坐标吻合，全部任务点必须进入同一连通路网，并全图检查断路、重复边、自交、抖动、穿楼、穿树、越界和无任务意义的校外延伸。旧的本地解析流程继续作为离线、低预算底座；用户主动启动深度解析且给出预算后，可按疑点调用 OpenStreetMap 等可持久化数据和 Google Places、Routes、Roads 官方接口做在线复核。Google 结果只作有期限的建议，不能直接写成永久地图事实、绕过人工/独立证据或单独授予地图资格；凭据、网络、额度或服务失败时必须保留完整本地结果并正常降级。

当前正式内置目录包含六张地图：Kumpula Campus、Meilahti Hospital Campus、Kalasatama Waterfront、Vuosaari Harbour、Suomenlinna Sea Fortress 和 Uutela Coastal Forest。机场、竞技场、campus、诊所、酒店、office、triple-h 等旧 Open-RMF 演示资产不能因历史数据库残留或可生成预览而重新列为当前可用地图。用户上传的资产需保留，但“已收到”不等于“已具备当前自然语言任务能力”。

当前六机型×六地图的正式执行矩阵开放 29 个精确配对：X500 Depth、X500 Front LiDAR、X500 Gimbal 和 Standard VTOL 各覆盖六张地图；Quadtailsitter 覆盖 Kumpula、Kalasatama、Vuosaari；Tiltrotor 的多旋翼地图模式覆盖 Kumpula、Vuosaari。每个开放项绑定当前地图包、当前机型包、PX4 airframe、传感器、实际路线、参考轨迹、运行输入及真实 PX4/Gazebo 往返收据。Quadtailsitter 与 Tiltrotor 均带实际前向彩色和深度传感器；Tiltrotor 使用真实机体、竖直旋翼和 Standard VTOL 4004 多旋翼分配器，固定翼转换另行验收。其余七个组合继续不可选，不能从模型可加载、其他地图通过或非发布变体继承资格。

新增五张地图使用赫尔辛基开放数据的正射影像、建筑登记轮廓、道路、树木和生态网络，以 EPSG:3879 转换到各地图局部 ENU。地图卡片、Gazebo 场景、碰撞和规划必须来自同一份地图包。建筑轮廓应保留凹部、小建筑与庭院；建筑高度不能按飞行高度上限截断。有可匹配的官方实测高度时使用实测值，其余明确保留估算来源。道路投影交叉不证明桥梁、隧道在同一高度连通；缺少高程时不能自动连接。

整图复核撤销此前“41/41、411/411 个建筑均有完整交接语义”的表述：旧生成器把远至数百米的道路节点绑定为建筑交接点，且代表性飞行不能证明整张地图完整。只有具备来源、实际接入通道和可达路线的地点才能成为交接点；附近道路点不能冒充门位。逐栋检查不能仅统计已有记录，还须对照官方登记、影像和地表数据查漏，并区分不同时期的施工、雨棚和桥面，不能盲目合并旧轮廓。

复核时发现 Kumpula 已安装资源包为 85 个建筑体、562.5 × 562.5 米，而旧前端预览仍为 42 个建筑体、500 × 500 米。预览生成器现支持直接读取已准备的运行包，并校验所读文件摘要，复用其建筑、树冠、道路、底图及边界。五张新地图的修订候选补入 HSY 2024 实测地表与树冠轮廓；它们仍有高程、桥隧和入口依据缺口，尚不能当作整图通过或替换正式已安装资产。Gazebo 可加载、页面可旋转、几何测试通过均不等于完成全地图自然语言物理任务验收。

整图修订候选中，五张新地图共保留 462 个建筑体；按当前官方登记轮廓复核，毫米容差外没有轮廓遗漏，其中 325 个匹配到官方实测高度，其余保留明确估算来源。Kumpula 补入一处小建筑和一处附属轮廓后为 86 个建筑体。五张新地图的 9,679 条路段和 Kumpula 的 1,332 条路段全部经过实际规划器、0.76 × 0.6 米机体包络及 0.8 米额外净空检查。路段净空通过不能代替建筑接近关系检查；最近道路可能隔着邻楼、树冠或未观测地表。生成器逐栋尝试其他附近路段，只有建筑边界到交接位置的连接无阻挡且落在观测地表才绑定，保留实际连接线，仍不把它称为测绘门位。

这次几何修订仍未通过正式飞行验收，不能替换正式包或声称地图完整。五张新地图共有 250 个几何接近关系成立的建筑、212 个缺少已证实接近通道的建筑：Kalasatama 108/110、Meilahti 62/97、Suomenlinna 28/154、Uutela 1/33、Vuosaari 51/68；保留的 250 个接近点均与默认起飞节点连通。另有 49 处桥隧高程待核实。137 个未匹配实测高度的建筑体中，136 个在当前登记记录中缺少 VTJ 和 RATU 关联编号，不能按最近建筑猜测身份或把层数估算改称实测值。Kumpula 修复两处绕行连接，仍有 22 个旧交接点未连通。缺口包括地面或树冠边界下的净空不足、不同连通区域以及实际入口资料不足，不能把地图空白当成可通行证明。现有正式包的代表性飞行回执不能继承给这些修订候选。

树冠碰撞、传感器视觉和前端预览使用同源轮廓；登记树木的碰撞体同时具有视觉体，避免传感器看不见实体障碍。生成网格在微米整数网格上三角化，消除小数共线点产生的退化面；光学解析以局部坐标计算面法向。森林地图保留完整树冠边界，按网格分块建立空间索引；完整 Uutela 候选约 75.6 万三角面，本机编译约 51 秒、峰值内存约 713 MB，225 条跨图射线查询约 0.47 秒。这是静态几何性能测量，不是实时传感器或飞行验收。

官方 Service Map 的 72 条范围内入口记录作为二维语义锚点保留，按原始入口和服务单位 ID 关联；没有实测高度和交接验证，不把它们变成三维飞行目标。VTJ 建筑编号保留原文，内部实体 ID 使用契约要求的小写。路线长度从最终节点坐标计算，微小连接段不能因毫米四舍五入变成零长度；建筑身份应绑定其接近节点，而不是让自然语言解析跳到建筑中心。

Kumpula 同一高程的已观测道路、空地先求并集，再计算净空，避免把图层内部接缝误判成障碍；不同高程不合并。绕行可通过连续地面三角网寻找，但仍必须经过实际三维规划器的完整机体净空复验。城市细分碰撞体和港区的大范围软高度偏好采用自适应索引分辨率，保留完整原始几何及独立碰撞检查精度，避免沿用小校园索引规模导致地图加载失败。

复杂轮廓的距离查询使用缓存的完整边数组批量计算，保持原顶点、庭院、符号距离和连续净空规则，不以栅格化或简化障碍换取速度。已确认各高度均受限且平面不连通的准备任务记录实际地面缺口，不再反复耗尽三维网格搜索；这属于离线资产准备，不是让运行中的任务遇错立即终止。六张候选的包内摘要与资源引用、三维弹窗、Gazebo 场景加载及 152 项聚焦回归通过，未完成安装版自然语言往返、返航和落地验收。

地图包内网格路径使用 SDF 引用中的准确大小写，不能继承 Windows 旧目录项的大小写后让 Linux Runtime 找不到文件。打包只收录当前世界引用的网格。Kumpula 预览只绘制一层地面，并按真实底图边界裁切显示边缘建筑、树冠和路线；完整源轮廓及运行碰撞数据仍保留，不能为改善预览而删掉边界外建筑部分。

### 实景城市资产构建边界

`tools/helsinki_photogrammetry.py` 从 City of Helsinki 的 2024 年 3D Tiles 数据集选择瓦片，默认遍历最细叶层，保留来源哈希、RTC 中心及层级变换。参数 `error=0` 表示选择叶层，不代表零几何误差。`tools/build-city.py` 在 Blender 中解码纹理网格，以双精度完成 ECEF 到本地 ENU 的转换，再生成同一裁剪几何的 GLB、Gazebo OBJ 和碰撞资源。分块模式逐块导出、释放网格，不把整座城市同时载入内存；嵌入的原始摄影纹理按原字节保留，不重复 JPEG 压缩。小范围整体与分块构建的 98,850 个三角面、碰撞 OBJ、地表采样和纹理字节已对照一致。`tools/render-city.py` 重新导入 GLB 后生成多方向证据；离线渲染耗时不能称为仿真帧率。

这些构建工具的输出不是已验收地图。新网格启用前，必须完成原点及高度基准核对、起飞点与道路高度迁移、实际网格碰撞和规划覆盖对齐、相机观测及运行性能验证；旧地图的飞行验收不能继承。地表最高交点可能是屋顶或树冠，不能当作裸土地形，也不能把缺测点补成可飞空间。摄影测量中的破洞、反射面及动态物体重建残影必须明确处理，不能用虚构几何掩盖。

原始数据与构建中间产物存放在工作区 `Caches/maps` 和 `Build/CityMaps`；用户安装的数据仍只由产品资产与 Runtime 管理器更新。公开数据的采集年份与文件下载时间分别记录，2024 年数据不能标作当前实况。来源：[Helsinki 3D](https://www.hel.fi/en/decision-making/information-on-helsinki/maps-and-geospatial-data/helsinki-3d)、[2024 mesh tileset](https://kartta.hel.fi/3d/mesh/Helsinki_2024/tileset.json)，署名 City of Helsinki，CC BY 4.0。

2026-11-14，Uutela 的 3,560 个最细源瓦片已取得，源清单位于工作区 `Build/CityMaps/uutela-coastal-forest/source/source.json`。完整 GLB/OBJ 转换尚未完成：输出增长时 Q 盘空闲降至约 4.6 GB，已停止该 Blender 构建，未改动 NAVA 训练。未完成的 2,594 个生成文件共 2,502,323,115 字节已集中到 `Pending-User-Deletion/Uutela-incomplete-build`，移动前后文件清单、数量、字节数一致；原始瓦片继续保留。后续构建须先解决临时空间，不能把该批中断输出当成完成场景。

Kumpula 的 480 × 500 米实景试验片区包含 940,850 个三角面。Gazebo 的 OBJ 必须带完整法线，SDF 显式绑定每块摄影纹理的 PBR albedo、白色 diffuse 与非金属参数；补齐这些材质字段后，实际相机画面不再是黑色剪影，尚未以单因素测试归因到某一个字段。2026-11-13 在 RTX 4060 Laptop 的 D3D12 渲染器下完成 300 秒测量，同时取得 1280 × 720 RGB 与 640 × 480 depth，各 6,003 帧，约 20 Hz、实测时间倍率约 1.0。但进程组 RSS 总和从约 1.09 GiB 持续增长至 2.79 GiB；共享页可能重复计数，这个指标不是独占内存或显存。当前结果未通过长期稳定性判断，正式渲染器默认值没有据此更改。这是独立静态场景、传感器与落球碰撞试验，不是 PX4 或自然语言飞行验收。

后续各 120 秒的隔离测量中，单独 RGB 与单独 depth 均维持约 20 Hz，但进程组 RSS 的线性增长分别约为 2.81、2.97 MiB/秒，因此不能把增长仅归因于深度相机。llvmpipe 在 640 × 360 RGB、320 × 240 depth、请求 10 Hz 时未出现同类持续增长，但仅取得约 1.76 Hz 和 0.176 时间倍率；该次测量同时存在资产构建负载，不是与 GPU 的严格性能对照。[Gazebo 上游问题 2873](https://github.com/gazebosim/gz-sim/issues/2873) 报告了相似的 WSL/D3D12 现象，尚不能替代本项目的根因定位或稳定性修复。

实景网格仍不等于高斯泼溅。当前公开下载的 3D Tiles 是带摄影纹理的三角网格；[赫尔辛基影像目录](https://kartta.hel.fi/paikkatietohakemisto/pth/?id=9) 对部分原始影像提供按需申请方式。六区完整多视角照片、相机内外参和再分发许可尚未取得；现成网格、正射影像或未配准街景不能冒充这些训练输入。高斯颜色层接入后仍须与实际碰撞、深度、传感器外参及时间戳对齐，且必须验证模型实际收到该帧，不能仅替换地图预览。

`tools/city_gaussians.py` 将实拍纹理三角面转为表面高斯，采用几何边长与纹理像素共同约束的细分，并按 GPU 像素中心约定采样 UV。它属于网格派生高斯，不是从原始多视角照片训练的 3DGS，不恢复源数据缺失的细节。`tools/pack-gaussians.py` 使用固定版本 SplatTransform 生成空间分块与多级 SOG；`tools/simulators/render-gaussians.mjs` 用固定版本 PlayCanvas 和隔离 WebGL 相机记录真实像素、视场角、加载量、GPU、帧时间及图片摘要，不操作用户桌面。网格分块相机当前只针对固定的小范围测量轨迹选择可见块，尚不是产品内任意航线的动态加载器。

2026-11-13 的 Kumpula 原生 3840 × 2160 同机位近景对照表明：市政网格本身已有墙面模糊、窗框起伏和树冠重建缺陷。220 × 200 米附近试验区的 6,317.9 万个表面高斯打包后约 1.046 GB；该视角实际加载约 790 万个高斯，在 RTX 4060 Laptop 的 D3D11 下测量 30 秒约 60.03 帧/秒，下载资源约 229 MB，未记录 WebGL 错误。但近景质量仍不满足用户要求，且该批资产早于新增纹理像素约束与 UV 像素中心修正，不能称为最终高精度成果或安装版 AI 相机验收。相关证据位于 `TestRuns/scenes/cities/kumpula-campus/quality/`。全 Kumpula 500 × 500 米最细层另已生成 1,981.97 万三角面、1,469 个视觉分块；源数据上限不会因全图构建而消失。

补充实拍来源包括 Aalto University 的 [Kalasatama 摄影测量与地面激光扫描数据](https://zenodo.org/records/7599228)：2023 年发布、CC BY 4.0、约 3,000 万面与 50 张 8K 原始 PNG，作者 Arttu Julin、Toni Rantanen。下载使用发布者 MD5 校验，下载过程的单个解包项另核对 ZIP CRC；分项通过不代替整个档案校验。`tools/import-obj.py` 用磁盘索引与空间分块保留原始面及摄影纹理，明确记录源单位和地理变换未确认。伴随的 [ETRS-TM35FIN 点云](https://zenodo.org/records/5578198) 覆盖当前 Kalasatama 地图的一部分，可用于配准核对；不能把局部数据宣称覆盖六张地图。芬兰文物局另公开了 Suomenlinna Rantakasarmi 的扫描记录，但本机模型下载尚未成功，不能列为已接入资产。

Aalto 原模型的 50 张 8192 × 8192 纹理解码为 RGBA 后约 12.5 GiB，尚未计入 mipmap。空间纹理模式按连续 UV 区域复制原像素、重排图集并精确转换 UV，不缩小图片、不减少三角面。边界重复像素保持原有 clamp 与双线性采样，mipmap 根据新图集重建；不能宣称所有缩小级别逐位相同。原始 PNG 及摘要仍保留，输出图集记录对应来源；空间模式的原像素采样、UV 方向、边缘与共享面测试已通过，整场景显存及运动相机仍须实测。

Aalto OBJ 与伴随点云的配准试验采用分散在整个 LAS 文件的 512 组记录，共 786,432 点。按 0.0254 比例假设求得刚体配准后，98,304 个留出点到最近网格采样平面的绝对距离中位数约 1.73 cm，90 分位约 9.30 cm；最近三角形质心距离中位数约 13.47 cm。该结果支持候选变换，但点云可能参与过源网格制作，不能称为独立测绘精度、官方单位证明或飞行资格；城市瓦片与 LAS 的垂直基准、跨数据源接缝仍未完成核对。

照片训练的新增来源采用 [Mip-NeRF 360 Garden](https://jonbarron.info/mipnerf360/)，数据许可由 [SMERF 数据页面](https://smerf-3d.github.io/) 明确为 CC BY 4.0，署名 Jonathan T. Barron、Ben Mildenhall、Dor Verbin、Pratul P. Srinivasan、Peter Hedman。它是独立的建筑庭院实拍场景，不是赫尔辛基城区；采集年份及米制绝对尺度未确认。`tools/acquire-photos.py` 从发布方 ZIP 按范围提取 185 张 5187 × 3361 原片、对应四分之一尺寸图及 COLMAP 标定，逐项核对 ZIP CRC 并记录 SHA-256，没有下载无关场景。当前已训练到持久化检查点 step 11999，保留参数、优化器和随机状态；按用户 2026-11-14 的进一步要求，GPU 训练、渲染与性能测量均等用户明确通知后再启动，不能在 NAVA 完成或显卡空闲时自行恢复。4 万步、400 万高斯上限的后续训练及原生分辨率最终评价尚未完成。

`tools/train-gaussians.py` 使用固定版本 gsplat 的 MCMC 策略，先训练完整视图，再混合原生像素裁块和完整视图。原生裁块先按完整传感器投影，再平移屏幕坐标进行光栅化；直接缩小传感器并平移主点会改变 gsplat 的视场协方差截断，已由实际 GPU 对照复现并修复。整图与局部图块的像素及反向梯度一致性检查通过。独立训练环境使用 `tools/requirements-training.txt`，不改变产品 Runtime。每八张照片留出一张，不参与颜色训练；发布者的 COLMAP 几何使用了全部视图，评价不应称为独立测绘验证。最终原生分辨率评价逐块累计全图误差，训练记录保留相机参数、归一化变换、来源摘要和恢复状态。该离线工具不直接替换已安装软件的飞行相机，后续需要独立完成真实帧传输、模型接收及碰撞/深度对齐。

离线相机已完成中间模型的实际传输试验：Garden step 5999 的约 193 万个照片训练高斯经 PlayCanvas 渲染，1297 × 840 原始 RGBA 通过本机 HTTP 传入 Agent Core 的 `ModelImageCache`、模型多模态请求和本地模型输入张量接口。`tools/simulators/benchmark-photos.py` 对同一帧进行原始像素与 canvas PNG 一致性比较，并保存相机姿态、帧序号、源文件与实际模型输入摘要。一次使用项目专用凭据的 GPT-4.1 调用实际识别出圆木桌、花瓶、桌下球、砖墙与门等可见物体，证据位于 `TestRuns/scenes/photos/garden/camera-delivery/`。这证明离线照片高斯画面能进入现有模型接口；尚未执行本地小模型推理，也未接入安装版传感器、Gazebo 时钟、米制碰撞和飞行控制。渲染帧率、实际相机交付帧率、模型推理频率必须分别报告，不能互相替代。

### 校园地图候选与实测几何

2026-11-14 增加 UIUC 与浙大海宁国际校区的来源调查，候选不加入已验收地图列表。优先做有真实几何和照片覆盖的小片区，再扩展校园；下载、几何导入、照片训练和飞行资格分别记录。

- **UIUC**：从 [Illinois State Geological Survey LiDAR 目录](https://clearinghouse.isgs.illinois.edu/data/elevation/lidar/)及其官方瓦片服务取得 Champaign–Urbana 2019 城市 QL1 数据，元数据标注 2019-04-16 采集、0.354 米名义脉冲间距。它比邻近 2020 县域 QL2+ 数据更密，但采集年份较旧，不能宣称当前校园实况。已下载校园中部瓦片 `1013_1253.las`，约 609.6 米见方、7,212,591 个点、216,379,182 字节，SHA-256 为 `11c488d767e21f786c45400d075785cc365106539e3288cc48ca74998422fde4`。源数据为 NAD83(2011) Illinois East / NAVD88 Geoid12B，水平和高度均为美国测量英尺；LAS point format 6 没有 RGB。发布者元数据说明无使用限制，仍保留 USGS、ISGS 署名、来源链接和采集日期。另取得 [I-GUIDE 的校园 2 × 2 千米 OSM 建筑与道路数据](https://platform.i-guide.io/datasets/64a3c33c-7361-46d5-aea1-b24cfbfb6347)，遵守 ODbL；建筑文件是合并多部件几何，不能据其记录数统计校园楼栋或编造楼名。
- **浙大海宁国际校区**：试验片区为图书馆、钟楼与求真湖沿岸。[官方校园地图入口](https://coc.intl.zju.edu.cn/zh-hans/campus-map)提供 WMS 斜视地图；[官方云看校园报道](https://www.intl.zju.edu.cn/zh-hans/news/16718)链接的[全景导览](https://www.720yun.com/vr/dd526aifcbw)已通过浏览器实际打开并切换，界面显示 216 个场景。累计实际查看 9 个场景：南门鸟瞰、求真湖鸟瞰、湖东综合体、图书馆外景、钟楼广场、食堂、食堂二楼平台、求是书院、求真湖启尔桥夜景。新增平台和求是书院湖岸提供不同方向的建筑覆盖；夜景是否独立相机中心尚未确定。浏览可用不等于原片已导出：浏览器资源打包请求 58 张已观察到的图片，成功 0 张，普通切片下载仍返回 HTTP 567；尚无全景原片或标定位姿，不能笼统称为“网页无法访问”，也不能把已查看点位计作已下载素材。
  - 从官方校园影集、ZJUI 校园风光、图书馆官方页面、官方 PDF、[UAD 建筑摄影](https://www.archdaily.com/949850/international-campus-of-zhejiang-university-uad)及 [Wikimedia Commons](https://commons.wikimedia.org/wiki/Category:International_Campus,_Zhejiang_University)累计保留 37 张目标区/环境参考照片、3 张布局参考图。本轮新增保留 14 张照片，其中钟楼地面近景为 4032×1960、4032×3024，雪景为 6000×3376；既有最高原片为 7952×5304。6 张 Commons 照片保留 EXIF GPS、相机型号和焦距，手机 GPS 精度未知、部分高度为零，只作位置线索，不能代替标定位姿或测量控制点。Commons 的署名与开放许可逐项记录，大学及设计方素材的再分发许可尚未确定；部分拍摄于 2017–2018 年，不能宣称为 2026 校园实况。日景、雪景、夜景及布局图分别注明用途，不放大或生成建筑细节。资产、哈希、原生尺寸、来源、点位状态保存在工作区 `Caches/maps/campus/haining/sources.json`；无关低清图片、南门照片及排除的视频已移至 `Trash/haining-preparation/`，移动前后核对数量、字节和哈希。
  - 已完整取得[官方湖桥航拍 The Golden Hour at ZJU](https://www.zju.edu.cn/english/2024/0119/c19948a2861154/page.psp)，发布日期 2024-01-19，实测 1920×1080、30 fps、20.07 秒、30,457,000 字节；保留两个镜头的 14 帧原尺寸 PNG 和帧号/时间戳，使用 CPU 解码，不把剪辑接点当作连续轨迹。另完整检查 2026 樱花视频（1080p）及 2024 春景视频（720p），主要覆盖教学区、缺少目标区细节，移至待删除目录，未作为高清训练素材。旧官网航拍页面虽标有 4K 文件名，实际媒体链接返回 404，未取得该文件。
  - `tools/reconstruct-photos.py` 使用 CPU 特征提取、匹配及稀疏重建，原图不改写。本轮 18 张照片均读入，9 对通过双视图几何匹配，最多 275 个内点，仍无可注册组件；复核发现其中一张湖对岸照片有积雪，已从后续非雪景清单剔除（现为 17 张，尚未对这个新清单重跑，完成测试的实际输入见 `reconstruction/inputs.json`）。14 张湖桥视频帧仅形成 2 个视图、344 点的未验证片段，不能算可靠多视图重建；已修正工具对 COLMAP 返回残留两视图模型的状态判定，两项结果均为 `insufficient_geometry`。分别保存在 `Build/PhotoScenes/haining/reconstruction/` 和 `bridge-reconstruction/`。当前仍没有米制地图、高斯模型、碰撞几何或飞行资格；没有启动 GPU 训练或渲染任务。
- **其他候选**：[成均馆大学 Library 数据集](https://github.com/reagan99/Library)提供 4K 多视角照片与相机标定，值得继续核实；仓库未明确提供商业再分发许可，尚未下载或纳入产品。[香港中文大学（深圳）NAIS Lab](https://naislab.cn/)公开校园高斯展示，尚未确认可下载的原始数据与许可。展示可访问不等于资产可随软件分发。

`tools/import-lidar.py` 在隔离地图环境中使用 laspy、numpy、pyproj，把有明确水平/垂直坐标和单位的 LAS 转为本地米制点云，保留强度、分类和回波号；仅剔除源数据明确标为噪声的 class 7/18 及 withheld 点，不生成照片颜色、不补墙面、不把点云自动当作碰撞表面。UIUC 首块输出位于工作区 `Build/CityMaps/uiuc-engineering/lidar/`，保留 7,203,091 点，其中 1,729,373 点属于源分类的建筑、1,899,771 点属于地面，剔除 9,500 点。未分类及其他类别中仍可能有异常点，不能宣称已经完成几何清理。美国测量英尺转换、类别与强度保留、无垂直基准时不猜测的聚焦测试已通过。局部原点与原始 CRS 写入清单，网格北向不冒充真 ENU，NAVD88 高程不冒充 WGS84 椭球高；仍须完成坐标配准、近景实拍、碰撞重建、实时相机和自然语言飞行验收。

### 扩展实景来源：现成高斯与原始照片

2026-11-14 扩大到全球来源，先核对网页、文件目录、许可和轻量元数据；用户随后授权主动准备素材充足且适合的场景，已开始分批获取原始资产。初次盘点时使用 CPU。后续已获本机 GPU 授权，下列候选的实测进展见表后。以下大小是发布方文件或目录信息，不是实测显存需求；论文/上传日期不替代拍摄日期。优先选择真实低空或地面立面覆盖，不能只凭 4K、点数或示例视频判断近景合格。

| 候选与来源 | 已核实的可取得内容 | 适用方向与当前限制 |
| --- | --- | --- |
| [TU Delft Aula 与 Library](https://agile-giss.copernicus.org/articles/6/51/2025/)，[OSF 数据](https://osf.io/p3cw7/) | 2025 年研究；已完整下载 `Aula & Library.ply`，493,823,100 字节，发布方 SHA-256 与 MD5 均通过。CPU 读取确认 1,991,216 个高斯及 SH、opacity、scale、rotation 字段完整且有限。使用本机 CUDA 在源坐标下渲染了 30 个视角。数据 README 与项目许可均为 CC BY 4.0；另有 Unity 工程。 | 现成校园高斯保存在 `Caches/maps/photos/delft-aula-library/`，附导入清单。源坐标范围约 15 × 3.3 × 5.6，不能解释为真实米数；尚未核实朝向、渲染质量、米制尺度、空中视角覆盖或碰撞几何。 |
| [TUM2TWIN 慕尼黑工大](https://tum2t.win/datasets/im-uas)，[UAS 数据包](https://zenodo.org/records/15282970) | 2025-04-25 数据包 v1.2.0，测量文件名标记 20241217；公开照片、ULS/摄影点云、轨迹、纹理网格及正射图。全包约 20 GB，Images.zip 约 5.9 GB；Zenodo API 确认该包 CC BY 4.0。照片有 RTK 地理参考。 | 适合校园照片重建与几何配准；不是现成高斯。许可只对本包成立，不能扩展到整个 TUM2TWIN 的历史 NC 子集或 Google Street View 衍生数据。 |
| [Minneapolis 两栋商业建筑](https://github.com/Matt1Up/drone-building-scans-dataset) | 2026-08 实拍，1,346 张 4096 × 3072 原片、COLMAP 位姿、稀疏点云、参考纹理模型，约 16.65 GB，CC BY 4.0。作者说明低于 16 米拍摄，覆盖屋顶与立面。 | 近景建筑试验优先用 flat-roof：951 张全部配准，有 1.997 米 AprilTag 实物基准。shingle-roof 395 张中 384 张配准且未定尺度，不能直接按米制飞行。 |
| [Plymouth 美国住宅街区](https://huggingface.co/datasets/Matt1up/plymouth-mn-residential-survey-photogrammetry) | 2026-10-22 实拍；1,421 张 4096 × 3072 原片、1,414 个 COLMAP 位姿、约 389 万稀疏点，照片 16.23 GB，CC BY 4.0。约 465 × 455 米，有建筑、道路、池塘与球场。 | 适合扩大真实街区，但 40/60 米航高不保证贴近立面细节。尺度拟合消费级 GPS，位置残差中位约 3.6 米，无实物尺度基准；FULL_OPENCV 相机需要适配/去畸变，点云无观测轨迹，未附成品网格。 |
| [Trogir 主广场](https://superspl.at/scene/89f82474)、[老城巷道](https://superspl.at/scene/14bac5b2) | 作者 Paolo Tosolini 的 PortalCam 实景高斯，页面明确可下载、CC BY 4.0；分别约 129.46 MB / 580 万高斯、520.59 MB / 2,310 万高斯。 | 可先用较小广场接入相机，再评估连续巷道；地面扫描不代表屋顶或任意飞行高度已覆盖，绝对尺度与碰撞仍待核实。 |
| [Muggia 意大利街巷](https://superspl.at/scene/44a2f8cc) | 同作者 PortalCam 实拍高斯，755.96 MB / 3,320 万高斯，页面标注下载 CC BY 4.0。 | 提供更长街巷与多样立面；需分块、尺度核对和实际视角检查。页面所列 17 GB 原始采集量不等于原片已经开放下载。 |
| [伦敦 Artillery Passage](https://superspl.at/scene/f4897475) | 作者 David Fletcher；1,575 张 Sony a7R III 照片训练的成品高斯约 172.37 MB / 500 万高斯，CC BY 4.0。照片拍于 2024-06，近期上传不能称为 2026 实拍。 | 可用于门店、门窗和巷道视觉研究；原片可下载性未确认，窄巷飞行资格与碰撞均未验证。 |
| [UAVPairs v3](https://data.mendeley.com/datasets/2x67rch5ys/3) | 2026-06-23 发布，30 个实际航测场景、21,622 张高分辨率照片，覆盖城市、建筑群、河流、农田、山区；CC BY 4.0。 | 作为后续场景库。当前只核实发布页；每个场景的分辨率、采集日期、文件内容及完整相机位姿是否发布，尚待逐项确认，不能把 SfM 匹配标签当成可直接训练的完整标定。 |
| [Chicago Grant Park](https://github.com/Matt1Up/chicago-photogrammetry-dataset) | 2020-06 拍摄，2,751 张约 5.4K 航拍照片 45 GB，另有 43 站地面扫描 9.3 GB，CC BY 4.0。 | 大场景储备，拍摄年份旧；作者说明地面精细采集集中在公园场地，周围城市主要是背景，不能承诺整个市中心立面同样清晰。 |

另外，[Aalto 校园照片高斯项目](https://hoanh.space/blog/aalto-campus-gaussian-splatting/)于 2026-02 发布，公开 DJI 航拍—COLMAP—gsplat 流程及数据下载入口，但尚未核实资产的商业再分发许可。保留为候选，不因 viewer 代码开源就当作场景开放授权。[GGPS/Pano360](https://huggingface.co/Insta360-Research/GGPS) 的 2026 数据有 3 个户外场景、2,792 张全景照片、位姿与预训练高斯，但 CC BY-NC 4.0 限非商业使用；[DL3DV](https://github.com/DL3DV-10K/Dataset) 也有限非商业条款，不能直接随收费软件分发。[HeteroArch-GS / AGC Landmarks](https://github.com/RefineM/HeteroArch-GS) 提供有价值的空地联合重建研究，但仓库仍声明数据待发布，不能计入已取得素材。

后续优先顺序是小型现成校园/广场高斯的格式与相机适配、带实物尺度基准的低空建筑照片、校园照片与激光几何联合配准，再扩展住宅街区和大场景。该顺序基于输入数据完整性，不代表画质或飞行已经通过。任何成品仍须将真实相机帧送入模型，并与米制位姿、碰撞、深度及时间戳对齐；不以高斯表面直接代替可靠碰撞表面。

准备入口统一为 `tools/acquire-photos.py` 和 `tools/data/photo-scenes.json`：目录固定发布版本、许可、归属和所需文件；`--catalog-scene <id> --output <workspace-cache>` 只取得指定素材，`--plan` 先列出文件数和总量。下载在同一目录续传，完整文件通过发布方 SHA-256、MD5 或 Git blob 摘要核对后才改名；默认给工作区保留 8 GiB，不同时保存大 ZIP 和解压副本。源资产位于 `Caches/maps/photos/<id>/`，每组的 `source.json` 记录实际取得的文件；`complete` 只表示下载和源文件核对完成，不代表产品或飞行资格。

- **TUM 参考几何已取得**：`tum-campus-reference` 的 OBJ、MTL、8192 × 8192 纹理、坐标偏移和采集说明共 5 文件、106,645,148 字节，发布方摘要均通过。CPU 解析得到 951,285 顶点、999,999 面，局部范围约 409 × 543 × 47 源单位；偏移文件为 `(690956, 5336042, 604)`。源说明给出点云 CRS 为 EPSG:32632、米制、海拔高程，摄影测量平均 GSD 1.6 厘米；不能直接推断 OBJ 的偏移方向、垂直基准及每个局部表面的准确度已在本产品验证。这里只取得参考网格，不是原片全集或高斯模型。
- **Minneapolis 输入适配**：flat-roof 的 951 张原片及配套文件共 958 文件、11,522,803,603 字节已完整下载并通过发布方摘要核对，固定 Hugging Face revision `fde325fbd1d3636ffcf5d48aedc24cdbfc9a630f`。已实际用 COLMAP 读取 951 个 PINHOLE 相机、951 个登记视角和 2,230,994 个稀疏点，原片均为 4096 × 3072，尺寸与标定记录一致。`train-gaussians.py` 按来源清单读取照片、标定的真实子目录；全景训练所需的缩略视图可在 CPU 内存中按需读取，后续原分辨率分块训练仍使用完整原片。结构读取成功不证明相机位姿正确，当前几何缺陷见下一项。
- **Minneapolis 位姿缺陷已实测**：`tools/measure-scale.py` 用 CPU 在前 20 张原片检测官方编号 283/476 的 AprilTag，并用发布方 PINHOLE 位姿做多视角三角化。两标记分别取得 6/3 个观测，重投影中位误差约 273/511 像素，无法可靠测量 1.997 米标尺。相邻 `0714`、`0715` 照片的 EXIF GPS 位移约 0.648 米，COLMAP 相机中心却相差约 49.951 源单位；图像 Orientation 均为 1，在线核对原始 XMP 的位置也有同一跳变。当前只能确定配套位姿与观测不一致，未擅自重排或修改源相机。`scale.json` 明确标记不可用并不给出可应用的缩放系数；训练入口拒绝使用这组已知不一致的标定。原片继续保留，后续须修复位姿或重新求解 SfM，再训练，不能因为 README 声称可直接训练就绕过此缺陷。
- **TUM 标定准备**：通过远程 ZIP 的定长范围读取，另取得 `opf/project.opf`、`calibrated_cameras.json`、`camera_list.json` 与 `scene_reference_frame.json`，共 415,487 字节；每个成员通过 ZIP CRC 并记录本地 SHA-256，未下载整个约 1.94 GB 的 OPF 包。照片清单有 962 项，标定含 937 个相机与 1 个 `radial3_tangential2` 传感器模型。OPF 的 base-to-canonical 位移为 `(-690953, -5336071, -604)`，与 OBJ 偏移不能混用；原片、去畸变、OPF 姿态约定转换和源模型配准尚未完成，不能直接拿 PINHOLE 导入器训练。这里的 `project.opf` 仅用于元数据准备，其引用的稀疏几何、特征等大文件未取得。
- **街巷素材的取得边界**：SuperSplat 页面列出的可下载许可仍保留，但当前下载接口需要账户授权；没有绕过登录取得模型。Plymouth、Minneapolis shingle-roof 与 TUM 原片暂不并行下载，先留出当前批次完整文件和工作空间，避免磁盘再度耗尽。

第一轮素材准备仅运行 CPU 来源、标定读取与尺度工具验证，14 项聚焦测试通过；没有启动 GPU、训练、渲染、安装版相机或飞行验收。临时测试目录已自行清空，完整源资产只保留一套，下载的 `.part` 与完成后的范围进度文件已清理。该轮结束时三个场景仍属于准备素材。

海宁、慕尼黑工大、UIUC 工程校区和代尔夫特大会堂与图书馆的本地地图由 `tools/package-map.py` 输出原生 `.ddpkg`。旧光照下六款机型逐一测试，24 个组合完成过基本起降，16 个完成短程往返。后续日光包通过本机 DroneDream 和 DroneDream AGENT 的导入接口和内容摘要回读，每个包均实测三个 1280 × 720 Gazebo RGB 视角、一个落体接触点及 X500 Depth 的四米往返着陆。短程测试记录位于 `TestRuns/compatibility/campus/matrix.json`。

当前开发包使用地图自身的米制坐标系记录地名、别名和来源，并从碰撞表面计算室外可达点。海宁有 75 个地名，慕尼黑 96 个，UIUC 135 个，代尔夫特 39 个。地图机型配对须以当前包的运行收据为准，见 `TestRuns/compatibility/campus/<地图>/routes`。海宁覆盖全校区，局部使用实拍贴图，组合影像限本地研究。UIUC 使用激光雷达表面与航空正射影像，近地立面细节有限。慕尼黑保留原纹理和全部视觉三角面，另用 0.5 米聚类网格做碰撞。

高斯画面和碰撞使用相同场景坐标。海宁开发场景记录了带 Gazebo 仿真时间的移动高斯相机画面。慕尼黑、UIUC、代尔夫特已用各自包的纹理表面生成高斯点，并使用 Gazebo 相机的三个测试位姿离线渲染。图像、采样位姿和渲染记录位于 `TestRuns/scenes/photos`。

四张开发地图共登记 345 个名称，其中 17 个室外目的地已绑定可达点。每张地图各有 25 个移动 Gazebo RGB 相机位姿，并在屋顶和地面各测了一个碰撞点。2026-11-15，六款机型在四张图上的 24 个组合都识别了中文任务的目的地与返航要求。19 个组合通过基础飞行并取得模型生成的往返计划。X500 Depth 在海宁图书馆、代尔夫特大会堂、UIUC 工程图书馆、慕尼黑大礼堂四项任务中，均有 PX4 日志和连续 Gazebo 位姿实测到访、返航和原地着陆。各组合验收只覆盖实际执行的任务和所用的包。

其余 20 个组合里，5 个未通过基础飞行，12 个因当前机型包缺少已验证的原生深度感知路径而停在任务起飞前。标准 VTOL 在代尔夫特和慕尼黑返回起点后，降落交接超时；海宁的标准 VTOL 因感知指令持续过期而悬停，验收人员请求结束该次仿真，随后确认着陆。工具 `tools/simulators/qualify-campus.py --stage-verified` 按当前模拟执行器、感知程序、地图及机型包核对收据，仅为通过的组合准备本地仿真包。逐项轨迹、失败原因和包标识见工作区 `TestRuns/compatibility/campus/user-tasks.json`。本轮飞行的机载 RGB 来自 Gazebo 纹理网格。高斯成像与公开桌面版的验收单独记录；海宁保留在本地。

慕尼黑已收集 191 张 5280 × 3956 航拍原片。早期连续航段的三视图检验得到 6,384 条轨迹，重投影中位误差为 1.36 像素。随后以发布方相机位姿和测量点为基础，用 167 张照片训练出 90 万个高斯点，剩余 24 张原片用于图像对照，原分辨率平均 PSNR 为 15.85 dB。除了 25 个移动机位的离线渲染，Gazebo 巡览相机还实测了三个 1280 × 720 的高斯画面。每帧都从 Gazebo 话题回读并核对像素摘要，图像与位姿的仿真时差为 4 至 16 毫秒。第一帧以无损 PNG 回放给视觉模型，模型返回了画面描述。相机回执、原图及模型回执在 `TestRuns/scenes/photos/tum-downtown/facade-review/live-gaussian`。这一版在建筑边缘和部分立面仍有拖影。

后续慕尼黑机载试验将高斯位置固定在实测摄影测量表面，用 167 张原片拟合颜色。同位姿比较可见屋檐与窗列更清楚，低空墙面局部仍模糊。X500 Depth 在 Gazebo 中执行“去大礼堂外面看看，完了回来”，首轮回读 314 帧，覆盖 93.936 秒仿真时间，GPT-4.1 在其中 31 帧上返回视觉描述。位姿记录和 PX4 证实到访及返航着陆；相机在到访时未拍清足以辨认大礼堂的特征。独立复跑验证了工作台机载预览和高斯话题回读像素一致。

本地仿真入口为 `tools/simulators/qualify-campus.py --user-task --vehicle x500-depth --observe-gaussians --map <地图>`。它使用机载 RGB 的曝光时间和实测刚性安装位姿，将渲染结果发布到 Gazebo 的独立 RGB 话题。工作台取同一话题的帧，观察模型按采样读取已回读的 PNG。飞行沿用原有深度感知及执行器。测试记录分开保留连续帧、模型实际输入及回答、位姿和着陆状态，视频字幕按模型输入的曝光时间对齐。该渲染入口依赖开发工作区，公开安装包须另行验证。

慕尼黑同轮复验记录了 324 帧机载 RGB 和 14 次成功的模型观察，覆盖起飞、去程、到访、返程和降落。工作台预览与已记录帧的像素摘要一致。X500 Depth 在 UIUC 和代尔夫特也完成了到访与返航着陆；UIUC 记录 479 帧、36 次观察，代尔夫特使用测量表面的高斯后记录 605 帧、22 次观察。两地的树木和低空建筑立面仍有失真。海宁两次在 PX4 位置跟踪遥测失效后保护降落，未通过往返验收。逐帧原图、模型回答和 PX4 记录保存在 `TestRuns/compatibility/campus/` 的对应地图目录中。

大礼堂地面参考照片与首批 191 张航拍共做了 573 组特征匹配，没有得到足够的同名点来可靠定位这三张参考照片。从发布方的标定记录中另选了 12 张有重叠的斜拍，10 张用于继续拟合颜色、2 张用于独立对照。两张留出照片的平均 PSNR 从 14.43 升至 15.85 dB。将到访帧以相同光轴离线重绘到 1280 × 720，墙面拉伸仍明显；该实验模型未替换上述飞行所用资产。对照图、照片匹配及覆盖记录位于 `TestRuns/scenes/photos/tum-downtown/facade-review/surface-appearance/`。

代尔夫特预训练高斯模型已与 AHN 测量表面做初步配准。15,112 个留出样本到表面的距离中位数 0.43 米，90 分位 1.78 米。与 Gazebo 同机位对照时，屋顶远景可辨，贴近立面仍有严重模糊。该验证的相机位姿属于测试采样，未达到测量级配准，原始拍摄位姿仍待发布方数据复核。当前 Gazebo 使用独立的 AHN 表面和 PDOK 正射纹理。

海宁本地高斯相机使用从几何表面和实拍纹理采样的 5,319,153 个高斯。日光调节写入模型颜色，用 Gazebo 位姿同步的相机话题复拍了 42 个视角；另外用 gsplat 离线重放 416 个 Gazebo 位姿，生成 1920 × 1080 视频。两项输出使用同一模型摘要，可在 `TestRuns/scenes/photos/haining-campus/daylight/moving-camera` 核对。

## 6. 路径规划规则

- 新任务未明确出发地点时使用地图固定默认起飞点，由地图的运行起飞绑定唯一确定，不按别名排序。明确的建筑/地点出发指令优先，名称及别名解析后必须对应到该地点的可用起飞位置。未知或歧义地点不能静默替换为默认点。计划、仿真初始化和实际遥测需共同绑定选定起点；已有飞行中的改令保留真实当前位置。
- 全局路径不得把建筑屋顶当作捷径。建筑旋转后的二维占地按全高度禁穿区域处理。
- 路线优先沿建筑之间的道路、庭院和可飞空地绕行，不用起终点直线穿楼。
- 路径必须考虑无人机自身宽度、定位误差和控制余量。当前校园低空路线采用保守机体包络外至少约 0.8 米净空；实际阈值变更必须重新验证。
- 不贴墙飞行，不把刚好不碰撞当作合理路线。转弯使用碰撞复验后的圆滑曲线，避免难以跟踪的尖角。
- 二维任务视角显示的必须是实际执行的三维路线在地面的投影，并实时显示无人机位置。起点、终点及必要中转点按任务显示，路线使用密集短虚线。
- 普通航迹偏差允许在线调整和重规划；只要没有碰撞、损毁、失控或不可恢复故障，不因轻微偏离立即终止任务。

## 7. 飞行器资产

默认资产必须按真实任务需求筛选。预览可显示、SDF 可加载或与地图可配对，都不能替代真实任务验收。通过的保留，失败或不适合当前用途的从默认卡片、选择器和后台默认资源目录一起移除；用户上传资产和历史证据不得随默认目录清理而删除。

自然语言验收与物理配对资格分开记录。确定性规划输入的真实飞行可以授予精确物理配对资格，但不得标记为自然语言成功。模型账户、网络或余额失败时保留失败收据，继续完成独立的物理和代码验证；不能静默改用其他项目凭据。

当前资源首页展示 X500 Depth、X500 Front LiDAR、X500 Gimbal、Standard VTOL、Tiltrotor 和 Quadtailsitter 六款；完整来源目录有 13 款。卡片存在不代表任意地图或自然语言任务均已取得资格，选择器只开放上述 29 个精确物理配对。确定性路线实飞资格与完整自然语言任务验收分开记录。X500 Flow 过去的依赖入口歧义和飞行契约缺失也不能因源模型能加载就视为解决。

机型目录、资源哈希和桌面三维模型统一使用实际 Runtime 的 PX4 Gazebo 子模块提交 `e05f4312d3f28aa621157610584a4870406cb6d3`。桌面 GLB 从该提交的真实 SDF、网格、纹理和解析后的位姿生成，不能以手工拼装机翼或通用四旋翼替代真实模型。详情中的模型尺寸、干质量来自同一资产元数据；尺寸不是旋翼扫掠包络或飞行安全包络。全部 13 个来源包已核对依赖和摘要、关节连接及正定惯量，并经过 Gazebo 场景加载和桌面 GLB 重新导入检查；这不证明传感器数据流、飞控控制、载荷和任务飞行均通过。

生成工具为 `tools/build-aircraft.py` 与 `tools/export-mesh.cc`。先在具备 Gazebo SDFormat 和 MeshManager 的开发环境解析原始模型，再用 `tools/requirements-aircraft.txt` 中的开发依赖导出；缓存统一放在工作区 `Caches/aircraft`。源提交从正式上游来源清单读取。`apps/web/scripts/verify-aircraft.mjs --write-assets` 使用实际详情组件检查全部目录模型并生成同源缩略图；公共资产附带原始许可证与摘要。工具不得修改产品 Runtime 安装。

地图路线资格绑定具体机型。六图共 11,011 条候选路段通过 X500 的 0.76 × 0.6 米包络和 0.8 米额外净空检查；以 2.4 米直径、0.7 米高度的较大静态包络做敏感性检查时，其中 5,658 条不再满足净空。该测试尺寸并非任何 VTOL 的已认证动态包络，尤其不能证明转换、巡航转弯和回收空间。换机型必须按实际能力重新规划和仿真，不能继承多旋翼路线或回执。

导入飞机时同样使用分项契约，明确机体模型、飞控配置、传感器资源、材质及运行依赖。资产进入默认集合前必须有真实导入、任务运行和结果证据。

## 8. Runtime 与状态管理

- Runtime、桌面软件、下载缓存和源码有不同职责；在工作区内使用独立子目录，Q 盘只保留一个 DroneDream 顶层入口。Windows 应用安装仍使用系统安装位置。
- Runtime Manager 负责安装、修复、更新、导入和所有权标记；手工移动 `ext4.vhdx` 会破坏产品状态。
- 一台机器只安装一个物理 `DroneDreamRuntime` WSL/VHDX。Universal、SIM、LAB、FIELD 和 AGENT 通过受约束的 Runtime profile、Engine Pack 和能力门选择所需模块，不各自复制一份 Runtime。
- 五版各自保留桌面安装目录、账号会话、WebView 数据、诊断目录和更新渠道；这些隔离状态不是五份 Runtime。任一版本卸载都不得删除共享 Runtime。
- 多个桌面版本同时运行时共享 Runtime，但各自维护桌面会话。普通启动可在既有 Runtime 操作期限内等待锁释放；真实错误不得无限重试。
- 任务起飞前的静态地图准备使用独立的 30 分钟等待额度，不占用实际起飞稳定时间；准备完成后仍须取得新鲜的实时感知回执才能解锁。复杂地图在构建并发负载下超过 300 秒或 600 秒，不等于飞行失败；不能因此提前终止仍正常计算的地图准备。
- 运行状态文件以原子替换发布；消费者读取已打开文件的完整快照，不能把正常发布下一份状态误判为文件损坏。独立定位和避障线程必须使用当前机型同一份相机安装参数，不能在非 X500 机型上继承 X500 默认外参。
- 首屏启动进度是证据检查点：系统、Runtime、Runtime 访问、Agent Core/必要服务依次就绪后才可到达 100%。Agent Core 子进程若在健康端点建立前退出，桌面宿主必须立即识别并进入自动恢复，不能继续空等完整健康检查超时；恢复期间“连接服务”保持当前步骤，工作区继续锁定。
- Agent Core 的本地 SQLite 任务库在服务启动前执行只读快速完整性检查。确认物理损坏时，应用先保留主库、WAL、SHM 及摘要回执，再创建新库恢复服务；不会把损坏文件删除或把锁、权限等非损坏异常误当成重建条件。
- 关闭一个版本只释放该版本的保活会话，不执行 WSL 整体终止。其他桌面版本及独立仿真仍持有各自会话；最后无活动会话时由 WSL 正常回收，不能仅凭桌面窗口数量终止后台任务。
- 用户实验 jobs、trials、artifacts 与数据库记录属于一致性数据，只能通过产品删除 API、授权 receipt 或正式清理命令删除。

## 9. 存储职责

- `Q:\DroneDream-Workspace`：唯一开发者可写根目录，容纳源码、文档、构建、测试、缓存、归档和迁移收据。
- 正式源码只保留 `Q:\DroneDream-Workspace\DroneDream` 和 `Q:\DroneDream-Workspace\Agent-Core`。直接在这两个仓库更新；不再建立日期、审计、任务或版本命名的平行源码目录。Git 恢复包统一保存在 `Archive/`，确认可丢弃的材料统一移入 `Trash/`。
- DroneDream 构建输出：`Q:\DroneDream-Workspace\Build`。
- 发布暂存：`Q:\DroneDream-Workspace\Build\Release-Staging`。
- 跨工作树证据：`Q:\DroneDream-Workspace\TestRuns`。
- 可替换缓存：`Q:\DroneDream-Workspace\Caches` 或构建目录中的 `codex-cache`。
- `E:\D\DirMove\Downloads` 可用于模拟普通用户浏览器下载和双击安装，不作为源码或长期构建目录。
- Windows 用户安装和 LocalAppData 状态属于产品实例，不是开发源。
- 不得重建 `Q:\DroneDream-Builds`、`Q:\DroneDream-Releases`、`Q:\DroneDream-TestRuns` 等旧根目录，也不得用联接把一个项目伪装进另一个命名空间。

每次整理前检查相关 Git 状态。脏工作树、未推送提交、Runtime VHDX、Codex 会话、迁移证据、归档和用户实验数据均按保留状态处理。移动前记录源/目标、文件数和总字节，确认目标不存在，移动后复核同一清单。

## 10. 事实来源优先级

1. 当前 Git 工作树及其提交、diff 和仓库内契约。
2. 当前安装版的版本、哈希、运行状态和数据库事实。
3. `DroneDream/docs/product/PROJECT_MEMORY.md` 中的用户要求和最新验收记录。
4. `TestRuns` 中对应运行的原始收据与不可变证据。
5. 本文与产品原则文档的长期规范。

历史交接、演示截图、PPT、旧源码清单和旧构建目录不能覆盖上述当前事实。
