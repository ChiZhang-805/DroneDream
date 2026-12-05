# DroneDream 开发、发布与验收手册

更新日期：2026-12-05。

本文合并旧的代码交接、构建说明、测试清单、存储清理规则和阶段性验收结论。具体命令会随仓库变化；执行前以仓库 README、脚本参数和当前 Git 状态为准。

## 1. 开始工作

每次修改前：

1. 阅读工作区 `AGENTS.md`、`DroneDream/docs/product/PROJECT_MEMORY.md` 和产品原则文档。
2. 分别检查要操作的 Git 仓库或 worktree：`git status --short --branch`、`git diff --stat`，必要时检查子模块。
3. 不 reset、不 clean、不覆盖脏工作树，不把旧交接中的分支、版本或路径当作当前事实。
4. 明确本轮目标属于前端、桌面宿主、后端、Agent Core、Runtime、资产、构建或安装中的哪一层。
5. 对真实缺陷先复现并保存最小证据；不要用增加超时、跳过 gate 或重复重试掩盖根因。

长时间构建失败后，除修复当前错误，还应沿剩余构建、打包、安装与签名链路提前核对路径、生成资源和输入依赖，一并修复能确定的问题。已有快速检查应放在耗时编译之前；不要每次只改一处错误就重新完整编译，也不要为此新增审计文件或产品运行限制。

正常路径应直接、可读、能运行。输入在负责它的边界校验一次，内部依赖清楚的契约继续执行。只对实际发生的故障、状态变化和真正的飞行安全条件增加处理，避免防御性代码拖慢任务或制造新的卡死点。

Runtime 上传中断时，可在同一构建器使用 `Release runtime` 的 `resume_signed=true` 恢复原签名包。发布缓存位于构建器工作目录的仓库父目录 `runtime-releases/<tag>`，不放在任务结束会清空的临时目录。恢复必须重新核验签名、烟测、各分片及完整包摘要和源码祖先关系，草稿目标必须等于包内签名绑定的源码提交；GitHub API 中已存在且摘要一致的资产直接复用，内容不一致时报错，不能覆盖成另一套同标签内容。该方式保留原始构建和烟测来源，不将恢复工作流提交冒称为镜像源码。

旧 Runtime 升级不能以已经安装 Engine Pack 管理器为前提。管理器不存在时，桌面通过 Python 执行内置同源脚本的只读空闲检查，仍拒绝活动实验和无效回执。在线、离线升级在下载前检查一次，并在实际停止、导出旧 Runtime 之前再次检查；下载期间启动了任务时应保留旧环境并报告忙碌。

## 2. 修改原则

