# FamilyFund 家庭基金管理系统 — 架构设计文档

> **版本**: v2.23
> **作者**: Family CIO  
> **创建日期**: 2026-04-07  
> **最后更新**: 2026-12-31
> **状态**: 活跃迭代中

---

## 大类收益统计（2026-12-28）

新增asset_group_performance.py，将现有小类只读映射为权益、固收、黄金和现金，Stock／ETF_Stock历史类型纳入权益。先合并各大类市值及NCF，再复用份额净值引擎，返回最新市值、含现金占比、累计／本期TWR及含已实现盈亏。现金仅展示余额和占比，未知类保留在其他中。

2026-12-31增加年化折算字段，直接复用大类净值引擎的Annualized_Return(%)及原有30天门槛。主基金、儿子基金、Web、Obsidian与GitHub发布共用格式化，现金与未持有类别显示横线；说明它是历史折算，不是收益预测。金额列顺序保持，原NAV算法与原始CSV不变。

Portfolio与Son Fund共用展示函数，Obsidian两份看板共用Markdown／Charts生成函数；主基金和儿子基金分别核算，原小类和CSV不变。引擎内部新增默认关闭的空仓净值连续参数，仅大类计算启用，处理清仓和再建仓。108项相关测试覆盖计算、页面、同步和原NAV兼容，见[大类收益设计](DESIGN_ASSET_GROUP_PERFORMANCE.md)。

## Obsidian标的净值／价格（2026-12-28）

主基金与儿子基金看板增加统一报价表，展示名称及代码、最新已保存的单位净值／价格、原始报价币种和快照日期；黄金为人民币／克，Cash和市值为0的清仓行不列入。直接使用raw_df最新快照，不拉取新行情、不反推价格。按用户约定，日期列统一使用该基金最新保存的快照日期，不显示未记录／待确认；两只基金分别使用自己的日期。原盈亏、图表和净值计算保持。

obsidian_sync新增只读价格表renderer，Son看板通过可选son_raw_df读取独立账本；Weekly Update同步和GitHub发布均传入原始快照，保留代码前导零。51项Obsidian、发布和导航测试通过；操作见[使用手册](USER_MANUAL.md)，发布设计见[GitHub发布](DESIGN_GITHUB_PUBLISH.md)。

## 净值刷新20秒等待预算（2026-12-28）

主基金与儿子基金共用price_fetcher的进程级4线程池，同源最多2任务，查询启动间隔至少250毫秒，整轮默认20秒预算。滚动提交、每次最多5秒请求、429冷却60秒、报价／汇率single-flight去重；Yahoo价格改用独立Ticker.history，避免共享download结果和Market的长退避。既有场内ETF与外币路由保留，汇率日期使用来源字段。

仅收集期限内的结果，不等全部线程退出；迟到任务不触及草稿或文件，残留任务时新一轮直接提示忙碌，避免重复请求积累。两只基金显示耗时及失败项，失败保留价格／汇率／日期，手填流程继续使用。49项价格、Son页面和导航回归测试通过，详见[净值刷新设计](DESIGN_PRICE_REFRESH.md)。

## Dashboard GitHub发布（2026-12-28）

侧边栏展示主基金／儿子基金各自已保存日期、上次已知GitHub日期及内容发布状态。新增 `github_publish.py` 离线生成最新周报、快照、持仓和每日清单；点击按钮后在容器内 fetch、校验、显式提交允许路径并 push 私有知识库。两只基金无需同日，来源摘要识别同日修改；人工区保留，原始CSV和研报不在自动提交范围。GCP下次同步采用新版清单。

Docker通过Mac Docker Desktop agent socket沿用宿主机SSH身份，只挂载GitHub可信主机公钥，不复制私钥。设置脚本沿用Git作者到知识库本地配置。推送失败保留提交可重试，分叉或其他暂存改动停止；原子生成文件备份与发布回执存于iCloud数据目录。周报计算提取为只读renderer，原保存接口兼容。详见[GitHub发布设计](DESIGN_GITHUB_PUBLISH.md)。

此次镜像重建固定Streamlit 1.57.0与MCP 1.27.1，沿用原运行时：新版Streamlit上下文变化和MCP 2入口变更会破坏现有导航／服务，升级须另行验证。

## 研报来源与知识库副本（2026-12-25）

原始财报和公告PDF默认保留在iCloud FamilyFund的标的reports/；Obsidian只同步主稿、来源证据、关键摘录、报价、计算底稿和必要图表，再通过知识库Git副本同步GitHub/GCP。现有sources、_sources和研究底稿目录均有效；以原件、来源清单及链接核验完整性，不以vault是否含PDF判断。GCP不依赖本机iCloud，全文复核需访问公开来源或说明核验边界。详见[研报库归档规则](DESIGN_RESEARCH_LIBRARY.md)。本次固化文档约定，不调整运行时数据流或迁移历史文件。

## 每日持仓与红利低波推送（2026-12-24）

每日推送新增push_manifest.py与daily_positions.py：本地生成私有知识库清单并提交，GCP同步后发送市场／红利低波及持仓个股两个栏目。版本、持仓、研究、同步及行情日期分别展示；失败保留有效副本，SAP使用EUR。见[每日持仓推送设计](DESIGN_DAILY_HOLDINGS_PUSH.md)。

## Dashboard按Tab加载（2026-12-19）

主Tab使用Streamlit可跟踪的tabs，切换触发rerun，仅执行当前Tab内容。9个英文名称和页面内容保留；Son Fund不再等待Portfolio、Market及Research的行情／估值查询。

src/dashboard_navigation.py记录各页面注册的widget IDs，在渲染结束时保留隐藏Tab的输入状态，允许当前页面已替换的旧控件正常清理；按钮仍由Streamlit重置，避免重复交易操作。文本、确认框及数据编辑器切换保留有回归验证。主基金全局数据加载保持，Tab间共用的日期／筛选默认值仍在页面渲染前初始化。

容器Streamlit 1.57实测Son Fund真实账户约1秒显示，隐藏页面没有网络查询，账户CSV未变；43项导航、Son页面及记账测试通过。此设计使用可跟踪tabs及ScriptRunContext widget集合，升级Streamlit时应运行导航回归测试。

## 后台任务迁移至GCP（2026-12-15）

2026-12-16调度修复：每日cron统一调用`/bin/sh .../scripts/run_daily_push.sh`。启动脚本使用POSIX的`.`载入环境并自动export，切换工作目录，保留660秒总超时，环境加载及Python错误均写入push.log。消除原内联source命令在Debian默认dash下启动失败的问题；3项启动回归测试在本机和GCP均通过。

弃用腾讯计算节点方案，采用GCP运行FamilyFund每日市场采集及FlightRMS Worker、周报、月报。两个应用分别使用持久化Python 3.13.11和独立venv，保留AWS生产代码基准、FlightRMS未提交修改及历史状态，不把本地Dashboard整体部署到服务器。源AWS业务服务与cron已停用，目标使用systemd＋cron，维持单写方。

GCP使用UTC时区；每日市场任务为工作日00:30 UTC，航空周报为周日00:30 UTC，月报每日同一时间检查是否月末，均对应北京时间08:30。实例约1GiB内存，配置1GiB Swap缓冲峰值。COS存储、region和既有通知配置保留，弃用腾讯计算节点不改变腾讯COS存储。

