# DESIGN: 研报库 Tab（Research Library）

> **版本**: v0.2
> **创建日期**: 2026-05-18
> **状态**: 2026-12-25来源归档约定已确定；其余UI章节保留初版设计记录

## 研报来源归档与跨Harness共享规则（2026-12-25）

本节是当前归档规则，适用于新建、更新和审核研报的所有agent/harness。用户当前明确指令优先；旧目录和初版UI设计不覆盖本节。它约定资料存放与核验，不新增Dashboard功能。

### 原始文件与知识库副本

| 内容 | 默认存放位置 | 同步范围 |
|---|---|---|
| 完整财报、公告等原始PDF | iCloud的FamilyFund研报库，标的目录的reports/ | 保留在FamilyFund；默认不复制到Obsidian、知识库GitHub或GCP |
| 研报主稿、跟踪与历史稿 | 同标的analysis/，并同步到Obsidian对应研究目录 | Obsidian、知识库GitHub及GCP知识库副本 |
| 来源索引、原始网址、关键页摘录、报价、计算底稿与必要图表 | analysis/下的底稿目录，并同步到Obsidian对应底稿目录 | 同上，用于追溯研究依据与复算 |

原件目录通过src/research_library.py的get_reports_dir()解析：优先使用有效的FINANCE_REPORTS_DIR，否则使用$FAMILYFUND_DATA/Finance Reports。不要凭回忆使用data的上一级。持仓标的放根目录，观察标的放_watchlist/；能力圈拓展沿用已确认的独立父目录，不为归档规则合并研究范围。

Obsidian根目录从当前本地配置及实际vault结构确认；一般研报在familyfund/research/<标的>/，能力圈拓展沿用原目录。GCP读取知识库Git副本，不假设它能够访问Mac的iCloud原件。不得用指向本机原件的软链接冒充可同步PDF。

**Obsidian没有PDF，或没有名为sources的目录，不等于来源缺失。**现有sources/<日期>/、_sources/和研究底稿_<日期>/均为有效底稿目录。按功能核验，保留原命名；不为统一名称擅自搬迁、重复存档或删除历史文件。默认不批量清理已存在的Obsidian PDF，除非用户明确要求。

### 来源证据与可读入口

1. 先检查现有原件和底稿。在用户授权的研究范围内，可以从公司、交易所或可靠的公开镜像补充原件；无法取得时说明缺失，不能用摘要冒充完整财报或声称已经审阅未取得的文件。
2. 研报末尾提供“来源与计算底稿”入口，说明原始PDF在FamilyFund的reports/，并链接Obsidian中实际存在的底稿。不要生成指向知识库里不存在PDF的链接。
3. 来源清单至少记录所用文件名或来源标题、报告期间、披露日期、原始网址、完整报告/摘要/公告等类型、引用页码。已下载原件记录页数和SHA256；非PDF来源保留可核验摘录并注明渠道。来源清单可以是sources.json或可读Markdown，不强制增加重复文件。
4. 将研究日期、财务截止、公告事件日期、报价市场时间和采集时间分开。归档或补链接本身不推进研究日期或财务截止，也不改变投资决策。
5. 摘录与计算文件应能独立追溯事实和复算数字；摘录不替代完整原件。仅持有GCP/Git副本的agent需要全文复核时，可访问公开原网址，或明确说明未能取得全文的核验边界。

### 完成核验与发布

- 核验reports/中所用原件存在、可读，页数与来源清单一致；记录的SHA256与原件相符。无需机械要求所有来源都有PDF。
- 核验FamilyFund与Obsidian主稿一致，底稿入口存在，引用页码与财报期间明确，计算和报价保留真实时点。
- 修改前备份、检查并发变更；保留原件、历史稿、底稿及决策历史，不修改账户流水。仅修复链接时更新主稿摘要，不将其写成新的投资判断。
- 新增或实质更新研究后维护familyfund/research_catalog.json，运行索引生成器的--write和--check。纯文档工作核验来源、算术、链接及索引，不运行软件测试。
- 只提交本任务相关的知识库文件并push；GCP取得后续Git同步的Markdown与底稿副本，不需要本机持续开机。代码仓库只提交规范/代码，不提交iCloud原件或账户数据。
- 文档及commit不写凭据、私有连接信息或个人敏感数据；原件的位置用环境变量和相对目录说明。

例：贵州茅台（600519）的4份财报/公告PDF存于FamilyFund的_watchlist/<标的>/reports/；Obsidian的研究底稿_20261225/保存来源清单、摘录、报价与计算。该布局完整有效，无需再向知识库复制PDF。

---

## 一、定位

独立的第 6 个 Tab（暂名"研报库"），管理个股财报与分析文档。

### 两个入口