- 短名和职责合并覆盖整个项目，截图或当前任务链不是范围边界。按目录上下文命名，协议版本保留在数据中；第三方、冻结评测、历史授权和回执必须先核对真实消费者，不能机械去掉数字或改写历史摘要。
- 文件改名须一次核对源路径、目标不存在、全部目标间的大小写/无扩展名冲突，以及前后字节一致。引用迁移按实际路径或模块标识处理，不能用子串替换误改另一脚本、数据库迁移或 JSX 结束标签。组件、样式、同名测试、打包路径、排序要求及当前构建摘要一起更新；没有实际必要就不保留转发副本。
- Python 模块改名只迁移导入和实际模块路径；同名公共函数、Pydantic 字段、argparse 目的字段及动态加载器分别核对，不能全局替换词法标识符。Rust 文件短名与固定 Runtime 所依赖的 crate 接口名称也分开维护。检查正则中的转义文件名、无扩展名导入、Dockerfile、环境模板和生成样式，不能只搜索普通字符串。
- Windows 将 Bash 脚本送入 WSL 时使用 UTF-8 字节输入，输出再显式解码；文本管道会插入 CR 并破坏 Bash 控制语法。进程测试替身应使用同样的字节接口。只核对文本执行器源码时可规范化 CRLF/LF，资产、历史收据与发布归档的摘要仍按原始字节验证。
- 当前构建输入发生迁移时，先更新受标记的源码摘要，再更新引用该 manifest 的整文件摘要；按实际字节计算，统一换行后再冻结。历史视觉/飞行资格、源数据与许可证摘要不随源码变化重算。打包校验从当前索引比对资产身份和内容摘要，不用早期固定文件数量代替。
- API 测试在收集前显式设置 `APP_ENV=test`、`DATABASE_URL=sqlite:///:memory:` 和对应 `PYTHONPATH`，避免导入 `app.main` 时初始化默认开发库。测试缺少依赖、资产摘要不一致或历史授权不明确时分别记录，不能通过改写资格、跳过测试或延长业务期限制造全绿结果。
- API、Core 应用扩展与正式镜像的 FastAPI 固定为 `0.139.0`；CI 开发安装必须遵守同一约束。曾经的宽范围在干净环境解析到 `0.165.1`，其日志中间件与同时安装的 OpenTelemetry 调用签名不兼容，造成 225 项 API 回归失败。依赖升级须连同完整回归和锁文件一起验证，不关闭日志或修改第三方函数来掩盖不兼容。Core Ruff 同样固定实际验证的 `0.17.6`，产品 CI 固定 `0.15.21`，不依赖浮动的本机工具。
- Core 完整 Python 回归需要 `dev,map-preparation,local-policy,local-policy-training,local-policy-refinement,local-vision-training` extras；Shapely、Torch/Torchvision、ONNX 的版本必须匹配项目约束，使用工作区隔离环境，不能替换用户全局训练环境。地图工具依赖见 `tools/requirements-maps.txt`，照片训练依赖见 `tools/requirements-training.txt`。照片输入和尺度的 CPU 检查必须实际运行；CUDA 投影测试在无 CUDA 环境时明确报告未执行，不计为通过。
- 平台跳过不能只记录后结束：Linux/POSIX 和真实 SDFormat 检查可在已有构建器的隔离容器运行，结果写回同一测试证据目录。Core 的 Torch 2.13 与照片渲染的 Torch 2.4/gsplat 使用各自匹配环境；不能把 CPU wheel、设备可见性或安装依赖当作 GPU 回归通过。缺少冻结物理实验包或真实模型回放时必须保留缺证结论，不能生成替身冒充原始运行。
- 用户输入按模糊自然语言设计，不能把地图、机型、航点和算法参数转嫁给用户。
- 页面删掉说明性文字时，只移除展示；底层权限、安全和完整性校验仍保留在其职责层。
- 地图、飞行器和模型包使用版本化身份。升级内置资产必须依据发布清单中的明确替换关系迁移；不能任意替换用户上传资产的固定版本。 多配对索引的退役记录须同时携带地图和飞机的资产身份；不能把所有旧包迁移到默认配对。共享源摘要对应多个资格时保留原选择，当前索引仍使用的版本不得清除。历史记录缺身份时先用原始索引恢复，无法证明的记录保持原样；每组迁移授权分别复核目标资格，并用旧安装目录到新候选目录的真实隔离导入检查选择、摘要和重启一致性。
- 规划、执行、完成和证据使用同一次运行身份。不能把不同运行的截图、轨迹和最终状态拼成一次成功。
- 普通路径偏差可在线修正；碰撞、穿透、损毁、受控实体身份错误和不可恢复失控必须失败。
- 任务结束后的正常传感器停流不能反过来否定已冻结的完成证据；飞行中的断流仍必须由安全层处理。

## 3. 验证层次

按风险和成本逐级验证：

1. **静态与聚焦测试**：格式、类型、契约、关键单元测试和受影响模块回归。
2. **构建验证**：前端、后端、桌面宿主和 Agent Core 的实际构建，不以编辑器无报错代替。
3. **资产验证**：地图/机型可解析、依赖完整、坐标一致、碰撞几何有效、真实预览生成。
4. **规划验证**：路径不穿建筑、净空足够、转弯可跟踪、起点/终点/交接点关系正确。
5. **物理仿真**：真实 PX4 SITL 与 Gazebo，使用实际模型、地图、遥测、视觉/深度来源和受控实体。
6. **安装版流程**：从桌面快捷方式启动，真实登录，输入自然语言，确认计划，执行、返航、降落，关闭重开后核对状态。
7. **五版本复验**：Universal、SIM、LAB、FIELD、AGENT 全部更新，验证图标、快捷方式、登录落点、Runtime 共用与进程隔离。