本机新增`gcp`直连alias，`ff-pull`改为读取GCP的市场缓存、完整基本面历史与波动率历史；本地iCloud持仓CSV仍由原Dashboard管理。迁移中修正生产旧版QVIX末行空值读取，并统一航空订座曲线旧／新字段格式，保留全部1696行及原始备份。迁移记录和证据见[云负载迁移设计](DESIGN_CLOUD_WORKLOAD_MIGRATION.md)。

## Market 刷新与手动值时间规则（2026-11-23）

`market_monitor.get_market_data()` 对手动值和自动值统一记录带时区的 `updated_at`，比较记录时间后采用较新值。手动值沿用当日缓存周期；强制刷新或次日自动刷新仍请求数据源，成功后替换较早的手动值，失败保留原值及时间。返回 `refresh_status` 区分成功、当日缓存、手动值、失败回退及不可用，Dashboard 逐项展示。

行情日期使用独立的 `price_date`，不拿拉取日期代替。QVIX 跳过非有限／非正数收盘价，保留最近有效行及日期；旧缓存中无效价格不算新鲜数据，不参与定投矩阵。详见 [市场温度计设计](DESIGN_MARKET_MONITOR.md)。

## 主基金与儿子基金报价日期（2026-11-30）

主基金和儿子基金统一调用`price_fetcher.stamp_quote_dates()`记录来源返回的报价日期及对应价格／汇率。函数只在当前数值与查询结果匹配时绑定日期，不使用快照日猜行情日；pandas 3对CSV推断的数值绑定列和全空日期列的兼容处理保留。儿子基金的手动日期确认仍由`son_bookkeeping.confirm_quote_dates()`处理。

场内道指ETF（513400）、纳指100ETF博时（513390）、标普500ETF南方（513650）继续通过交易所代码获取场内价格，其他行情路由保持原样。

## 停用父亲基金与三基金汇总（2026-11-30）

移除Father Fund和Family Summary两个Tab及其专用页面、父亲流水／交易工作流、三基金报表引擎、初始化模板和对应专用测试。通用报价日期函数已迁至行情模块，主基金及儿子基金不再导入任何停用模块。Dashboard保留9个英文Tab，现有主基金、儿子基金、季度报告和周报流程继续使用。

不迁移或删除`$FAMILYFUND_DATA/father/`历史账本、独立标的映射、报价证据与已有汇总报告；Obsidian中的既有文档保留原处。此次功能移除不执行转账、自动入金、余额调整或账户合并。历史设计仍保存在[父亲基金设计](DESIGN_FATHER_FUND.md)和[三基金报表设计](DESIGN_THREE_FUND_REPORT.md)，均已标记停用。

验证：52项报价日期、场内ETF路由、Son记账与页面、MCP及入口依赖测试通过；按用户选择仅运行相关测试。停用源码的未提交版本在删除前另存本地归档，不混入其他模块修改。

## Son Fund记账修复（2026-11-04）

2026-11-14：儿子基金快照默认锚定北京时间当周周五，手动选择后保持，保存或重置后恢复默认；未来快照仍禁止保存。主基金原有定投文本解析函数原样提取到src/dca_text_parser.py，主基金界面和数据行为保持原样；儿子基金复用此解析器，文本与短信独立应用到同一买入草稿及待保存流水，任一种有效即可保存，无需同时填写。文本没有逐笔日期时按所选快照日期记账并注明来源。

Son Fund保留原Weekly Update页面，新增src/son_bookkeeping.py负责买入/入金草稿、Cash单位规范化、真实交易记录、快照日期校验及保存。数据仍在son/portfolio.csv与son/transaction.csv。Date记录所属快照，Trade_Date保留实际确认日期。保存持有账户锁，检查草稿基准，两文件逐个原子写入，异常恢复原文备份；不改主基金账本。详见[DESIGN_SON_BOOKKEEPING.md](DESIGN_SON_BOOKKEEPING.md)。

---

## 目录

