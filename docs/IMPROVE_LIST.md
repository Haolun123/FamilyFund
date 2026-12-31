# FamilyFund 功能改进清单

> **最后更新**：2026-12-31
>
> 本文件只做状态跟踪和优先级排序。详细设计见各 `DESIGN_XXX.md` 文件。

---

## ✅ 已完成功能

| 功能 | 实现位置 |
|------|---------|
| Web与Obsidian大类收益表增加年化折算(TWR)，复用原净值引擎及30天门槛，现金／未持有类别留空；保持Obsidian金额两列位于末尾 | src/asset_group_performance.py、obsidian_sync.py；计算、页面、Markdown及GitHub发布回归测试，见DESIGN_ASSET_GROUP_PERFORMANCE.md |
| Obsidian大类收益表将市值和累计盈亏移到末尾，保留数值与Web表格顺序；Weekly Update和GitHub发布共用 | src/obsidian_sync.py；列顺序与单元格对应关系回归测试，见DESIGN_ASSET_GROUP_PERFORMANCE.md |
| 恢复Dashboard GitHub发布认证：重新加载宿主机现有SSH身份并重建失效的可信主机文件挂载；设置脚本刷新已有文件保留inode，避免重复运行破坏单文件挂载 | scripts/setup_github_publish.py；文件描述符／inode、首次创建和软链接拒绝回归测试，见DESIGN_GITHUB_PUBLISH.md |
| 儿子基金取消未来快照日期限制及日期选择器上限，支持节假日前提前按周五做账；保留日期顺序、流水归属和真实报价日期 | src/son_bookkeeping.py、dashboard/app.py；跨年及提前保存回归测试，见DESIGN_SON_BOOKKEEPING.md |
| Web与Obsidian主基金／儿子基金增加权益、固收、黄金的大类净值和TWR、含现金占比及累计盈亏；现金只展示余额，清仓再建仓保持历史净值 | src/asset_group_performance.py、nav_engine内部可选参数及共用页面；108项相关测试，见DESIGN_ASSET_GROUP_PERFORMANCE.md |
| Obsidian主基金／儿子基金看板增加每个标的的记录净值／价格、代码、原始币种和快照日期；按用户约定统一使用各自最新保存日期，去掉未记录／待确认提示 | src/obsidian_sync.py、src/github_publish.py与Weekly Update同步；51项相关测试，见USER_MANUAL.md |
| 修复GitHub发布快照最大回撤被放大100倍：引擎百分数先转小数比例，再交给既有Markdown导出器；保留净值算法和CSV | src/github_publish.py；40项相关测试，12-25快照已纠正为-3.99并推送，见DESIGN_GITHUB_PUBLISH.md百分数口径 |
| 净值刷新整轮20秒预算：4线程／同源2任务、查询间隔、429冷却、报价及汇率去重、部分成功与迟到隔离；两只基金展示耗时和失败项 | src/price_fetcher.py、dashboard/app.py；49项相关测试；真实主基金20.01秒部分成功、儿子基金1.93秒全部成功，CSV未变，见DESIGN_PRICE_REFRESH.md |
| 侧边栏GitHub发布：两只基金各自日期、同日内容识别、离线生成周报／快照／每日清单、显式提交和失败重试；Docker沿用Mac SSH agent，保留人工笔记及其他目录 | src/github_publish.py、scripts/setup_github_publish.py及Dashboard；容器64项相关测试＋宿主机2项配置测试通过，真实12-25快照已发布，见DESIGN_GITHUB_PUBLISH.md |
| 研报来源跨Harness归档约定：PDF留iCloud FamilyFund，Obsidian/GitHub/GCP同步主稿与可追溯底稿，兼容现有目录名 | CLAUDE.md、AGENTS.md；见DESIGN_RESEARCH_LIBRARY.md归档规则；全局与vault入口同步 |
| 每日市场推送加入红利低波及持仓个股估值、现行条件和研报价格情景；私有知识库Git副本、日期/SHA、回退与UTF-8分页 | push_manifest.py、daily_positions.py、daily_push.py；见DESIGN_DAILY_HOLDINGS_PUSH.md |
| 按用户要求停用GCP的FlightRMS服务、自启及航空周／月报；保留市场温度计工作日08:30任务及所有航空历史数据 | 见DESIGN_CLOUD_WORKLOAD_MIGRATION.md第十四节；实机确认inactive／disabled、航空进程0、市场任务原文未变，原配置已备份 |
| 手工家庭年度财务复盘skill：全年收支、SAP、家族本金与共享损益、净资产衔接及下一年预算；不新增UI或自动任务 | [docs/skills/annual-financial-review/SKILL.md](skills/annual-financial-review/SKILL.md)；2026Q4与年度预结账已完成，报告／流水底稿保留私人iCloud；固化提前记账、公积金、分期及分红去重口径 |
| Dashboard只加载当前Tab，修复Son Fund被隐藏页面行情查询阻塞；切换保留文本、确认框、表格和草稿 | dashboard/app.py＋src/dashboard_navigation.py；43项相关测试，容器真实账户约1秒显示且CSV未变 |
| GCP每日cron兼容POSIX shell：独立启动脚本载入环境、导出变量及记录启动错误，修复dash不支持source导致的漏推送 | scripts/run_daily_push.sh；tests/test_daily_push_launcher.py，3项回归在本机与GCP通过；保留航空两项cron |
| AWS后台迁移至GCP：独立Python环境、FlightRMS服务与三项cron、历史校验、gcp alias及ff-pull切换；弃用腾讯计算节点 | 见DESIGN_CLOUD_WORKLOAD_MIGRATION.md；保留源备份与单写方，相关测试及隔离报表验证通过 |
| 生产旧版QVIX跳过NaN／无穷／非正值尾行；航空订座曲线6／7列历史统一且保留全部1696行 | GCP生产迁移修复，原文备份及3个QVIX回归用例；本地市场模块已有更完整的日期处理 |
| 主基金与儿子基金报价日期写入兼容pandas 3：处理CSV推断的数值绑定列及全空日期列，修复刷新和手动确认的dtype报错 | src/price_fetcher.py + src/son_bookkeeping.py；覆盖CSV重读、价格/汇率绑定、原数据保留及Son刷新页面回归测试 |
| Market手动／自动值按记录时间选择：刷新成功替换旧手动值，失败保留；QVIX跳过空行、展示行情日期与逐项刷新状态 | src/market_monitor.py + dashboard/app.py；含手动值过期、强制刷新、失败回退和NaN缓存回归测试 |
| 场内美股ETF三只优先用交易所价格；主基金和儿子基金保留真实报价日期，手填日期明确确认 | src/price_fetcher.py、src/son_bookkeeping.py及对应页面；不伪造周五净值 |
| 儿子基金周更新：默认当周周五、保留手选日期；复用主基金定投文本解析，文本/短信任选，统一生成买入流水并保存 | src/dca_text_parser.py + src/son_bookkeeping.py + dashboard/app.py；见DESIGN_SON_BOOKKEEPING.md |
| Portfolio基金总览展示净现金，与总资产统一使用最新快照，日期筛选仅影响折线图 | dashboard/app.py |
| Son Fund记账修复：短信/手工/入金写入真实流水、Cash份额同步余额、禁止重复／倒序快照日期、保存前现金核对与失败回滚；未来日期限制已于2026-12-31取消 | src/son_bookkeeping.py + dashboard/app.py Son Tab；见DESIGN_SON_BOOKKEEPING.md |
| 年化收益率（TWR）/ 最大回撤 / XIRR / 夏普 / 卡尔马 | `src/nav_engine.py` |
| 数据原子写入 + 自动备份（保留30份） | `nav_engine._atomic_write_csv` |
| 基准对比（CSI300/S&P500/CPI/M2） | `src/benchmark.py` |
| 风险集中度警示 + 货币敞口可视化 | `dashboard/app.py` Tab1 |
| 市场温度计 + 定投矩阵（5标的）| `src/market_monitor.py` Tab5 |
| 美债10Y收益率展示 | `src/market_monitor.py` Tab5 |
| 黄金 MA200乖离率×VIX 矩阵 | `src/market_monitor.py` Tab5 |
| 个股基本面面板(芒格信号面板,持仓个股动态拉取,yfinance + akshare 双源)| `src/fundamentals.py` Research Tab(2026-05-28 从 Market Tab 迁出)|
| AH 股溢价监测（溢价率 + 1年分位数，动态增删标的）| `src/ah_monitor.py` Tab5，见 `DESIGN_AH_MONITOR.md` |
| 每日企业微信推送 | `src/notifier.py` + `scripts/daily_push.py` |
| NCF 全资产写入调仓辅助器 | `dashboard/app.py` Tab2 |
| Weekly Update 重算市值 | `dashboard/app.py` Tab2 |
| transaction.csv 基础设施 | `dashboard/app.py` Tab2 |
| SAP 盈亏分析（Own/Move/Combined） | `dashboard/app.py` Tab4 |
| 定投策略回测（固定 vs 矩阵） | `src/backtest.py` Tab6 |
| 季度财报（资产负债表 + 瀑布图） | `src/quarterly_engine.py` Tab7 |
| 收益归因分析（TWR 口径，7个时间范围）| `dashboard/app.py` Tab1 Section5 |
| 再平衡建议（偏差柱状图 + 温度计信号）| `dashboard/app.py` Tab1 Section6 |
| AI 周度评估（GLM-4-flash）| `src/ai_weekly.py` Tab1，见 `DESIGN_AI_WEEKLY.md` |
| PDF 报告（6页 A4 横版） | `src/pdf_report.py` |
| 人生阶段规划（里程碑支出曲线 + FI情景对比）| `src/life_stages_engine.py` + `dashboard/app.py` Tab1 Section7，见 `DESIGN_LIFE_STAGES.md` |
| 定投管理模块（DCA Manager）| `src/dca_manager.py` + `dashboard/app.py` Tab5 底部，见 `DESIGN_DCA_MANAGER.md` |
| 弹药池与现金流压力测试 | `dashboard/app.py` Tab5 DCA下方，见 `DESIGN_AMMO_POOL.md` |
| Weekly Update 自动化（净值刷新 + 短信解析）| 见 `DESIGN_AUTO_WEEKLY.md` |
| 财务独立测算 + 储蓄率追踪 | 见 `DESIGN_ANALYTICS.md` |
| HTML/PDF 报告全面切换 | Portfolio / Quarterly |
| 合成标普β定投（建信纳指+道指预付池，绕开QDII溢价）| `src/synthetic_sp.py` + `dashboard/app.py` Tab2 步骤一后，见 `vault/essays/synthetic_sp500_ndx_dow_qdii_premium.md` |
| 短信解析格式A-F（博时/南方/招行黄金/摩根/建信）| `src/sms_parser.py` 2026-08-14 |
| SAP.DE 刷新净值同步更新 EUR/CNY 汇率 | `src/price_fetcher.py::_fetch_sap_with_fx` 2026-08-17 |
| 新建仓 transaction.csv 写入占位名 bug 修复 | `dashboard/app.py` Weekly Update 步骤三 2026-08-17 |
| Weekly Update 保存快照后自动生成 MD 周报 | `src/weekly_report.py` 2026-08-17 |
| 合成标普β抵扣强制检查（纳指超额时 block 保存）| `dashboard/app.py` 保存逻辑 2026-08-17 |
| 仓位管理与组合架构（P1-P12）| 见 `DESIGN_PORTFOLIO_ARCHITECTURE.md`,2026-05-22 完成 |
| F4 PB/PE 历史分位（A 股 akshare + 港股 eniu 长期参考）| `src/position_percentile.py`,2026-05-23 |
| 组合压力测试 + What-If 动态目标 | Tab1 Section7,2026-05-23 |
| 芒格信号面板（4 区 2x2:估值 / 多维位置 / 质量 / 决策）| Research Tab,2026-05-23 |