界面检查、单元测试、构建成功和动画播放都不能证明任务完成。真实任务成功至少需要核对路径、遥测、碰撞、载荷动作、模型参与、执行器退出、受控落地、数据库状态和同一次运行的最终收据。

## 4. 自然语言人工验收

安装版主验收使用英文，贴近默认语言。推荐从下列用户表达开始：

```text
Please pick up a set of lab instruments from the chemistry building and bring it back.
```

也应覆盖更模糊或依赖上下文的表达，例如：

```text
Please get something for me.
Bring back the documents from the physics building.
Pick up the sample from the chemistry department and return here.
Go to the building where the computer science labs are and collect the package.
```

预期流程：

1. 双击当前版本桌面图标，确认启动步骤完整、无截断，并进入登录页。
2. 使用专用普通测试账户在软件内登录。密码只存在本机 DPAPI 加密凭据中，不进入源码、文档、聊天或普通日志。
3. 登录后进入当前版本自己的 Chatbot。
4. 输入自然语言。信息真正不足时，Agent 只追问缺少的地点、物品或接收人；已有地图线索时先形成候选。
5. 检查计划使用正确地图、正确机型、正确建筑及其合格交接点，包含取件、载荷确认、返回和安全降落。
6. 点击开始后，检查聊天内运行电视、二维实际路线和可用相机视角；二维路线不得显示穿楼直线。
7. 允许无人机对普通跟踪偏差持续修正；出现真实失败时结束本轮，记录原因，修复并更新安装版，然后从桌面启动重新验收。
8. 成功后确认 PX4 `ON_GROUND`、无碰撞/中止、载荷动作和阶段判断完整。关闭软件并重新打开、登录，确认完成记录仍存在。

无地点的“Please get something for me”应触发自然澄清，不能被硬编码到通用交付点。物品或部门能够指向建筑时，应使用地图语义推断候选，但不能声称该物品真实库存已经得到证明。

起飞地点规则另行验收（2026-10-22）：

- 默认点：`Please pick up some lab instruments from the chemistry building.` 不追问起点，重复新任务仍绑定当前地图同一固定默认点；“from the chemistry building”在此修饰取件，不得误作起飞。
- 明确起点：`Start at the physics building, pick up the sample from the chemistry building, and bring it back.` 起点和默认返程点都应对应物理楼的可用起飞位置，取件目标为化学楼。
- 别名：将明确起点分别改为 `Physicum`、`the physics building`、`物理楼`，应解析到同一地点；中文例句为“从物理楼出发，去化学楼取样品再回来”。
- 未知或歧义：明确指定不存在的建筑，或地图中对应多个地点的别名，应自然澄清，不能静默退回默认点。
- 执行一致性：逐案核对计划起点、运行坐标绑定、仿真出生位置、首次有效遥测和返程落点。单元测试、提示词修改与名称解析成功不能替代非默认起点的安装版物理验收。飞行中改令不能重新初始化到固定默认点。

## 5. 当前已验证范围

2026-10-22 起点策略源码检查：`Agent-Core/DroneDream-Agent-Core` 已改为从地图运行起飞绑定选择唯一默认节点，解析提示词区分出发地点和取件地点，未解析的明确起点不再被默认值覆盖。起点策略、意图回归和 PX4 轨迹回归合计 61 项通过，结果见 `TestRuns/start-entity-policy-20261022-tests.xml`。这不是模型实测或安装版验收；执行层 `route_to_px4_track` 和 Gazebo 初始化仍要求地图原运行起飞绑定，非默认建筑起飞的执行适配和物理验收尚未完成，不能宣称任意明确起点已经可执行。

截至 2026-10-14，可以声明的安装版与物理仿真范围为：

- 五个桌面版本已安装 build 1956，并完成安装目录、归一化可执行文件哈希和桌面快捷方式核对。
- AGENT 安装版使用专用普通测试账户完成英文任务：`Please pick up a set of lab instruments from the chemistry building and bring it back.`
- 对话：`6202c11c-a673-4b53-a9a8-2e0b4afa4bdc`。
- 线程：`thread-bf31d0eebfbf48b1be4301475c102530`。
- 执行：`execution-126a5e15a3f049d4bdfa5c5113ea39ac`。
- 实际路线 596.536 米，27 个位置点，仿真耗时 2695 秒；25 项必要任务检查、4 项载荷动作和 2 次阶段检查通过。
- 最终 `ON_GROUND`，无中止；关闭重开后完成状态仍存在。
- 核心收据：`TestRuns/Natural-Language-E2E-20261013/installed-agent-build1956-english-chemistry-full-pass-r17.json`。
- 五版本安装收据：`TestRuns/Natural-Language-E2E-20261013/five-edition-installed-build1956.json`。