- [第一部分：当前系统设计](#第一部分当前系统设计)
  - [1. 项目概述与设计哲学](#1-项目概述与设计哲学)
  - [2. 系统架构总览](#2-系统架构总览)
  - [3. 数据契约](#3-数据契约)
  - [4. 核心算法详解](#4-核心算法详解)
  - [5. 系统工作流概述](#5-系统工作流概述)
  - [6. 目录结构](#6-目录结构)
  - [6.5 统一资产管理系统（已实现）](#65-统一资产管理系统已实现)
- [第二部分：未来演进蓝图](#第二部分未来演进蓝图)
  - [7. 分层架构演进](#7-分层架构演进)
  - [8. 模块化扩展设计](#8-模块化扩展设计)
  - [9. 可视化与报表升级](#9-可视化与报表升级)
  - [10. 数据安全与备份策略](#10-数据安全与备份策略)
  - [11. 技术选型路线图](#11-技术选型路线图)
- [第三部分：附录](#第三部分附录)
  - [12. 术语表](#12-术语表)
  - [13. 参考资料](#13-参考资料)

> **操作手册（每周流程、SAP 操作、CSV 字段参考）** → [`USER_MANUAL.md`](USER_MANUAL.md)

---

# 第一部分：当前系统设计

## 1. 项目概述与设计哲学

### 1.1 项目定位

FamilyFund 是一套**本地化的家庭基金管理系统**，用于将家庭全部资产视为一支"虚拟基金"进行净值化管理。系统采用公募基金标准的**份额-净值核算模型**，精确剔除外部资金进出对投资收益的干扰，真实反映家庭资产管理的投资回报能力。

### 1.2 设计哲学

本系统遵循以下核心原则：

| 原则 | 阐释 |
|:---|:---|
| **如无必要，勿增实体** | 家庭财务数据量极小（每周一条，十年仅 520 条），不引入数据库，直接使用 CSV 纯文本存储 |
| **反脆弱性** | CSV 是人类可读的纯文本格式，不依赖任何特定软件；即使 Python 生态变迁，数据依然可用 Excel/Numbers/记事本打开 |
| **数据主权** | 所有财务数据存储在本地物理硬盘或私有云盘，不依赖任何第三方 SaaS 服务，实现对数据隐私和计算逻辑的绝对掌控 |
| **便携性优先** | 配合 Git 版本控制或 iCloud/OneDrive 同步，实现跨设备访问与历史追溯 |
| **CIO 视角** | 系统面向家庭首席投资官（CIO），提供的是投资决策所需的核心指标，而非记账流水 |

### 1.3 与传统记账软件的本质区别

```
传统记账软件：记录"钱花在哪了"  → 消费维度
FamilyFund：   衡量"钱管得怎样"  → 投资维度
```

FamilyFund 不关心每一笔消费明细，只关心：**在剔除所有外部资金进出后，你的资产增值了多少？** 这正是公募基金用"单位净值"回答的核心问题。

---

## 2. 系统架构总览

### 2.1 分层架构图

```mermaid
graph TB
    subgraph 展示层 ["展示层 (Presentation)"]
        DASH["Streamlit Dashboard<br/>Plotly 交互式图表"]
        PDF["PDF Report<br/>matplotlib 静态报告"]
    end

    subgraph 核心逻辑层 ["核心逻辑层 (Business Logic)"]
        NAV["nav_engine.py<br/>多级净值核算引擎"]
        SAP["sap_stock.py<br/>SAP 股票成本核算"]
        FX["fx_service.py<br/>实时汇率/股价"]
        PDFRPT["pdf_report.py<br/>PDF 报告生成"]
    end

    subgraph 数据持久层 ["数据持久层 (Data Persistence)"]
        CACHE["sap_price_cache.json<br/>SAP 价格缓存"]
    end

    subgraph 数据输入层 ["数据输入层 (Data Input)"]
        PORT_CSV["portfolio.csv<br/>★ 统一资产账本"]
        SAP_CSV["own_sap.csv / move_sap.csv<br/>SAP 交易记录"]
    end

    subgraph 外部数据源 ["外部数据源 (External)"]
        BANK["银行/券商 APP"]
        YAHOO["Yahoo Finance"]
        FRANK["frankfurter.app"]
    end

    BANK -->|"CIO 手动汇总"| PORT_CSV
    YAHOO -->|"SAP 股价"| FX
    FRANK -->|"EUR/CNY 汇率"| FX
    PORT_CSV -->|"pandas 读取"| NAV
    SAP_CSV --> SAP
    FX --> DASH
    NAV --> DASH
    SAP --> DASH
    NAV --> PDFRPT
    PDFRPT --> PDF
    FX --> CACHE

    style 展示层 fill:#e8f5e9,stroke:#4caf50
    style 核心逻辑层 fill:#e3f2fd,stroke:#2196f3
    style 数据持久层 fill:#fff3e0,stroke:#ff9800
    style 数据输入层 fill:#fce4ec,stroke:#e91e63
    style 外部数据源 fill:#f3e5f5,stroke:#9c27b0
```

### 2.2 组件交互流

```mermaid
flowchart LR
    A["portfolio.csv"] --> B["数据校验"]
    B --> C["净值核算"]
    C --> D["Dashboard 展示"]
    C --> E["PDF 报告导出"]
```

### 2.3 技术栈

| 层级 | 技术选型 | 职责 |
|:---|:---|:---|
| 运行环境 | Python 3.13 + Docker | 容器化部署 |
| Web 框架 | Streamlit | 交互式仪表板 |
| 数据处理 | pandas | CSV 读写、数据帧运算 |
| 交互式可视化 | Plotly Express | Dashboard 图表 |
| 静态可视化 | matplotlib | PDF 报告图表 |
| 数据存储 | CSV (纯文本) + iCloud 同步 | 输入数据持久化 |
| 版本控制 | Git + GitHub | 代码版本追踪 |

---

## 3. 数据契约

`portfolio.csv` 是系统唯一输入。完整 Schema 及字段说明见 [6.5.2](#652-统一输入portfoliocsv) 和 [`USER_MANUAL.md § 5`](USER_MANUAL.md#5-portfoliocsv-字段参考)。

---

## 4. 核心算法详解

### 4.1 基金核算模型

FamilyFund 采用的是公募基金行业标准的**"份额净值法"**。核心思想：

> **资金的进出只改变份额数量，不影响单位净值。净值只反映资产管理的真实回报能力。**

### 4.2 数学公式

对于第 `t` 期（`t ≥ 1`）：

```
1. 剥离资金流后的真实市值:
   V_real(t) = Total_Market_Value(t) - Net_Cash_Flow(t)

2. 计算当期单位净值:
   NAV(t) = V_real(t) / Total_Shares(t-1)

3. 计算本次资金进出带来的份额变动:
   ΔShares(t) = Net_Cash_Flow(t) / NAV(t)

4. 更新累计总份额:
   Total_Shares(t) = Total_Shares(t-1) + ΔShares(t)

5. 累计收益率:
   Cumulative_Return(t) = NAV(t) - 1.0
```

对于建仓日（`t = 0`）：

```
NAV(0) = 1.0000  (锚定基准)
Total_Shares(0) = Total_Market_Value(0) / NAV(0)
```

### 4.3 算法流程图

```mermaid
flowchart TD
    START(["开始"]) --> READ["读取 portfolio.csv"]
    READ --> INIT{"是否为建仓日?<br/>(index == 0)"}
    
    INIT -->|"是"| DAY0["NAV = 1.0000<br/>份额 = 总市值 / 1.0<br/>累计收益率 = 0%"]
    INIT -->|"否"| STEP1["Step 1: 剥离资金流<br/>V_real = 总市值 - 净现金流"]
    
    STEP1 --> STEP2["Step 2: 计算净值<br/>NAV = V_real / 上期总份额"]
    STEP2 --> STEP3["Step 3: 折算新份额<br/>ΔShares = 净现金流 / NAV"]
    STEP3 --> STEP4["Step 4: 更新总份额<br/>总份额 += ΔShares"]
    STEP4 --> STEP5["Step 5: 累计收益率<br/>Return = (NAV - 1) × 100%"]
    
    DAY0 --> RECORD["归档该期财务快照"]
    STEP5 --> RECORD
    
    RECORD --> MORE{"还有更多数据?"}
    MORE -->|"是"| STEP1
    MORE -->|"否"| OUTPUT["写入 output_nav_log.csv"]
    OUTPUT --> REPORT["终端打印报告"]
    REPORT --> CHART["生成走势图 PNG"]
    CHART --> END(["结束"])
```

### 4.4 算例推演

以示例数据为例，逐步推算：

| 期次 | 日期 | 总市值 | 净现金流 | 剥离后市值 | NAV | ΔShares | 累计份额 | 收益率 |
|:---:|:---|---:|---:|---:|:---:|---:|---:|:---:|
| 0 | 2024-04-01 | 500,000 | 500,000 | — | 1.0000 | — | 500,000 | 0.00% |
| 1 | 2024-04-08 | 510,000 | 0 | 510,000 | 1.0200 | 0 | 500,000 | 2.00% |
| 2 | 2024-04-15 | 620,000 | 100,000 | 520,000 | 1.0400 | 96,153.85 | 596,153.85 | 4.00% |
| 3 | 2024-04-22 | 600,000 | -30,000 | 630,000 | 1.0568 | -28,387.10 | 567,766.75 | 5.68% |

**解读**：尽管第 2 期总市值从 365 万跳到 385 万（看似暴涨），但其中 10 万是外部注入资金，实际投资收益仅使净值从 1.0200 升至 1.0400。**这就是净值法的价值 — 它诚实地剥离了"假增长"。**

---

## 5. 系统工作流概述

CIO 每周通过 Dashboard 的 Weekly Update tab 录入持仓快照，调仓辅助器自动将买卖金额写入各资产行的 NCF，系统在 Dashboard 加载时自动完成所有计算。

**详细操作步骤见** → [`USER_MANUAL.md`](USER_MANUAL.md)

---

## 6. 目录结构

### 6.1 当前结构

```
FamilyFund/
├── README.md
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .env                               # 环境变量（FAMILYFUND_DATA 路径，不入 Git）
│
├── docs/                              # 文档目录
│   ├── ARCHITECTURE.md                # ★ 架构设计文档（本文档）
│   ├── USER_MANUAL.md                 # ★ 用户操作手册
│   ├── IMPROVE_LIST.md                # 功能改进清单与设计决策记录
│   ├── DESIGN_BENCHMARK.md            # 基准对比
│   ├── DESIGN_SAP_STOCK.md            # SAP 股票模块
│   ├── DESIGN_PDF_REPORT.md           # PDF 报告
│   ├── DESIGN_MARKET_MONITOR.md       # 市场温度计
│   ├── DESIGN_DAILY_PUSH.md           # EC2 每日推送 + PE 历史快照
│   ├── DESIGN_BACKTEST.md             # 定投回测（含指标解读指南）
│   ├── DESIGN_QUARTERLY_REPORT.md     # 季度家庭财报
│   ├── DESIGN_AI_WEEKLY.md            # AI 周度评估
│   ├── DESIGN_TENTH_MAN.md            # 第十人功能移除说明
│   ├── DESIGN_DCA_MANAGER.md          # 定投管理模块
│   ├── DESIGN_AH_MONITOR.md           # AH 溢价监测
│   ├── DESIGN_ANALYTICS.md            # 财务独立 & 储蓄率
│   ├── DESIGN_LIFE_STAGES.md          # 人生阶段规划
│   ├── DESIGN_ACCOUNTING_PRINCIPLES.md# 会计原则（ESPP/RSU NCF 口径）
│   ├── DESIGN_CASHFLOW.md             # 现金流分析（P2，待实现）
│   └── DESIGN_DIVIDEND.md             # 分红处理方案（P3，待实现）
│
├── data/                              # 数据层（iCloud 同步，不入 Git）
│   ├── portfolio.csv                  # ★ 统一资产账本（唯一核心输入）
│   ├── portfolio_sample.csv           # 示例数据（入 Git）
│   ├── own_sap.csv                    # Own SAP (ESPP) 交易记录
│   ├── move_sap.csv                   # Move SAP (RSU) 交易记录
│   ├── balance_sheet.csv              # 季度资产负债表
│   ├── cashflow_log.csv               # 家庭基金外特殊现金流
│   ├── transaction.csv                # 调仓交易记录（P3 决策质量复盘用）
│   ├── sap_price_cache.json           # [程序生成] SAP 股价/汇率缓存
│   ├── market_cache.json              # [程序生成] 市场数据缓存
│   ├── benchmark_cache.json           # [程序生成] 基准数据缓存
│   ├── backtest_cache.json            # [程序生成] 回测数据缓存
│   ├── yf_symbols.json                # 个股基本面 YF Symbol 映射 + 缓存
│   ├── ah_config.json                 # AH 溢价关注标的 + 历史快照
│   ├── dca_prepaid.json               # 合成标普β预付池状态（道指余额/抵扣日志）
│   ├── dca_config.json                # 定投计划配置
│   ├── fi_config.json                 # 财务独立 & 储蓄率配置
│   └── life_stages.json               # 人生阶段里程碑配置
│
├── src/                               # 核心逻辑层（19 个模块）
│   ├── nav_engine.py                  # ★ 多级净值核算引擎
│   ├── market_monitor.py              # 市场温度计：PE/VIX/QVIX/乖离率矩阵
│   ├── backtest.py                    # DCA 回测引擎
│   ├── pdf_report.py                  # PDF 报告生成
│   ├── benchmark.py                   # 基准对比（7个基准，含CNY换算）
│   ├── quarterly_engine.py            # 季度财报引擎
│   ├── fundamentals.py                # 个股基本面 + PE历史分位
│   ├── notifier.py                    # 企业微信每日推送
│   ├── dca_manager.py                 # 定投计划管理
│   ├── synthetic_sp.py                # 合成标普β定投：建信纳指+道指预付池，纳指类超额镜像抵扣
│   ├── weekly_report.py               # ★ 周报自动生成（保存快照后写入 weekly_reports/）
│   ├── sms_parser.py                  # 短信解析引擎（格式A-F，含建信YYYYMMDD格式）
│   ├── price_fetcher.py               # 实时价格/汇率拉取（含 SAP EUR/CNY 同步）
│   ├── ah_monitor.py                  # AH 溢价监测
│   ├── ai_weekly.py                   # AI 周度评估
│   ├── fi_engine.py                   # 财务独立测算 & 储蓄率
│   ├── life_stages_engine.py          # 人生阶段支出曲线
│   ├── fx_service.py                  # 实时汇率服务
│   ├── sap_stock.py                   # SAP 股票成本核算
│   ├── cashflow_engine.py             # 现金流分析引擎
│   ├── research_library.py            # 研报库管理
│   ├── position_percentile.py         # 仓位历史分位
│   ├── fund_calculator.py             # [历史] 旧版净值核算
│   ├── asset_breakdown.py             # [历史] XLSX 资产配置解析
│   ├── import_sap_xlsx.py             # XLSX → SAP CSV 迁移工具
│   └── migrate_xlsx.py                # XLSX → portfolio.csv 迁移工具
│
├── dashboard/                         # ★ 可视化仪表板
│   └── app.py                         # Streamlit + Plotly（~4000行，8 tabs）
│                                      # Portfolio | Ledger | SAP | Market
│                                      # Backtest | Quarterly | Planning
│
├── scripts/                           # 运维脚本
│   ├── daily_push.py                  # EC2 每日推送 + PE历史快照入口
│   └── test_ec2_akshare.py            # EC2 akshare 可达性测试
│
└── tests/                             # 测试（15个文件）
    ├── test_nav_engine.py
    ├── test_new_features.py           # 收益归因/目标配置/AI周评
    ├── test_market_monitor.py
    ├── test_sap_stock.py
    ├── test_fund_calculator.py
    ├── test_asset_breakdown.py
    ├── test_fundamentals.py
    ├── test_dca_manager.py
    ├── test_ah_monitor.py
    ├── test_fi_engine.py
    ├── test_life_stages_engine.py
    ├── test_pe_percentile.py
    ├── test_backtest_enhancements.py
    ├── test_sms_parser.py             # 短信解析（格式A-F，44个用例）
    └── test_weekly_report.py          # 周报生成（10个用例）
```

### 6.2 文件职责矩阵

| 文件 | 维护方 | 读写模式 | 版本控制 |
|:---|:---|:---|:---|
| `portfolio.csv` | CIO 手动/UI | 追加快照行 | **不入 Git**（iCloud 同步） |
| `own_sap.csv` / `move_sap.csv` | CIO/UI | 追加交易行 | **不入 Git** |
| `balance_sheet.csv` / `cashflow_log.csv` | CIO 手动 | 追加季度行 | **不入 Git** |
| `transaction.csv` | UI 自动 | 追加交易行 | **不入 Git** |
| `sap_price_cache.json` | 程序自动 | 覆盖写入 | 不入 Git |
| `market_cache.json` / `benchmark_cache.json` | 程序自动 | 覆盖写入 | 不入 Git |
| `yf_symbols.json` | CIO/UI | 增删改 | 不入 Git |
| `ah_config.json` | CIO/UI | 增删改 | 不入 Git |
| `dca_config.json` | CIO/UI | 增删改 | 不入 Git |
| `fi_config.json` | CIO/UI | 增删改 | 不入 Git |
| `life_stages.json` | CIO 手动 | 增删改 | 不入 Git |
| `tenth_man_config.json` | AI周评配置（历史兼容名称） | 一次性 | **不入 Git**（含 API Key） |
| `pe_history_us.json` | EC2 自动 | 每日追加 | 不入 Git（EC2 本地积累） |
| `portfolio_sample.csv` | 示例数据 | 只读参考 | 纳入 Git |
| `src/*.py` | 开发维护 | 按需修改 | 纳入 Git |
| `dashboard/app.py` | 开发维护 | 按需修改 | 纳入 Git |
| `scripts/daily_push.py` | 开发维护 | 按需修改 | 纳入 Git |
| `Dockerfile` / `docker-compose.yml` | 开发维护 | 按需修改 | 纳入 Git |
| `.env` | 用户配置 | 一次性 | **不入 Git** |

---

## 6.5 统一资产管理系统（已实现）

> **这是当前推荐的工作模式。** 旧版 `fund_calculator.py` + `CurrentAsset.xlsx` 流程已被以下统一系统替代。

### 6.5.1 设计动机

旧系统存在三个问题：
1. **重复劳动** — CIO 需同时维护 `CurrentAsset.xlsx` 和 `input_fund_data.csv`
2. **无交叉校验** — 两个文件之间没有数据一致性检查
3. **无分类净值** — 只能看到基金整体收益，无法比较各资产类别的投资表现

统一系统用**一个 CSV 文件**（`portfolio.csv`）替代两个输入，并在此基础上实现多级净值核算。

### 6.5.2 统一输入：`portfolio.csv`

每行代表一个持仓在某一日期的快照，所有持仓按周排列。

**完整字段定义与 NCF 填写规则** → [`USER_MANUAL.md § 5`](USER_MANUAL.md#5-portfoliocsv-字段参考)

#### 资产类别（8 种）

| 代码 | 中文名 | 典型持仓 |
|:---|:---|:---|
| `US_Blend_Fund`  | 美股宽基基金 | 标普500 QDII |
| `US_Growth_Fund` | 美股成长基金 | 纳指100 QDII |
| `CN_Index_Fund`  | A股指数基金 | 沪深300、中证A500 |
| `ETF_Stock`      | ETF与股票 | 红利ETF、个股、港股 |
| `Fixed_Income`   | 固定收益 | 银行理财、短债基金 |
| `Gold`           | 黄金 | 实物黄金、纸黄金 |
| `Company_Stock`  | 公司股票 | SAP（ESPP + RSU） |
| `Cash`           | 现金 | 固定现金储备（约10万） |

### 6.5.3 多级净值核算

```mermaid
flowchart TD
    CSV["portfolio.csv<br/>统一资产账本"] --> LOAD["加载 & 校验"]
    
    LOAD --> AGG_FUND["按 Date 汇总<br/>sum(Total_Value), sum(NCF)"]
    LOAD --> AGG_CLASS["按 (Date, Asset_Class) 汇总<br/>sum(Total_Value), sum(NCF)"]
    LOAD --> ALLOC["按最新日期汇总<br/>各类别占比"]
    
    AGG_FUND --> NAV_CORE_F["NAV 核算算法"]
    AGG_CLASS --> NAV_CORE_C["NAV 核算算法 ×7"]
    
    NAV_CORE_F --> FUND_NAV["基金整体净值序列"]
    NAV_CORE_C --> CLASS_NAV["各类别净值序列"]
    
    FUND_NAV --> REPORT["综合终端报告"]
    CLASS_NAV --> REPORT
    ALLOC --> REPORT
    
    FUND_NAV --> CHART1["fund_nav_trend.png"]
    CLASS_NAV --> CHART2["class_nav_trend.png"]
    ALLOC --> CHART3["asset_allocation.png"]
    
    FUND_NAV --> CSV1["output_fund_nav.csv"]
    CLASS_NAV --> CSV2["output_class_nav.csv"]
    ALLOC --> CSV3["output_allocation.csv"]

    style CSV fill:#fce4ec,stroke:#e91e63
    style NAV_CORE_F fill:#e3f2fd,stroke:#2196f3
    style NAV_CORE_C fill:#e3f2fd,stroke:#2196f3
```

**核心算法完全复用**：`_run_nav_calculation()` 是同一个函数，在基金整体和每个资产类别各跑一次。算法逻辑与原始 `fund_calculator.py` 完全一致（份额净值法）。

### 6.5.4 CIO 工作流

每周通过 Dashboard 录入持仓快照，调仓辅助器自动写入各资产 NCF，Dashboard 加载时自动计算所有指标。

**详细操作步骤见** → [`USER_MANUAL.md`](USER_MANUAL.md)

#### 调仓辅助器 NCF 规则（v1.3）

| 操作类型 | Cash 变化 | 资产行 NCF | 计入 Cash NCF |
|:---|:---|:---|:---|
| 买入基金/ETF/黄金 | -买入金额 | +买入金额 | 否 |
| 卖出/赎回 | +到账金额 | -到账金额 | 否 |
| 外部入金 | +入金金额 | — | **是** |
| 外部取出 | -取出金额 | — | **是** |

### 6.5.5 运行方式

```bash
# Docker 启动（推荐）
docker compose up -d
# 访问 http://localhost:8501
# 代码修改后：docker compose restart（无需重建）
```

### 6.5.6 SAP 股票工作流

SAP 股票由 Own SAP (ESPP) 和 Move SAP (RSU) 两个计划组成，各有独立的 CSV 和录入节奏。

**详细流程见** → [`USER_MANUAL.md § 4`](USER_MANUAL.md#4-sap-股票操作)

---

# 第二部分：未来演进蓝图

## 7. 分层架构演进

### 7.1 目标架构

随着需求增长，系统将从"单脚本"逐步演进为分层模块化架构：

```mermaid
graph TB
    subgraph UI_Layer ["UI 层 (已实现)"]
        WEB["Streamlit Web Dashboard"]
    end

    subgraph Report_Layer ["报表层 (已实现)"]
        VIZ["可视化引擎<br/>(Plotly)"]
    end

    subgraph Engine_Layer ["计算引擎层 (已实现)"]
        NAV_ENGINE["净值核算引擎"]
        RISK["风险分析模块"]
        BENCH["基准对比模块"]
        DCA["定投分析模块"]
    end

    subgraph Data_Layer ["数据层 (Phase 1)"]
        VALIDATOR["数据校验器"]
        CSV_IO["CSV 读写适配器"]
        CACHE["计算缓存"]
    end

    subgraph Storage ["存储层"]
        CSV_FILES["CSV 文件<br/>(始终作为 Source of Truth)"]
    end

    WEB --> VIZ
    WEB --> EXPORT
    CLI --> NAV_ENGINE
    CLI --> RISK
    VIZ --> NAV_ENGINE
    VIZ --> RISK
    VIZ --> BENCH
    EXPORT --> NAV_ENGINE
    NAV_ENGINE --> VALIDATOR
    RISK --> CSV_IO
    BENCH --> CSV_IO
    DCA --> CSV_IO
    VALIDATOR --> CSV_IO
    CSV_IO --> CSV_FILES
    CACHE --> CSV_FILES

    style UI_Layer fill:#e8f5e9,stroke:#4caf50
    style Report_Layer fill:#e3f2fd,stroke:#2196f3
    style Engine_Layer fill:#fff3e0,stroke:#ff9800
    style Data_Layer fill:#fce4ec,stroke:#e91e63
    style Storage fill:#f5f5f5,stroke:#9e9e9e
```

### 7.2 演进原则

1. **CSV 永远是 Source of Truth** — 无论架构如何演进，所有原始数据始终存储在 CSV 中，任何上层模块都通过数据层访问
2. **向后兼容** — 新版本程序必须能正确读取旧版本 CSV 格式
3. **模块可插拔** — 每个扩展模块（风险分析、基准对比等）都是独立的，可以按需启用
4. **渐进式增强** — 每个 Phase 都是上一个的超集，不需要推翻重来

---

## 8. 模块化扩展设计

### 8.1 多资产类别追踪（已实现）

`asset_breakdown.py` 解析 `CurrentAsset.xlsx`（分区式布局），将持仓按资产类别聚合，输出结构化 CSV 和饼图。目前已被 `portfolio.csv` 统一方案取代，保留作为历史迁移工具。

资产分类规则：持仓名称覆写（优先级最高）→ 分区默认映射（见 `src/asset_breakdown.py` SECTION_CLASS_MAP）。

### 8.2 基准对比

> 详细分析见 [`DESIGN_BENCHMARK.md`](DESIGN_BENCHMARK.md)

#### 设计思路

将家庭基金的净值走势与市场基准和宏观指标进行对比，量化超额收益（Alpha）和实际购买力变化。

#### 支持的基准（7个，均已实现）

| 基准 | 代码 | 数据来源 | 说明 |
|:---|:---|:---|:---|
| CPI 累计指数 | `cpi` | akshare | 通胀基准线 |
| M2 货币供应量 | `m2` | akshare | 货币扩张基准线 |
| 沪深300 | `csi300` | akshare | A股蓝筹基准 |
| 中证A500 | `csi_a500` | akshare | A股宽基基准 |
| 标普500 (CNY) | `sp500_cny` | yfinance + FX | 美股基准（CNY换算）|
| 纳指100 (CNY) | `ndx100_cny` | yfinance + FX | 美股成长基准（CNY换算）|
| 黄金 (CNY) | `gold_cny` | yfinance + FX | 避险资产基准（CNY换算）|

#### 归一化方法

所有基准在基金起始日归一化为 1.0，与 NAV 起始值对齐：
```
Benchmark_normalized(t) = Benchmark(t) / Benchmark(fund_start_date)
```

#### 输出指标

- **超额收益率** = 家庭基金收益率 - 基准收益率
- **相对走势图**：将家庭基金与基准的净值走势叠加在同一张图上

### 8.3 风险分析指标

#### 核心指标矩阵

| 指标 | 公式简述 | 意义 |
|:---|:---|:---|
| **年化收益率** | 将累计收益折算到年度 | 标准化的回报度量 |
| **年化波动率** | 周收益率标准差 × √52 | 风险大小的度量 |
| **夏普比率** | (年化收益 - 无风险利率) / 年化波动率 | 每单位风险的超额回报 |
| **最大回撤** | 峰值到谷值的最大下跌幅度 | 最坏情况的损失幅度 |
| **卡尔马比率** | 年化收益 / 最大回撤 | 收益与极端风险的比值 |

#### 计算流程

```mermaid
flowchart TD
    NAV["NAV 时间序列"] --> RETURN["计算周期收益率序列"]
    RETURN --> VOL["年化波动率"]
    RETURN --> ANN["年化收益率"]
    NAV --> MDD["最大回撤"]
    
    ANN --> SHARPE["夏普比率<br/>(ANN - Rf) / VOL"]
    VOL --> SHARPE
    ANN --> CALMAR["卡尔马比率<br/>ANN / MDD"]
    MDD --> CALMAR
    
    SHARPE --> REPORT["风险报告"]
    CALMAR --> REPORT
    MDD --> REPORT
    VOL --> REPORT
```

#### 夏普比率实现

| 参数 | 说明 |
|:---|:---|
| 函数 | `compute_sharpe(fund_nav_df, risk_free_rate=0.025)` |
| 输入 | `compute_fund_nav()` 返回的 DataFrame |
| 无风险利率 | 默认 2.5%（可覆盖） |
| 年化因子 | 按实际平均周期天数推算（`365 / avg_days_per_period`），适配任意快照频率 |
| 前提条件 | ≥ 4 个周期 + 已有年化收益率（即 ≥ 1 年数据） |
| 返回 | `float`（保留两位小数）或 `None`（数据不足时） |

**解读参考**：> 1 优秀，> 0 可接受，< 0 不如无风险收益。

### 8.4 定投/收益分析

#### XIRR（扩展内部收益率）

XIRR 是衡量不等额、不等间隔投资回报的黄金标准。通过将每一笔现金流（包括最终市值作为终值）纳入计算，得出真实的年化回报率。

#### 设计方案

- 利用 `scipy.optimize` 求解 XIRR 方程
- 输入数据直接复用 `input_fund_data.csv` 中的 `Net_Cash_Flow` 列
- 最后一行的 `Total_Market_Value` 作为终值现金流（正值）

#### 输出

| 指标 | 说明 |
|:---|:---|
| XIRR | 考虑资金时间价值的真实年化回报率 |
| 资金加权收益 | 考虑投入时机的实际收益 |
| 时间加权收益 | 即当前的 NAV 累计收益率，不受资金进出影响 |

> **XIRR vs NAV**：NAV 回答"你的投资眼光如何"（时间加权），XIRR 回答"你实际赚了多少钱"（资金加权）。二者互补，缺一不可。

---

## 9. 可视化与报表升级

### 9.1 演进路径

```mermaid
graph LR
    P1["Phase 1 ✅<br/>matplotlib 静态 PNG"] --> P2["Phase 2 ✅<br/>Plotly 交互式图表"]
    P2 --> P3["Phase 3 ✅<br/>Streamlit 实时仪表板"]
```

> **全部三个阶段已实现。** `nav_engine.py` 作为计算引擎被 Dashboard 自动调用，日常使用无需在终端运行任何脚本。

### 9.2 Phase 1 — matplotlib 静态图（保留）

- `nav_engine.py` 中的 `plot_fund_nav()`、`plot_class_nav()`、`plot_allocation_pie()`
- 输出静态 PNG 到 `output/` 目录
- 保留用于 CI 自动化或邮件报告等非交互场景，日常不使用

### 9.3 Phase 2+3 — Streamlit + Plotly 仪表板（已实现）

位于 `dashboard/app.py`，9个 Tab：

| Tab | 名称 | 主要内容 |
|:----|:-----|:--------|
| 1 | **Portfolio** | NAV走势+基准叠加 / 资产配置 / 持仓明细 / 风险集中度 / 货币敞口 / 盈亏分析 / 收益归因 / 再平衡建议 |
| 2 | **Ledger** | Weekly Update（调仓辅助器+快照录入）+ 历史快照管理 |
| 3 | **Son Fund** | 儿子基金独立快照与业绩 |
| 4 | **SAP** | Own/Move SAP 成本核算，ESPP/RSU 盈亏分析 |
| 5 | **Market** | 市场温度计、定投矩阵、AH溢价及弹药池 |
| 6 | **Planning** | 人生阶段支出、财务独立测算及储蓄率 |
| 7 | **Research** | 研报库、持仓决策及观察池 |
| 8 | **Backtest** | 固定与矩阵策略回测 |
| 9 | **Quarterly** | 季度资产负债表、净资产及报告 |

10th Man页面、专用引擎和MCP审查入口已于2026-11-04移除。历史报告与配置保留；AI周评继续使用已有兼容配置。

启动方式：

```bash
# 本地
streamlit run dashboard/app.py

# Docker（推荐，数据通过 iCloud 同步）
docker compose up --build -d
# 访问 http://localhost:8501
```

#### 架构

```mermaid
graph TB
    subgraph Streamlit_App ["dashboard/app.py"]
        SIDEBAR["侧边栏<br/>- 数据源信息<br/>- 日期范围滑块<br/>- 资产类别多选"]
        
        subgraph Main_Area ["主视图区"]
            KPI["KPI 卡片 ×4<br/>总资产 | 单位净值 | 累计收益率 | 持仓数"]
            CHART1["基金净值走势图<br/>(Plotly 折线 + 1.0 基准线)"]
            CHART2["分类净值对比<br/>(多线 Plotly)"]
            PIE["资产配置环形图<br/>(Plotly Donut)"]
            TABLE1["分类业绩一览表<br/>(净值/收益率/市值/占比)"]
            TABLE2["持仓明细表<br/>(可按类别/平台筛选)"]
        end
        
        SIDEBAR --> Main_Area
    end

    CSV["data/portfolio.csv"] --> |load_portfolio| NAV_ENGINE["src/nav_engine.py"]
    NAV_ENGINE --> |compute_fund_nav<br/>compute_class_nav<br/>compute_allocation| Streamlit_App
```

#### 功能清单

| 视图 | 组件 | 交互性 |
|:---|:---|:---|
| **基金总览** | 8 个 KPI 指标卡（总资产/净值/累计收益率/年化收益率(TWR)/XIRR/夏普比率/卡尔马比率/最大回撤/持仓数，分两行展示）+ 净值走势折线图 | 悬浮提示、缩放、日期范围联动 |
| **资产类别对比** | 多线净值对比图 + 环形配置图 + 业绩表 | 类别筛选联动、悬浮数据 |
| **持仓明细** | 完整持仓表（st.dataframe） | 类别/平台下拉筛选、列排序 |
| **风险集中度** | 类别/单持仓占比 warning + 横向柱状图（40% 警示线） | 自动计算，无需配置 |
| **货币敞口** | CNY/USD/EUR/HKD 市值分布 metrics + 圆环饼图 | 按 Currency 字段自动汇总 |
| **盈亏分析** | KPI 卡片 + 水平柱状图 + 明细表 | 持仓级盈亏（绿盈红亏） |
| **周报更新** | 上周模板复用 + 调仓辅助器（买入/卖出下拉关联资产，自动写 NCF；新增标的自动追加行）+ 批量 CSV 导入 + 校验保存 | 调仓流水录入、一键回填各资产 NCF |
| **历史记录** | 历史快照浏览与编辑 | 日期选择、行内编辑、删除 |
| **SAP 股票** | Own/Move SAP 成本核算 | 手动输入价格汇率、自动计算归属成本 |
| **市场温度计** | Tab 5 | 乖离率/VIX/QVIX/PE×VIX/黄金矩阵，全标的矩阵表格+当前位置高亮 |
| **定投策略回测** | Backtest tab (Tab 6) | 5个标的，月/周频，XIRR+MDD对比，当前位置高亮矩阵 |
| **侧边栏** | 日期范围 + 类别筛选 + PDF 下载 | 全局联动 |

#### 技术要点

- **`@st.cache_data`**：缓存 CSV 加载与计算结果，避免每次交互重复计算
- **Plotly Express**：所有图表均为交互式（悬浮提示、缩放平移、导出 PNG）
- **数据源自动检测**：优先使用 `data/portfolio.csv`，不存在时回退到 `data/portfolio_sample.csv`
- **纯本地运行**：Docker 启动后访问 `http://localhost:8501`，无需手动运行脚本
- **实时刷新**：修改 CSV 后刷新浏览器页面即可看到最新数据

---

## 10. 数据安全与备份策略

### 10.1 分层防护体系

```mermaid
graph TB
    subgraph Layer3 ["第三层：灾备恢复"]
        OFFSITE["离线备份<br/>(U 盘 / 移动硬盘)"]
    end

    subgraph Layer2 ["第二层：云端同步"]
        CLOUD["iCloud / OneDrive<br/>实时同步"]
    end

    subgraph Layer1 ["第一层：版本控制"]
        GIT["Git 本地仓库<br/>每次修改自动追踪"]
    end

    subgraph Core ["核心数据"]
        CSV_DATA["portfolio.csv<br/>own_sap.csv / move_sap.csv"]
    end

    CSV_DATA --> GIT
    GIT --> CLOUD
    CLOUD --> OFFSITE

    style Layer3 fill:#ffebee,stroke:#c62828
    style Layer2 fill:#e3f2fd,stroke:#1565c0
    style Layer1 fill:#e8f5e9,stroke:#2e7d32
    style Core fill:#fff8e1,stroke:#f57f17
```

### 10.2 具体策略

| 层级 | 方案 | 频率 | 恢复时间 |
|:---|:---|:---|:---|
| **版本控制** | Git 本地仓库，每次对账后 `git commit` | 每周 | 秒级（`git checkout`） |
| **云端同步** | 项目目录放在 iCloud/OneDrive 同步文件夹 | 实时 | 分钟级（登录云盘下载） |
| **离线备份** | 每季度将整个目录拷贝到 U 盘 | 每季度 | 小时级（物理取出 U 盘） |
| **加密（可选）** | 对 CSV 文件使用 GPG 加密存储 | 按需 | 需要密钥解密 |

### 10.3 Git 工作流建议

```bash
# 代码变更后的标准提交流程
cd FamilyFund
git add src/ dashboard/
git commit -m "feat: 新增 PDF 报告导出"

# 注意：portfolio.csv / own_sap.csv / move_sap.csv 等私人数据
# 通过 iCloud 同步，不纳入 Git（已在 .gitignore 中排除）
```

---

## 11. 技术选型路线图

### 11.1 三阶段演进

```mermaid
timeline
    title FamilyFund 技术演进路线
    section Phase 1 — 基础核算（✅ 已完成）
        已完成 : nav_engine.py 多级净值核算
             : pandas 数据处理
             : CSV 手动/UI 维护
    section Phase 2+3 — 模块化 + 仪表板（✅ 已完成）
        已完成 : Streamlit Dashboard（8 tabs）
             : Plotly 交互式图表
             : SAP 股票成本核算引擎
             : Docker 容器化 + iCloud 数据同步
             : PDF 报告导出
             : XIRR / Sharpe / Calmar / MDD
             : 调仓辅助器 + 数据自动备份
             : 基准对比（7个基准，含CNY换算）
    section Phase 4 — 市场信号（✅ 已完成）
        已完成 : 市场温度计（Market Tab）
              : PE×VIX/QVIX 定投倍数矩阵
              : EC2 每日推送 + PE历史快照
              : DCA 回测引擎（Backtest Tab）
              : AI 周度评估（GLM/DeepSeek/MiniMax）
    section Phase 5 — 家庭资产负债表（✅ 已完成）
        已完成 : 季度财报（Quarterly Tab）
              : AH 溢价监测
              : DCA 定投计划管理
              : PE 历史分位（A股/港股/美股快照）
    section Phase 6 — 财务规划（✅ 已完成）
        已完成 : 人生阶段支出曲线（Planning Tab）
              : 财务独立测算（FI进度/敏感性分析）
              : 储蓄率追踪
              : Tab 重构（8个语义化Tab）
```

### 11.2 当前待实现功能（P3）

| 功能 | 说明 | 前置条件 |
|:---|:---|:---|
| **鲨鱼记账解析 + 现金流分析** | 见 `DESIGN_CASHFLOW.md` | 2026Q2 数据 |
| **调仓决策质量复盘** | T+30/90/180 天绩效评估 | transaction.csv 积累3-6个月 |
| **FIFO 已实现盈亏** | 精确成本基础核算 | transaction.csv 积累3-6个月 |
| **现金分红处理** | 见 `DESIGN_DIVIDEND.md` | 待评估 |

### 11.3 依赖库

| 依赖 | 用途 | 状态 |
|:---|:---|:---|
| `pandas` | 数据处理 | 已使用 |
| `matplotlib` | 静态图表 + PDF 报告 | 已使用 |
| `plotly` | 交互式图表 | 已使用 |
| `streamlit` | Web 仪表板 | 已使用 |
| `requests` | HTTP 请求（汇率/股价） | 已使用 |
| `openpyxl` | XLSX 读取（迁移工具） | 已使用 |
| `akshare` | A股及宏观数据（CPI/M2/CSI300/PE/QVIX） | 已使用 |
| `yfinance` | 海外市场数据（S&P/NDX/黄金/个股）| 已使用 |
| `scipy` | XIRR 求解 | 已使用 |
| `openai` | AI周度评估 LLM 调用 | 已使用 |

> **目录结构**：见 [6.1 当前结构](#61-当前结构)，已反映最新状态。

---

# 第三部分：附录

## 12. 术语表

| 中文术语 | 英文术语 | 缩写 | 定义 |
|:---|:---|:---|:---|
| 单位净值 | Net Asset Value | NAV | 基金每一份额的当前价值，反映真实投资回报 |
| 累计收益率 | Cumulative Return | — | 自建仓以来的总回报比例，= (当前总资产 - 初始投入) / 初始投入（简单收益率，非 TWR） |
| 总份额 | Total Shares | — | 基金发行的所有份额之和 |
| 净现金流 | Net Cash Flow | NCF | 一个统计周期内的资金变动。建仓日 = Total_Value；买入资产 = +买入金额；卖出/赎回 = -到账金额；外部入金/取出记在 Cash 行；无操作 = 0 |
| 总市值 | Total Market Value | TMV | 所有资产的当期市场价值总和 |
| 年化收益率 | Annualized Return | — | 将任意期限收益折算为等效年度收益 |
| 年化波动率 | Annualized Volatility | — | 收益率的标准差，按年折算后的风险度量 |
| 夏普比率 | Sharpe Ratio | — | 每承受一单位风险所获得的超额回报 |
| 最大回撤 | Maximum Drawdown | MDD | 净值从峰值到谷值的最大跌幅 |
| 卡尔马比率 | Calmar Ratio | — | 年化收益与最大回撤之比 |
| 扩展内部收益率 | Extended Internal Rate of Return | XIRR | 考虑不等额、不等间隔现金流的年化回报率 |
| 时间加权收益 | Time-Weighted Return | TWR | 剔除资金进出影响的纯投资收益，即 NAV 法 |
| 资金加权收益 | Money-Weighted Return | MWR | 考虑资金投入时机的实际收益，即 XIRR 法 |
| 超额收益 | Alpha | α | 基金收益超出基准指数的部分 |
| 资产配置 | Asset Allocation | AA | 资金在不同资产类别间的分布 |
| 收益归因 | Performance Attribution | — | 分析各资产类别对总收益的贡献度 |

### TWR vs XIRR 详解

两个指标回答的是**不同的问题**，互补而非替代。

#### 核心区别

| | TWR（年化收益率） | XIRR（MWR） |
|:---|:---|:---|
| **衡量的是** | 基金策略本身的表现 | 你这个投资者的实际回报 |
| **受追加投资时机影响？** | 不受 | 受 |
| **适合用来** | 跟基准比（跑赢大盘了吗？） | 算自己真正赚了多少钱 |

#### 具体例子

**场景：**
- 1月1日：投入 10万，买在低点
- 6月1日：市场暴涨 50%，你追加投入 90万（买在高点）
- 12月31日：市场从高点跌回，净值回到初始水平

**TWR 计算（剔除资金进出）：**
```
第一段（1月→6月）：+50%
第二段（6月→12月）：-33%（从高点跌回）
TWR = (1 + 50%) × (1 - 33%) - 1 ≈ 0%
```
结论：基金策略收益为 0%，与你投了多少钱无关。

**XIRR 计算（考虑资金时机）：**
```
1月1日：-10万（投入）
6月1日：-90万（追加，买在最高点）
12月31日：+100万（市值，无增值）
XIRR ≈ -14%
```
结论：你这个投资者实际年化亏了约 14%，因为大量资金压在了高点。

#### 如何解读两者的差距

| 关系 | 含义 |
|:---|:---|
| **TWR > XIRR** | 你倾向于在上涨后追加（追涨），实际回报低于策略本身 |
| **TWR ≈ XIRR** | 投入时机对收益影响不大，资金配置较均衡 |
| **TWR < XIRR** | 你在低点投入更多（抄底），实际回报超过策略本身 |

## 13. 参考资料

| 资源 | 说明 |
|:---|:---|
| [中国证券投资基金业协会 — 基金净值计算规范](https://www.amac.org.cn) | 公募基金净值核算行业标准 |
| [CFA Institute — Global Investment Performance Standards (GIPS)](https://www.gipsstandards.org) | 全球投资绩效标准 |
| [pandas 官方文档](https://pandas.pydata.org/docs/) | 数据处理核心库 |
| [matplotlib 官方文档](https://matplotlib.org/stable/) | 静态可视化库 |
| [Plotly Python 文档](https://plotly.com/python/) | 交互式可视化库 |
| [Streamlit 官方文档](https://docs.streamlit.io) | Web 仪表板框架 |
| [AKShare 文档](https://akshare.akfamily.xyz) | A 股及金融数据接口 |
| [yfinance 文档](https://github.com/ranaroussi/yfinance) | 海外市场数据接口 |
| [scipy.optimize 文档](https://docs.scipy.org/doc/scipy/reference/optimize.html) | XIRR 数值求解 |

---

> **文档维护说明**：本文档应随系统演进持续更新。每次重大架构变更后，请同步修改对应章节并更新版本号。