---

## 已移除功能

- 2026-11-30：移除Father Fund与Family Summary入口及专用实现；主基金／儿子基金报价日期函数迁至price_fetcher，保留pandas 3修复。父亲历史账本、既有报告与Obsidian文档不动，不记录外部入金。相关设计和简化校验TODO改为历史记录，后续不再实施。
- 2026-11-04：按用户要求移除10th Man标签页、专用模块及MCP审查工具。历史报告保留，AI周评及其兼容配置继续使用。

## 🔧 待实现功能

**测试契约待复核（2026-11-04发现）**：完整测试为566 passed / 28 skipped / 20 failed；失败涉及AH、DCA、FI、基本面历史、QVIX的config/cache路径及目录创建，旧ETF_Stock分类、NAV年化/XIRR返回预期。失败模块本轮均未改动，需另行确认应更新测试还是修复实现。

### P2 — 随时可做

| # | 功能 | 设计文档 | 前置条件 |
|---|------|---------|---------|
| 14 | **SAP内部卖出误计基金外部取款**：无费内部调仓复现NAV从1变1.25；区分真实归属与内部买卖，复核NAV／XIRR及相关导出 | [复现与修复边界](TODO_SAP_SALE_FUND_NAV.md) | 当前无SAP卖出流水；实际减持前修复并补回归，同周归属／买卖不能仅按NCF正负区分 |
| 13 | **SAP历史估值回填**：优先验证GuruFocus德国SAP（XTER:SAP）的5年日频PE TTM、PB、PS序列及API权限；统一报价／财报口径后计算分位，保留自建样本作为兜底 | [每日持仓推送设计](DESIGN_DAILY_HOLDINGS_PUSH.md)；[GuruFocus历史指标API](https://www.gurufocus.com/data-api/stocks/indicator-history) | 尚未取得完整序列及验证调用权限；纽约ADR与德国普通股分开，不把相对中位数折价或行业排名当历史分位 |
| 1 | ~~**鲨鱼记账解析 + 季度现金流分析**~~ | ✅ 完成，见 `src/cashflow_engine.py` + Quarterly Tab | — |
| 2 | **F5 商品价格抓取**(Brent + 黄金 + 铜 + WTI + 铁矿石)| `DESIGN_PORTFOLIO_ARCHITECTURE.md` F5 节 | 中海油接近建仓窗口(Brent < 60 + PB < 1.0)时再做,当前不需要 |
| 3 | **短信解析 UX 改进**(防"幽灵漏加")| 见下方"已知隐患"详述 | 当前靠对账纪律兜底,可缓行 |
| 3b | ~~**短信解析支持新建仓**（未匹配条目 UI 内完成建仓）~~ | ✅ 2026-08-18 完成 | — |
| 7 | **Weekly Update 自动生成 MD 周报** | 见下方详述 | ✅ 2026-08-17 完成 |
| 8 | **合成标普β抵扣强制绑定短信解析** | 见下方详述 | ✅ 2026-08-17 完成 |
| 4 | ~~**修复 7 个 stale tests**~~ | ✅ 2026-08-18 完成，529 passed 0 failed | — |
| 5 | ~~**Dashboard 首次加载慢优化（tabs → 条件渲染）**~~ | ✅ 2026-12-19实现当前Tab条件执行及输入保留 | 当前页面自身外部接口耗时由对应模块处理 |
| 6 | ~~净资产核对公式：区分经营性 vs 资本性现金流 + 补 SAP 归属薪酬~~ | ✅ 2026-07-01 完成 v3，残差从 -1.27% 收敛到 +0.04%；设计见 `DESIGN_NET_WORTH_RECONCILIATION.md` | — |
| 10 | **historical_cost 均价算法：A股/场内ETF卖出后用券商均价法冲减** | 见下方详述 | transaction.csv 积累足够卖出记录后（3-6个月）再做；目前场外基金（大头）用纯均价法已正确，个股/场内ETF偏差边validate边调整 |
| 11 | **子基金：儿子教育/安家基金（独立CSV）** | 见下方详述 | 待实现；先手动在基金App定投，时机合适再接入FamilyFund跟踪 |
| 12 | **数据目录重构** | 见下方详述 | 子基金上线后再做；主基金稳定运行中，不急 |
| 9 | ~~**短信解析自定义模板**（新基金公司格式自助配置）~~ | 不做：新格式频率低（1-2次/年），靠 Claude Code 加正则永久覆盖，性价比更高 | 2026-10-23 决定不做 |

### P3 — 需前置数据积累

| # | 功能 | 设计文档 | 前置条件 |
|---|------|---------|---------|
| 1 | **调仓决策质量复盘** | `DESIGN_ANALYTICS.md` | transaction.csv 积累 3-6 个月 |
| 2 | **FIFO 已实现盈亏** | — | transaction.csv 积累 3-6 个月 |
| 3 | **现金分红方案 C** | `DESIGN_DIVIDEND.md` | 见设计文档 |
| 4 | **Portfolio Tab 区间分析模式** | 见下方"待沉淀设计" | 数据积累 12 个月以上 + 用户有 3+ 次"想看历史区间但当前工具给不了"的实际场景 |

### 元层面待办(非紧急)

| # | 项 | 触发点 |
|---|----|-------|
| 1 | 能力圈定义填充 | 用户主动提议时(`memory/user_capability_circle.md` stub)|
| 2 | ~~Memory → GitHub 私有 repo 迁移~~ ✅ 2026-06-04 完成 | ~/.claude/projects/ 整体作为 git repo,4 项目共 23 memory,见 memory/project_memory_sync_plan.md |
| 3 | **合成标普β框架重新评估**（QDII额度受限导致框架失效）| 9月观察QDII额度是否放出；若纳指长期买不满目标，考虑放弃合成框架，改为道指+纳指各自独立定投（见 `qdii_premium_analysis_2026.md` 第十一节）|

---

## 📐 待沉淀设计（已讨论，暂不实施）

### Portfolio Tab 区间分析模式（2026-06-06 讨论，暂搁）

**触发原因：** 用户发现 Portfolio Tab 的 "🔧 筛选与导出" 控件名暗示作用于全部内容，但实际上日期范围/类别筛选只作用于折线图，KPI / 饼图 / HTML 报告均使用全量数据。

**已落地的临时措施（方向 A，2026-06-06）：**
- 控件名改为 "🔧 图表显示与导出"
- 加 caption 明确"日期范围仅作用于本页折线图"
- "资产类别"控件标记"（分类 NAV 折线图）"
- 语义层面统一，消除 UX 认知摩擦

**未来完整实现（方向 B，待数据积累后评估）：**

新增 "📊 区间分析模式" 开关。开启后所有展示按选定区间重算：

| 元素 | 当前行为 | 区间模式行为 |
|------|---------|-------------|
| 总资产 KPI | 最新值 | 区间末日值 |
| 单位净值 | 最新 | 区间末值 |
| 累计收益 | 全局收益 | 区间收益（区间末值 - 区间起始值 - 区间内入金） |
| 年化收益率 (TWR) | 全周期 | 区间 TWR（重跑 nav_engine 子区间） |
| XIRR | 全周期 | 区间 XIRR |
| 夏普 / 卡尔马 | 全周期 | 区间重算 |
| 最大回撤 | 全周期 | 区间内最大回撤 |
| 持仓数 | 当下 | 区间末日 |
| 资产配置饼图 | 最新截面 | 区间末日截面 |
| 持仓表格 | 最新 | 区间末日 |
| 盈亏分析 | 最新 | 区间末日（成本基准 = 区间起始日的成本） |
| HTML 报告 | 全量 | 按区间重算 |

**核心设计问题（讨论时已识别）：**

1. **KPI 语义切换**："KPI 始终最新" vs "KPI 跟随筛选" 用户预期不一致
2. **累计收益锚点**：区间起始日如何确定"当时的累计投入"？需追溯历史 NCF
3. **TWR/XIRR 子区间**：nav_engine 需要支持任意起止区间重算，而不是只算全周期
4. **截面 vs 区间的天然不匹配**：饼图、持仓表是截面性质，需要明确"用区间末日截面"而非"区间内某种聚合"
5. **HTML 报告**：是"区间报告"还是永远"完整组合快照"？

**为何当前不做：**

1. **数据量不够**：建仓 2 个月 8 个快照，区间筛选信号噪声比极低
2. **真实工作流低频**：日常 Weekly Update / 季报已覆盖主要查询需求
3. **现有替代方案**：Tab1 Section 5 的归因分析已支持 7 个时间窗口（1M/3M/6M/YTD/1Y/全部）
4. **工程量大**：涉及 nav_engine 子区间重算、HTML 模板改造、UX 模式切换

**重新启动条件（任意一个）：**
- 数据积累 12 个月以上
- 用户出现 3+ 次"想看历史区间但当前工具给不了"的真实场景
- 季度/年度复盘需要给配偶/家人展示某个特定时段的报告

**关联原则：** `feedback_mental_load_minimization.md` — 心智压力最小化原则。引入"区间模式"会增加"现在是全局还是区间"的认知负担，当前数据规模下不值得。

---

## 🐛 已知小问题（评估后暂不修复）

- **`fx_service.py` 无重试机制** — yfinance/frankfurter 有隐性 rate limit，激进 retry 易触发限流；失败时 UI 已有 warning
- **SAP Tab 默认价格硬编码** — `sap_price_cache.json` 存于 iCloud，缓存为空的场景在正常使用路径中不存在
- **`load_data()` 缓存散落** — `st.cache_data.clear()` 散落各处，现有 workaround 够用

## ⚠️ 隐患（已识别，待修复，对应 P2-#3）

### 短信解析的"幽灵漏加"陷阱

**问题描述：**
当短信解析后用户对"是否成功更新份额"产生认知偏差时，会发生数据双重错误且不易察觉。

**实际触发链（2026-05-22 真实案例）：**
1. 5/15 那周南方纳指 100 I（021000）实际有 3 笔确认（480 + 320 + 480 = 1280 元），但短信解析时漏掉一笔，transaction.csv 和 portfolio.csv 5/15 行都只记了 480+320=800 元 + 354 份
2. 5/22 那周收到 1 条 480 元定投短信，短信解析正常加了 +212 份
3. 用户 UI 上看到当前 Shares 数字"还是 5/15 旧值"（实际系统已加，但视觉感知滞后/被 update_template 缓存遮蔽），**误以为系统漏加**
4. 用户手动在表格里补加 +212 份
5. 结果：5/22 行 Shares 多加了 ~212 份（共 422 份增量）
6. **误打误撞地，5/22 多加的 212 份正好"修复"了 5/15 漏的份额**——APP 显示份额变成对的，但 NCF/transaction.csv 仍漏 480 元
7. 隐患埋伏：累计 NCF 比 transaction 总额少 480 元，影响成本基准、XIRR、盈亏率

**根本原因：**
- 短信应用后立即触发 `_refresh_prices=True` rerun，UI 反馈被自动刷新覆盖
- 没有"已更新份额: X → Y（+Z 份）" 的明显 diff 高亮
- 用户无法快速验证"系统加对了 vs 漏了"

**修复方向（待实施）：**
1. **应用后高亮 diff**：明确显示 `南方纳指: Shares 19296.82 → 19509.06 (+212.24 份)` 持续 5-10 秒
2. **应用后弹出确认**：列出本次更新的所有标的及份额变化，用户点击确认才进入下一步
3. **份额对账自检**：每次保存快照前，自动校验 `Σ(Shares 增量 × 净值) == Σ(NCF)`，不一致则警告
4. **transaction.csv 反向校验**：保存快照时检查 `Σtransaction == Σ NCF`，发现遗漏则提示

**临时缓解（已落地）：**
- CLAUDE.md 提示用户"短信解析应用后仔细检查每个标的的 Shares 增量是否符合预期"

**修复优先级：** 中 — 不会主动出错，但出错时影响成本基准准确性，且不易察觉（这次靠交叉对账 transaction.csv 才发现）

---

### Dashboard 首次加载慢（对应 P2-#5）

**2026-12-19已完成**：采用Streamlit原生可跟踪tabs＋.open条件执行，保留Tab外观；导航模块保留隐藏页面输入。Son Fund真实账户在容器中约1秒显示，43项相关测试通过。以下为2026-06-30的历史分析，缓存过期后的隐藏页面网络等待已在本次一并隔离。

**现象：** 每次重新打开浏览器/重启 Streamlit 后，首屏加载需 10+ 秒；后续页面交互（点按钮、切 tab）速度正常（<1 秒）。

**根因分析（2026-06-30 排查）：**

1. **Streamlit 的 `with tab_xxx:` 是显示控制，不是执行控制**——9 个 tab 的 5508 行 Python 代码每次 rerun 都会完整执行
2. **首屏渲染累计 45 个 plotly 图表**——每个图需要：Python 侧 plotly 生成（20-100ms）+ JSON 序列化（10-50ms）+ WebSocket 传输 + 浏览器 plotly.js 渲染（50-200ms）。45 × ~200ms ≈ 9 秒
3. **后端 Python 执行其实很快**：实测端到端 <1 秒（imports 530ms + load_data 47ms + 各 tab 数据加载 <100ms）
4. **iCloud IO 不是瓶颈**：实测读 portfolio.csv 0.1ms、写 yf_symbols.json 2ms
5. **基本面 yfinance 拉取不是首屏瓶颈**：缓存命中 200ms，未命中也只在 Research tab 被访问时触发

**已排除的方向：**
- `@st.fragment` 不能解决首次加载——fragment 只优化"交互时的局部 rerun"，首次仍全量渲染
- 提高基本面缓存 TTL 不解决——基本面拉取不在首屏关键路径

**历史候选方案（当前已采用原生可跟踪tabs）：**

方案A：放弃 `st.tabs`，改用 `st.radio` + `if active == "xxx":` 条件渲染
- 工程量：中（重构 9 个 tab 的外层包裹，逻辑零变化）
- 收益：首屏 10s → 2-3s（只渲染当前 tab 的图表）
- 风险：UI 从 tabs 变 radio，视觉降级

方案B：保留 `st.tabs` 视觉 + session_state 追踪当前 tab + 条件渲染
- 工程量：中（hack 写法）
- 收益：同 A
- 风险：依赖 Streamlit 内部行为，可能不稳定

方案C：用 `st.navigation` + `st.Page` 多页面架构（Streamlit 1.36+）
- 工程量：大（每个 tab 拆成独立脚本）
- 收益：天然按需加载
- 风险：tabs 变 sidebar navigation，UX 改变大

**为何暂不实施（2026-06-30 决定）：**
1. **后续交互正常**——只是首次打开慢，使用流畅度受影响有限
2. **使用频率低**——通常一天打开一次，10 秒等待可接受
3. **改造收益不足以匹配工程量+风险**——核心功能没问题，优化属于锦上添花
4. **当前组合管理优先级更高**——花同等时间在投研、复盘、决策上更有价值

**重新启动条件（任意一个）：**
- 浏览器关闭后频繁需要重新打开（一天多次）
- 加入新 tab 后图表总数超过 60 个，加载时间超过 20 秒
- 部署到家庭其他成员设备后，加载慢成为协作瓶颈

**关联原则：** `feedback_mental_load_minimization.md` M1 — 心智压力最小化原则。这是一个典型的"分析清楚但暂不动手"的决策——证据完整、方向清晰、但当前不值得投入工程。

---

### ~~净资产核对公式：经营性 vs 资本性区分（对应 P2-#6，2026-06-30 发现）~~ ✅ 已修复

已在 2026-07-01 v3 一并修复：`cashflow_engine.py` 中 `CAPITAL_TYPES` 已区分经营性 vs 资本性，资本性流入/流出不计入净资产预测。残差从 -1.27% 收敛到 +0.04%。

**根因：** `cashflow_engine.compute_net_worth_reconciliation` 公式错误地把 `Capital_Inflow`（资本性流入,如卖X3 ¥207k）当成"创造净资产"计入预测。

**正确的逻辑：**

| Type 枚举 | 性质 | 对净资产影响 |
|---------|------|------------|
| `Inflow_Salary` | 经营性流入(工资) | **+** 影响 |
| `Inflow_Other` | 经营性流入(政府补贴/保险理赔等) | **+** 影响 |
| `Capital_Inflow` | 资本性流入(资产变现，如卖车) | **不影响**（一进一出） |
| `Capital_Outflow` | 资本性流出(大额资产购置) | **不影响**（一进一出） |
| `Outflow_Major` | 经营性流出(基金外大额支出) | **-** 影响 |

**当前 cashflow_log.csv 的数据问题：**

```
2026Q2,2026-04-15,207000,Capital_Inflow,X3卖出变现  ✅ 正确
2026Q2,2026-05-25,15000, Capital_Inflow,政府补贴   ❌ 错误，应为 Inflow_Other
```

**修复方案（3 项）：**

1. **`cashflow_engine.compute_net_worth_reconciliation`**：
   - 按 Type 字段区分经营性 vs 资本性
   - 只把经营性现金流（`Inflow_Salary` / `Inflow_Other` / `Outflow_Major`）计入预测
   - 资本性现金流（`Capital_Inflow` / `Capital_Outflow`）作为独立项展示但不计入预测
   - 返回字典里改为：`operating_inflow` / `operating_outflow` / `capital_inflow` / `capital_outflow`

2. **`cashflow_log.csv`**：把 2026Q2 政府补贴的 Type 从 `Capital_Inflow` 改为 `Inflow_Other`

3. **UI 显示（dashboard/app.py Quarterly Tab）**：
   - 净资产核对表把"特殊入金"拆成"经营性"和"资本性"两组
   - 资本性单独显示（如"卖X3 ¥207k 资产置换"），但不参与预测计算
   - 残差解读文案更新

**修复后的预期结果：**

```
修正前：
  预测 = 202,487 - 129,623 + 222,000 = 294,864
  实际 = 102,987
  残差 = -191,877 (-1.27%)  ← 包含错误的+¥207k资产置换

修正后：
  预测 = 202,487 - 129,623 + 15,000 = 87,864
  实际 = 102,987
  残差 = +15,123 (0.1%)  ← 真实反映金融资产估值波动（SAP跌+黄金跌等综合）
```

**残差从 -1.27% 收敛到 0.1%**——这才是真正合理的对账,证明公式修正方向正确。

**测试覆盖（修复时必须做）：**
- 单元测试覆盖 `Capital_Inflow` / `Inflow_Other` / `Outflow_Major` 三种 Type 的处理
- 集成测试用 Q2 真实数据验证残差 < 0.5%

**修复优先级：** 高 — 影响 Quarterly Tab 现金流分析的可信度。明天上手即可,工程量小（~30 分钟）。

---

### 短信解析支持新建仓（对应 P2-#3b）

**问题描述：**
新建仓时 portfolio.csv 里还没有该基金的持仓行，短信解析 `matched_code=None`，无法自动建仓。当前 workaround 是提前在 portfolio.csv 加 0 份额占位行。

**建仓 vs 追加买入的区别：**
- **第一条短信**（`matched_code=None`）：建仓操作，`NCF = Total_Value = 金额`，需要用户填写 Code / Name / Asset_Class
- **后续短信**（已有占位行，正常匹配）：正常买入逻辑，`NCF += 金额`，Shares 累加

**期望的 UI 设计：**
1. 解析完所有短信后，把 `matched_code=None` 的条目单独列出，显示"以下基金未找到匹配持仓，请填写：Code / Name / Asset_Class"
2. 用户填完后，该条目自动作为**建仓行**处理（同时在 portfolio.csv 写入 0 份额占位行，以后可自动匹配）
3. 后续同一基金的短信（同一次 Weekly Update 里）按正常买入处理

**临时 workaround（当前已落地）：**
- 新建仓前手动在 portfolio.csv 加一行 0 份额占位行（2026-08-14 建信纳指100 A类即用此法）

**修复优先级：** 中 — workaround 可用，但每次新建仓多一个手动步骤

---

### 短信解析自定义模板（对应 P2-#9，2026-08-18 记录）

**背景：**
每次遇到新格式短信（新基金公司/渠道）：
- 当前：用户发给 Claude Code → 写正则 → 重启 → 才能自动解析
- 期望：用户自助配置一次，永久生效

**两个子问题及现状：**

| 子问题 | 现状 |
|--------|------|
| 解析成功但名字匹配错 | ✅ sms_code_map 已解决（2026-08-18） |
| 新格式第一次解析失败 | 手动填4个字段兜底（parse_error 时展示表单，待实现）|
| 新格式后续解析仍失败 | ❌ 需要自定义模板 or Claude Code 加正则 |

**自定义模板方案设计（待决策）：**

用户贴一条新格式短信，UI 让用户标注日期/基金名/金额/份额/净值各在哪段，系统自动生成正则存入 `sms_patterns.json`，下次同格式自动解析。

**决策依据（用户需思考）：**
- 一年遇到 1-2 次新格式 → 不做，手动填一次 + Claude Code 加正则成本可接受
- 频繁换平台/基金公司 → 做，自定义模板值得投入

**还未做的配套（parse_error 手动填表单）：**
parse_error 条目目前只显示红色错误，用户无法处理。应展示原始短信 + 让用户填：
日期 / 金额 / 份额 / 净值 / 基金名，填完后走正常流程（含 sms_code_map 写入）。
工程量小（~30 行），可独立实施。

### Weekly Update 自动生成 MD 周报（对应 P2-#7）

**触发时机：** 保存快照成功后自动写入，无需手动触发。

**存储路径：** `$FAMILYFUND_DATA/weekly_reports/YYYY-MM-DD.md`（iCloud 同步，可在手机查看）

**报告结构：**

1. **总览**：总资产、单位净值、本周入金，与上周对比
2. **本周交易**：来自 transaction.csv，逐笔列出（日期/操作/标的/金额/份额/净值）
3. **各资产 delta**：
   - 有交易的标的：单独一行，显示市值变化 + 持仓变化
   - 无交易的标的：按类别聚合（美股成长、美股宽基、A股宽基、黄金），只显示市值 delta
4. **合成标普β状态**：预付池余额、本周抵扣金额（来自 `dca_prepaid.json` 的 consumption_log）
5. **资产配置变化**：各类别占比 vs 上周

**数据来源：**
- 本周 / 上周持仓对比：portfolio.csv 最新两个日期的快照
- 本周交易明细：transaction.csv 本周新增行
- 合成标普β状态：`dca_prepaid.json`

**实现位置：** `src/weekly_report.py`（新模块）+ `dashboard/app.py` 保存快照后调用

**修复优先级：** 中

---

### 合成标普β抵扣强制绑定短信解析（对应 P2-#8）

**问题：** 当前抵扣和短信解析是两个独立操作，用户容易先做短信解析保存快照，事后才想起来没做抵扣（2026-08-16 真实发生）。

**期望流程：**
```
短信解析应用
  → 检测到本周有 513400（道指）或 539001（建信纳指）买入
  → 强制展开合成标普β抵扣界面
  → 用户确认抵扣后
  → 才允许进入"保存快照"
```

**检查逻辑：**
- 触发条件：`session_state['update_template']` 中本周有道指或建信纳指的 NCF > 0
- 阻断方式：保存按钮 disabled，显示提示"本周有道指/建信买入，请先完成合成标普β抵扣"
- 解除条件：`dca_prepaid.json` 的 `consumption_log` 中存在本周日期的记录

**实现位置：** `dashboard/app.py` Weekly Update 步骤三保存逻辑

**修复优先级：** 中 — 当前靠人工记忆，容易漏

---

### historical_cost 均价算法：券商均价法（对应 P2-#10，2026-08-24 记录）

**背景：**
`historical_cost.py` 当前对所有标的统一使用"纯均价法"（卖出不改变均价）。但不同资产类型的App/券商显示逻辑不同：

| 资产类型 | 卖出后均价变化 | 当前实现 |
|---------|-------------|---------|
| 场外公募基金（南方纳指、博时标普等）| **不变**（申购加权平均）| ✅ 正确 |
| A股个股/场内ETF（成都银行、腾讯、红利低波等）| **会变**（券商移动加权均价法：盈利卖出均价降，亏损卖出均价升）| ❌ 待修复 |

**券商均价法公式：**
```
新均价 = (原总成本 - 卖出份额 × 实际卖出价) / 剩余份额
```
与纯均价法的区别：分子扣的是"实际卖出收益"而非"均价×份额"，使已实现盈亏冲减到剩余持仓成本里。

**实现条件：**
需要 `transaction.csv` 里有完整的卖出记录（Date/Code/Type/Price）。当前 transaction.csv 从2026-04-10开始，历史卖出记录缺失，算不准。

**前置条件：** transaction.csv 积累足够卖出记录（3-6个月），且用户通过对比App持仓成本验证偏差明显后再做。

**当前 workaround：** 初始均价手动从App抄入，边 validate 边调整。

- **删除 Market Tab 个股基本面面板**（2026-05-28）：功能已被 Research Tab 芒格信号面板完全覆盖（4 区 2x2:估值/多维位置/质量信号/决策状态),保留 Market Tab 会造成"两个面板看同一个数据"的心智压力。删除后 Market Tab 纯粹化为"宽基 + 宏观"语义,Research Tab 是"个股研究"的唯一归属。`yf_symbols.json` 的 `show_fundamentals` 字段保留(Research Tab 也用)。删除 ~179 行代码。
- **Tab5 折叠重构**（2026-05-07）：个股基本面、AH溢价、DCA均用 `expander` 默认收起，解决页面过长问题。语义仍在 Market Monitor，但按需展开。
- **AH 溢价数据源选 yfinance 而非 akshare**（2026-05-07）：`stock_zh_ah_spot_em()` 依赖东方财富，公司网络下超时。yfinance 直接拉 `.SS`/`.HK` ticker 可用，历史分位数自建每日快照存入 `ah_config.json`。`run_backtest()` 加 `end_date` 参数用于分析特定市场周期（如排除黄金单边牛市）；加 `cash_rate_annual` 参数（默认2%）计算矩阵策略少投差额的货币基金复利，使固定 vs 矩阵在同等总预算下公平对比。综合价值 = 矩阵市值 + 货币基金余额。
- **DCA Manager 以周为最小颗粒度**（2026-05-06）：市场信号（PE/VIX）是低频信号，日内拆单抢 QDII 额度属于执行层细节，系统只管"本周投多少"，不管"哪天分几次执行"。
- **DCA 黄金克数取整：raw < min_unit 暂停**（2026-05-06）：`raw = base_amount_unit × multiplier`，未取整前已低于最小交易单位则建议暂停，不向上凑整。语义：信号强度不足以支撑最小交易单位时宁可不做。
- **SAP 个股基本面用 ADR（`SAP`）而非法兰克福（`SAP.DE`）**（2026-05-06）：基本面字段覆盖率更完整，PE/EPS/ROE 数据质量优先。股价显示 USD/ADR 与实际持仓 EUR/法兰克福不同币种，属已知不一致，可接受。SAP Stock Tab 的盈亏计算仍用 `SAP.DE` EUR 价格，两者互不干扰。
- **不做终值预测/复利曲线**（2026-05-02）：数字制造虚假确定性，锚定效应负面。替代方案：财务独立测算（倒推需要多少年）+ 储蓄率 + TWR vs 基准，关注可控的领先指标。
- **收益归因不深化**（2026-04-29）：后视镜效应，对被动指数为主的组合决策价值有限。现有 TWR 归因够用，不做 Brinson 配置/选择效应拆分。
- **不引入个股 PE/RSI**（2026-04-28）：同花顺已有，FamilyFund 的价值在组合层面而非个股层面。
- **不引入 DXY**（2026-04-29）：美元-黄金负相关在当前去美元化背景下周期不稳定，加入反而增加噪音。
- **贪恐指数/基金经理仓位不做**（2026-04-30）：CNN F&G 无官方 API；仓位数据滞后一季度。
- **黄金矩阵策略：固定定投更优**（2026-05-12，10年样本修正）：原始矩阵在10年视角下 XIRR 有正超额（+0.5%），但绝对盈亏接近零，性价比低。对冲矩阵（标普PE×VIX）在10年维度下明确失效（第四象限，绝对盈亏-200k）。综合两套矩阵，黄金固定定投仍是更简洁可靠的选择。详见 `DESIGN_BACKTEST.md` 第十六节。
- **标普500矩阵策略修正：20年视角有效**（2026-05-12）：早期结论"标普长期慢牛，矩阵系统性踏空"基于短期数据误判。20年（2005起）回测显示矩阵 XIRR +0.2%、绝对多赚150万，核心价值在于危机时顶格加仓（2008/2020），而非日常高PE减仓。详见 `DESIGN_BACKTEST.md` 第十六节。