此外，X500 Depth 已通过 Kumpula 建筑间长距离低空通道往返；内置 Kumpula 配对的现行资格包回执为 `asset-qualification-e6b4e5d8d596851ee549d46a`。

2026-10-27 新增五张赫尔辛基地图均使用真实 Gazebo Harmonic 8.15.0、PX4 SITL 和 X500 Depth 完成一条代表性室外往返路线，全部返航、落地且危险碰撞为 0：

- Meilahti Hospital Campus：39 个航路点、387.701 米、16,204 个位姿样本；回执 `asset-qualification-6fb9cd6b77569fecb298c000`。
- Kalasatama Waterfront：37 个航路点、648.567 米、19,221 个位姿样本；回执 `asset-qualification-d2fb2947d03555333fc64ac4`。
- Vuosaari Harbour：9 个航路点、373.380 米、8,763 个位姿样本；回执 `asset-qualification-94994abb257e999e2f0805f6`。
- Suomenlinna Sea Fortress：75 个航路点、404.470 米、23,382 个位姿样本；回执 `asset-qualification-49de1e9af06907248637e4be`。
- Uutela Coastal Forest：97 个航路点、432.524 米、26,869 个位姿样本；回执 `asset-qualification-23d9556be930ad2c8f3a4ce0`。

这五条资格证明的是各自正式地图包、X500 Depth 精确包和对应代表性路线的物理可执行性，不等于 411 个建筑交接点、任意自然语言任务或全部动态障碍条件均已逐点飞行验证。

2026-11-04 六机型×六地图复核使用真实 PX4 SITL、Gazebo Harmonic、实际机型 SDF、当前地图碰撞、遥测、返航和落地门槛。X500 Depth、X500 Front LiDAR、X500 Gimbal、Standard VTOL 均为 6/6；Quadtailsitter 在 Kumpula、Kalasatama、Vuosaari 为 3/6；Tiltrotor 的多旋翼地图模式在 Kumpula、Vuosaari 为 2/6，合计 29/36 个精确配对。新增两款机型均实际挂载前向彩色与深度传感器，Gazebo 已观察到图像、深度与点云主题。Tiltrotor 地图模式使用真实 Tiltrotor 机体、竖直旋翼和 Standard VTOL 4004 多旋翼分配器；固定翼转换未验收，不得由本次结果继承。Tiltrotor–Kalasatama 因估计器姿态翻转失败，其余未开放组合仍保持不可选。最终 29 个组合均以当前六张地图源码重新打包并生成资格收据，机器可读索引在 `Agent-Core/app/desktop/src-tauri/resources/default-assets/index.json`，本轮实飞证据在 `TestRuns/compatibility/acceptance`。

本轮物理运行均明确记录 `natural_language_acceptance: false`。另用自然、略含糊的 `Go have a look near the Chemicum handoff and come back.` 调用真实规划链；插件隔离器和精确资产已进入运行，但 DroneDream 专用 DeepSeek 账户返回 HTTP 402，因此自然语言验收为阻塞而不是通过。不得用单元测试、确定性路线或其他项目的 Key 补写成功结论。

这些证据支持当前 Kumpula 室外地图、X500 Depth、指定取送往返和已验证语言流程。它们不证明任意地图、室内走廊、动态人群、真实载荷、持续模型短时驾驶、硬件在环或真机已经通用可用。

## 6. 失败—修复—复验循环

1. 保存失败运行的输入、版本、运行身份、日志、路径、遥测、碰撞和终态。
2. 区分自然语言理解、地点绑定、路径规划、资产契约、Runtime、飞控、前端状态和完成判定中的真实根因。
3. 修复问题时检查同类地点、同类资产和其他版本，避免只给报错案例打补丁。例如一个建筑缺交接点时，应复核整张地图的建筑—入口—交接点关系。
4. 运行聚焦测试和必要回归，构建新版本。
5. 更新所有受影响的已安装桌面版本；确认更新一版不会关闭其他版或共享 Runtime。
6. 从桌面快捷方式重新开始全流程，不沿用失败运行手工改成成功。

