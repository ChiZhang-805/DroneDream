// Curated from the public Manual, Products, CLI, account UI and shipped CoCo behavior.
// Update these small, reviewable facts with product changes. Never ingest private workspaces.
export const knowledge = [
  {
    "id": "overview",
    "title": "DroneDream overview",
    "url": "https://getdronedream.com/manual/",
    "tags": "DroneDream 无人机 项目 什么 介绍 overview introduction mission",
    "text": "DroneDream connects mission planning, maps, aircraft, simulation, tuning and operations in a shared project. The operator remains in charge. Natural-language requests express an outcome; aircraft, map, payload, route and return plan must be reviewed before execution. Website CoCo is a product consultant, not an aircraft controller.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "editions",
    "title": "Choose an edition",
    "url": "https://getdronedream.com/product/",
    "tags": "版本 区别 选择 开始 universal sim lab field agent edition beginner start",
    "text": "Universal brings the whole workflow together. SIM focuses on virtual flight rehearsal; LAB on controlled hardware testing and tuning; FIELD on operational aircraft preparation and monitoring; AGENT on natural-language mission planning. Choose Universal when moving between stages. These are workspaces in the same DroneDream project, not separate accounts. Actual availability depends on the current published release and hardware.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "coco",
    "title": "CoCo in the Manual",
    "url": "https://getdronedream.com/manual/",
    "tags": "CoCo 关系 姊妹 ios iphone 手机 companion mobile",
    "text": "CoCo is DroneDream’s sister companion app for iPhone and uses the same DroneDream account and managed model service. The iPhone app is in private TestFlight testing; do not offer a public TestFlight invitation or claim App Store availability. Website CoCo provides free project consultation without login and without deducting personal app allowance. It cannot run a drone mission or access a user’s private workspace from this chat.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "account",
    "title": "Account help",
    "url": "https://getdronedream.com/coco/#account",
    "tags": "账号 登录 注册 密码 验证码 邮箱 google github slack account login sign in password recover code",
    "text": "DroneDream and CoCo share an account. Website account sign-in supports configured social providers and email/password. Account recovery offers email-code sign-in and password reset by email code. Registration verifies an email code. Use Sign-in help on this website to begin. Never request a password, verification code, API key or private account details in consultation. A social-login account may need email-code recovery or a password set before password sign-in on iPhone.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "install",
    "title": "Installation guide",
    "url": "https://getdronedream.com/manual/",
    "tags": "安装 下载 windows 系统 runtime wsl install download requirements",
    "text": "Use Download Universal or the Products page for the published installer. The Windows application manages its local Runtime, which provides the execution environment. Runtime readiness is distinct from launching the UI. Follow the installer’s prerequisites and Runtime setup checks. Do not claim macOS/Linux installers or specific RAM/GPU requirements without current release documentation. Use the website’s current download links, not guessed asset URLs.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "runtime",
    "title": "Runtime troubleshooting",
    "url": "https://getdronedream.com/manual/",
    "tags": "运行 环境 runtime wsl 下载 失败 故障 repair setup startup",
    "text": "The local Runtime is the execution environment behind DroneDream. Use the product Runtime installer/manager for installation, readiness and recovery. Do not delete or manually move Runtime files or WSL disks. If startup fails, ask for the visible error and current installation stage; check Runtime readiness before attempting a mission. A frontend that opens is not proof the simulator or flight backend is ready.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "mission",
    "title": "Plan a mission",
    "url": "https://getdronedream.com/manual/",
    "tags": "任务 自然语言 起飞 取件 送货 路线 mission plan delivery flight route",
    "text": "Describe the goal in everyday language, with pickup/destination and payload if relevant. Select the relevant map and aircraft. The Agent uses project context and asks for essential missing information instead of requiring raw coordinates or engineering parameters. Review the plan and safety checks before confirming. Simulation results and real aircraft execution are distinct; a generated route is not evidence a flight occurred.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "simulation",
    "title": "Flight rehearsal",
    "url": "https://getdronedream.com/manual/",
    "tags": "仿真 模拟 sim simulation rehearsal safety",
    "text": "SIM rehearses flights in virtual worlds. Review the selected aircraft, map, payload, route and return point. Observe the mission result and replay/log evidence; do not equate a screenshot, scripted hover or generated plan with completion of a natural-language mission. Virtual rehearsal does not guarantee real-world safety.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "maps",
    "title": "Maps and aircraft",
    "url": "https://getdronedream.com/manual/",
    "tags": "地图 机型 导入 无人机 map aircraft import",
    "text": "Maps connect place names with physical locations; use the map containing the requested mission area. Check the takeoff area, destination, narrow passages, obstacles and safe landing space. Aircraft configuration must fit the route, payload and battery reserve. If a location name is ambiguous, clarify the specific entrance or landing point instead of inventing coordinates.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "pricing",
    "title": "Plans and allowance",
    "url": "https://getdronedream.com/pricing/",
    "tags": "收费 免费 价格 额度 订阅 用量 price pricing free quota allowance plans cost",
    "text": "Website CoCo project consultation is free and separate from personal managed-model allowance. Temporary rate and daily service limits can apply. DroneDream app model usage and paid plans are shown on the Pricing page and in the account’s Usage history. Do not invent prices, balances, remaining credits, discount offers, or entitlements. Using a personal provider connection may incur that provider’s charges.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "privacy",
    "title": "Privacy and data",
    "url": "https://getdronedream.com/privacy/",
    "tags": "隐私 保存 数据 历史 同步 privacy data storage sync history",
    "text": "Website consultation sends the submitted question and up to three previous turns to DroneDream’s server and configured AI provider. Conversation text is kept only in current page memory and cleared by refresh; the consultation service does not persist transcript text. Short-lived daily-hashed usage counters support abuse controls; infrastructure/provider retention follows their policies. CoCo iPhone chats and files are on-device, separated by account, without cross-device sync. Sending a chat shares relevant text and enabled context with its model service. Sign-out preserves local chats and pauses reminders.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "cli",
    "title": "Command line",
    "url": "https://getdronedream.com/cli/",
    "tags": "命令行 cli terminal automation python sdk",
    "text": "DroneDream has a CLI entry on this website for command-line workflows. Consult the CLI page for current installation and command syntax. Do not invent shell commands, SDK signatures or flags. Website CoCo can point to documentation but cannot execute local commands or access a computer.",
    "reviewed": "2026-12-04"
  },
  {
    "id": "support",
    "title": "Troubleshooting",
    "url": "https://getdronedream.com/community/",
    "tags": "帮助 报错 问题 支持 联系 support error troubleshoot help",
    "text": "For troubleshooting, first identify the product (website, CoCo iPhone or DroneDream desktop), the attempted action and the exact visible error. Do not ask for secrets or full private logs. Account problems use Sign-in help; Runtime and mission setup use the Manual; general project discussion uses Community. CoCo consultation cannot inspect a private account, change billing or guarantee a release date.",
    "reviewed": "2026-12-04"
  }
] as const;