---

### 子基金：儿子教育/安家基金（对应 P2-#11，2026-08-25 记录）

**背景：**
为儿子建立独立的教育/安家基金，现金流来源：每月3000元 + 生日10000元 + 过年30000元 = 年度76000元。

**投资策略（已确定）：**
- 积累期（现在→13岁）：100%纳指100 QDII定投
- 过渡期（14-17岁）：每年将约20%仓位从纳指迁移至固收（建议距用款3年启动，不是5年）
- 用款节点：18岁高等教育 + 25岁安家落户

**回测结论（2026-08-25）：**
基于QQQ 2000-2026年真实历史月度收益率，25年定投：
- 最差情景（2000年科技泡沫顶买入）：**1,773万**（9.3x投入）
- 悲观P10：1,895万
- 中位数：**2,232万**（11.7x）
- 乐观P90：2,542万
- 汇率风险：CNY升值1%/年 vs 贬值1%/年，中位数相差约1000万

**实现方案：独立CSV（方案A）**
- 独立的 `portfolio_son.csv`（iCloud同步），不入主基金
- 因为两个基金可能投资相同标的（如纳指系列），独立CSV避免混淆
- Dashboard 未来可增加子基金切换视图

**前置条件：** 先在基金App手动定投，积累一定数据量后再接入FamilyFund跟踪