失败证据保留到根因和最终成功能够复核。没有最终总结、必要检查或可信终态的运行不能验收。

## 7. 发布与安装

2026-12-05 已完成五版同步交付：产品源码 `89a9fbb785fed486f2ada50fd60e556729ff7f1b`、Core `a4c847d755d6928c5d6f0ad55fa76af0f70f1efc` 对应不可变发布 `five-edition-v1.0.0-build-2280`。Universal、SIM、LAB、FIELD、AGENT 均已通过正式安装器更新，本机文件、Core 服务、已有快捷方式和卸载登记验证通过；官网五个下载及五条更新渠道绑定同一套已验证签名与摘要的包。Runtime 0.1.3 由产品管理器完成实际升级，升级后产品 5 项、Core 4 项真实 Runtime 检查通过。工作流回执、安装与公开地址检查见 `TestRuns/software/quality/delivery/`，Runtime 事务与服务检查见同级质量证据目录；这些回执不代替完整自然语言飞行验收。

公开回滚集保留 build 2261；旧 build 2258、未发布候选 2278 和旧 Runtime 0.1.2 的本地包已移入唯一 `Trash/Build/Release-Staging/`，移动前后 44 个文件的相对路径、总计 7,736,965,658 字节及逐文件 SHA-256 完全一致，最终删除由用户操作。公开集合按策略保留两个桌面构建、五个渠道、一个 Runtime，Releases 与 Tags 对齐。后续仅记录交付结果的文档提交不重写已经签名发布的安装包，也不改变其源码身份。

GitHub Actions 只保留四项职责：`Check code` 自动验证应用、Runtime 和仓库结构，`Deploy website` 部署官网，`Release Software` 统一签名并发布五款软件，`Release runtime` 构建并发布 WSL 镜像。运行记录不是源码分支；旧分支的失败应先在当前源码复现和修复，不盲目重跑历史提交。

每次用户任务的最终交付都必须运行上述四个工作流，不能以其中一个成功替代另外三个。软件发布必须同步完成五版构建、签名、不可变 Release、五个更新渠道、网站下载、本机五版更新和公开地址验证；Runtime 工作流也必须实际完成构建、发布和产品可用性核对。外部审批或专用构建器不可用时，明确保留为未完成阻塞，不得把已提交源码或通过检查描述为完整交付。

`Release runtime` 需要带 `dronedream-runtime-builder` 标签的专用 Linux x64 runner；触发之前确认该机器在线。没有注册机器时应恢复构建机器，不能以跳过镜像构建或仿真验证的方式制造成功记录。上传失败先检查现有发布资产是否完整，再决定恢复上传或重新构建，不覆盖已经公开的不可变版本。

Runtime 内容发生变化时必须递增 `DRONEDREAM_RUNTIME_VERSION`，并在同一次产品提交中把桌面端生产清单地址指向该版本的不可变 Release。只增加 `beta.N` 标签而保持内部语义版本不变，产品管理器会正确拒绝将其视为升级；只发布新 Runtime 而不更新桌面清单地址，也不会让已安装软件发现新候选。

- 源码事实以审查后的提交为准；本地构建目录不是发布事实源。
- 发布暂存位于 `Build/Release-Staging`，只保留当前源提交和版本的完整五版本集合。
- 正式发布以 GitHub Release 资产、摘要、签名和发布清单为准。
- 本机缺少自动更新签名私钥时，先检查 GitHub Actions 的 `TAURI_SIGNING_PRIVATE_KEY` Secret 和 `Release Software` 工作流。可将同一源提交的五版安装包、摘要和收据上传到草稿 Release，由该工作流统一签名、发布五款软件、部署官网并完成保留清理；不要求用户导出或在聊天中提供私钥。自动更新签名与 SignPath 的 Windows 发布者签名是两件事，不能混为一谈。
- PR 或发布说明应写清具体触发条件、修改后的行为和验证证据，不保留无关的尝试过程。
- 桌面更新后核对五个图标和快捷方式。应用图标缺失、登录后进入错误产品页或安装器误关兄弟版本均视为交付失败。
- 只生成安装器而未安装复验，不能称为软件已经更新。
- 更新后必须以旧版真实本地状态启动一次：验证合法旧库原位升级，确认物理损坏库会被保留到应用恢复目录并自动建立可运行新库；首屏需在有界时间内进入工作台或给出简短可重试错误，不能无限停在 90%，也不能向界面泄露 traceback、源码路径或数据库位置。