- **持仓 Tab 联动**：持仓行有对应研报时显示 `📄` 图标，点击跳转到研报库并定位该标的
- **直接访问**：独立浏览所有持仓中 + 观察中的标的

---

## 二、数据源

### 文件结构（iCloud）

```
$FINANCE_REPORTS_DIR/
├── 成都银行（601838.SS）/
│   ├── analysis/
│   │   └── 2026-05 芒格框架分析.md
│   └── reports/
│       ├── 2025年年度报告摘要.pdf
│       └── 2026年Q1报告.pdf
├── 思爱普（SAP）/
│   ├── analysis/
│   └── reports/
├── 腾讯控股（00700.HK）/
│   ├── analysis/
│   └── reports/
├── _watchlist/
│   ├── 阿里巴巴（09988.HK）/
│   ├── 农夫山泉（09633.HK）/
│   └── ...（共 9 个观察标的）
└── _meta/
    ├── ticker_map.json
    ├── 家庭基金投资框架：2026年5月版.md
    └── 财富、选择与投资的哲学框架.md
```

### ticker_map.json 结构

```json
{
  "持仓": {
    "成都银行（601838.SS）": {
      "portfolio_codes": ["601838.SS"],
      "yf_symbol": "601838.SS",
      "full_name": "成都银行股份有限公司"
    }
  },
  "观察": {
    "阿里巴巴（09988.HK）": {
      "portfolio_codes": [],
      "yf_symbol": "09988.HK",
      "full_name": "阿里巴巴集团控股有限公司"
    }
  }
}
```

`portfolio_codes`：用于从 `portfolio.csv` Code 字段反查文件夹（联动）。
`yf_symbol`：基本面分析用的 yfinance symbol。

---

## 三、布局

```
┌─ 左列（30%）──────────────┐  ┌─ 右列（70%）─────────────────────────┐
│ 🔴 持仓中                 │  │  成都银行（601838.SS）                 │
│   • 成都银行 ◀ (选中)     │  │  ──────────────────────────────────  │
│   • 思爱普               │  │  📄 分析文档                           │
│   • 腾讯控股              │  │    • 2026-05 芒格框架分析         ▶   │
│                           │  │                                      │
│ 👁 观察中                 │  │  📋 原始财报                           │
│   • 阿里巴巴              │  │    • 2025年年度报告摘要.pdf    ⬇       │
│   • 农夫山泉              │  │    • 2026年Q1报告.pdf          ⬇       │
│   • 招商银行              │  │                                      │
│   • ...                  │  │  ──────────────────────────────────  │
│                           │  │  [Markdown 全文渲染区]                │
└───────────────────────────┘  └──────────────────────────────────────┘
```

---

## 四、交互逻辑

1. **左列**：按 `ticker_map.json` 顺序，持仓在上、观察在下；点击标的名高亮并刷新右列
2. **右列 — 分析文档**：`analysis/` 下的 `.md` 文件，按文件名排序，点击展开正文（`st.markdown` 渲染）
3. **右列 — 原始财报**：`reports/` 下的 `.pdf` 文件，列出文件名 + `st.download_button` 下载
4. **右列 — 渲染区**：被选中的 `.md` 全文，支持表格、标题等 GitHub Flavored Markdown

---

## 五、持仓 Tab 联动

持仓 Tab 的资产行中，凡 `Code` 字段能在 `ticker_map.json` 的 `portfolio_codes` 中匹配，该行末尾显示 `📄` 按钮：

```python
st.session_state['research_target'] = folder_name
# 跳转到研报库 Tab 并定位该标的
```

---

## 六、新增模块

### `src/research_library.py`

| 函数 | 说明 |
|------|------|
| `load_ticker_map(reports_dir)` | 读取 `_meta/ticker_map.json` |
| `list_tickers(reports_dir)` | 返回 `{持仓: [...], 观察: [...]}` 文件夹名列表 |
| `list_ticker_files(reports_dir, folder_name)` | 返回 `{analysis: [...], reports: [...]}` |
| `read_analysis_md(reports_dir, folder_name, filename)` | 返回 md 文本 |

### 环境变量

`FINANCE_REPORTS_DIR`：指定 Finance Reports 目录路径。

若未设置有效目录，从 `FAMILYFUND_DATA` 推导：`os.path.join(FAMILYFUND_DATA, 'Finance Reports')`，与 `src/research_library.py::get_reports_dir()` 一致。

---

## 七、待决策

| 问题 | 选项 | 倾向 |
|------|------|------|
| PDF 查看方式 | 下载 vs iframe 内嵌预览 | 待定 |
| Tab 顺序 | 第 9 个（现有 8 个 Tab 之后） | 第 9 个 |
| `_meta` 框架文档 | 是否在研报库展示 | 待定，可作独立小节 |