---

### 数据目录重构（对应 P2-#12，2026-08-25 记录）

**现状问题：**
`$FAMILYFUND_DATA/` 下所有文件平铺，portfolio.csv/transaction.csv/各种 cache/config/报告混在一起，随着子基金加入会更乱。

**目标结构：**
```
FamilyFund/data/
├── funds/
│   ├── main/          ← 主基金（portfolio.csv/transaction.csv/historical_cost.json/weekly_reports/backups/...）
│   └── son/           ← 儿子子基金（同结构）
├── sap/               ← own_sap.csv / move_sap.csv
├── research/          ← Finance Reports 研报库
├── config/            ← 全局配置（dca_config/fi_config/life_stages/ah_config/AI周评配置等）
├── cache/             ← 程序生成缓存（可随时删除重建）
└── reports/           ← 生成的报告（backtest_report等；已停用功能的历史报告保留）
```

**工程量：** 中等。需要修改代码里几十处路径引用，以及 .env / docker-compose.yml。

**执行顺序：**
1. 子基金先用 `$FAMILYFUND_DATA/son/` 临时路径跑起来
2. 子基金稳定后，专门安排一次迁移，主基金和子基金同时迁入新结构
3. 迁移时做好备份，用脚本批量移动文件，逐步验证各功能正常

**前置条件：** 子基金上线并稳定运行后再做