## 8. 证据管理

2026-10-22 首屏回退核查：10 月 21 日的五版打包源码没有包含 10 月 12 日已完成的校园插画首屏。当前已恢复到产品源码并完成前端布局检查，但未更新已安装版本。另发现安装内组件收据仍记录旧 Core 哈希，与后来替换的 Core/CLI 不符。恢复验收前必须重新建立产品提交、Core 源码、构建收据与五版安装实际文件的一致性；不能直接重装旧安装器，也不能以单独替换 GUI 文件冒充全部组件更新。具体截图与布局收据在 `TestRuns/Startup-Restore-20261022`，仅证明前端布局。

2026-10-22 首屏主题补充：已生成并接入 Universal 紫、SIM 蓝、LAB 绿、FIELD 橙的背景插画，AGENT 保留红色；改色包括图片中的机身标志、灯带、飞行路线和终点。Google/GitHub/Slack 的具名快捷登录已接入原生 PKCE 浏览器流程，并新增网站 consent 提供商衔接。发布时必须同步网站与桌面端（包含 `/oauth/consent/` 规范路径），不能仅放出按钮或仅更新桌面端。五版 40 项隔离前端布局检查、287 项不同前端测试、20 项原生认证测试及前端构建通过；真实第三方登录、五版安装更新和完整飞行验收仍未完成。证据与图片编辑提示词在 `TestRuns/Launcher-Themes-Social-20261022`。

- 每次仿真创建新的不可覆盖目录和运行身份。
- 最少保留输入任务、版本/提交、地图和机型身份、规划结果、遥测摘要、碰撞事件、模型调用摘要、载荷事件、最终状态和哈希收据。
- 大体积原始流、重复源码清单、临时数据库、沙箱和可重建日志只在定位问题所需期限内保留；最终候选确认后压缩为必要 JSON、Markdown、摘要和签名收据。
- 用户实验 jobs/trials/artifacts 只能走产品删除流程，不能手工删除文件导致数据库和证据链不一致。
- 旧失败不能被新成功覆盖。新成功可以允许旧大文件进入待删除区，但必须先保留根因摘要和最终收据。

## 9. 清理规则

### 工作区验收目录

`TestRuns/` 按要复查的对象分为 `aircraft/`（单机型）、`compatibility/`（机型与地图组合）、`scenes/`（场景与相机）和 `software/`（软件、安装及升级）。类别下用小写短名，多个单词用连字符。一个测试只有一组结果时直接放文件。多次运行需要分别留证时才增加机型、地图或运行编号这一层，已有证据不得覆盖。

旧收据内的路径记录的是运行当时的位置，保留原文。按下表在工作区查找同一批文件。

| 原 TestRuns 目录 | 现位置 |
| --- | --- |
| `aircraft`、`tiltrotor-topic-probe` | 原机型记录仍在 `aircraft/`，主题探针在 `aircraft/tiltrotor-topics/`。 |
| `aircraft-map-matrix`、`aircraft-map-adjustment`、`aircraft-map-acceptance` | 分别在 `compatibility/matrix/`、`adjustment/`、`acceptance/`，保留原机型及地图子路径。 |
| `helsinki-map-qualification`、`aircraft-map-qualified` | 分别在 `compatibility/helsinki/`、`compatibility/vuosaari-tiltrotor/`；后者直接存放原 Tiltrotor／Vuosaari 运行文件。 |
| `aircraft-map-matrix-formal`、`aircraft-map-planning` | 两次 X500 Front LiDAR 的 Kumpula 输入与规划记录分别在 `compatibility/kumpula/inputs/`、`compatibility/kumpula/planning/`。 |
| `formal-kumpula-qualification` 及同前缀的四组诊断 | 在 `compatibility/kumpula/` 按 `baseline`、`executor`、`mavsdk`、`world-name`、`flight-control` 查找。前四组是 X500 Front LiDAR；最后一组保留三个机型子目录。 |
| `maps`、`city-maps`、`photo-scenes` | 分别在 `scenes/geometry/`、`scenes/cities/`、`scenes/photos/`。 |
| `DroneDream`、`startup`、`runtime-setup`、`Runtime-Upgrade-Recovery` | 分别在 `software/integration/`、`software/startup/`、`software/runtime-setup/`、`software/runtime-recovery/`。 |

- GitHub Actions 只保留四个工作流定义，每种工作流只保留时间最新的一条运行记录。每个现有工作流结束时删除自身更旧的已完成记录；正在运行或排队的任务不在执行中删除，结束后由同一规则再次收敛为每种一条。尚未运行过的发布工作流不为填充历史而启动。此限制不删除 Release、Tag、更新渠道或 Git 源码历史。

### 可重新生成

- 各工作树 `desktop/src/target` 等 Rust/Cargo 构建缓存。
- `codex-cache`、构建 `temp`、npx 下载缓存和已结束的 Runtime 临时探针目录。
- 已被新版本替代且有完整收据的 staging/build 副本。

清理前确认相关进程已停止、路径被 Git 忽略或有可重建来源，并记录文件清单及大小。

### 限期保留

- Candidate/Staging：每个源提交和版本保留最近一次完整五版本集合，通常不超过 14 天。
- 界面检查：保留最终截图、receipt 和失败根因，通常不超过 30 天。
- 浏览器下载：保留当前待测安装器及摘要；相同重复下载和已替代安装器在测试结束后移出。
- Runtime 数据库备份：只保留产品能够识别的最近 5 份普通 `.db` 备份。

### 必须保留或走正式流程

- 脏 Git 工作树、未推送提交、唯一恢复材料、迁移收据、当前安装目录、凭据、Runtime 所有权标记和 VHDX。
- 用户实验数据及其数据库关联。
- 无法证明来源、哈希或可恢复性的唯一安装器和唯一测试证据。

确认可丢弃的文件统一移入工作区 `Trash/`，由用户最终删除。Git 恢复包保存在 `Archive/`。移动前后按相对路径、文件数和字节数核对。保留上述发布回滚集、用户实验数据和迁移证据。

## 10. 历史资料的处理

旧 `Documents/Code-Handoff` 中的大量 `source-inventory-*.json` 是不同时点生成的完整源码清单，单份约 24–30 MiB，彼此高度重叠；它们不是当前源码，也不应继续作为日常文档。旧课程代码、PPT 生成脚本、图片素材、阶段交接和过时运行命令同样不进入精简后的文档主目录。

历史材料移动前后在内存和对话中核对路径、文件数、总字节及必要摘要；不新增审计、扫描或整理报告。需要追溯旧阶段时优先查 Git 历史和已有的运行收据，不恢复整批重复源码清单。

### 已合并的构建与界面经验

以下保留原 `BUILD_AND_RELEASE_LESSONS.md` 的有效经验，后续直接更新本手册，不再新增独立事故笔记。

- 设置页需要检查所有界面语言的文字裁切和内部滚动。2026-08-13 的历史检查使用 860×500 设置面板及 1337×800、1440×900 窗口；这只是当时的检查范围，不能替代当前布局与安装版验收。
- 网站构建使用发布配置要求的 `VITE_SUPABASE_PUBLISHABLE_KEY`，不能沿用旧匿名密钥变量名。构建环境值只传入相应子进程，不污染 Vitest 等后续检查。构建失败后确认未发布半成品，修复再重新生成产物。
- 数据库迁移的联表 CTE 应显式限定 `cards.created_at`、`cards.card_id` 等同名列，并在事务末尾检查预期库存；失败应回滚，不能留下部分数据。
- 前端 npm 命令从当前 `apps/web` 运行，或从仓库根使用 `npm --prefix apps/web …`。旧笔记中的 `frontend` 路径已退役。
- 首次偏好加载不能因语言或外观等展示状态变化而反复执行；需要保留初始化时的 fallback 快照，避免后续保存触发重新加载。
- `dist`、`site-dist`、临时数据库工具目录和探索性截图属于生成物。保留最终验证证据，再将被替代的产物移入 `Trash/`；密钥不得进入构建日志、截图、提交或文档。
