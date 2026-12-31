# Dashboard GitHub 发布

> 日期：2026-12-28；状态：已实现

## 使用目标

保存主基金或儿子基金的 Weekly Update 后，在同一个 Dashboard 的侧边栏查看日期与发布状态，点击一次「📤 发布到GitHub」。容器直接对挂载的私有知识库执行 Git；GCP 下一次同步知识库时采用新版每日持仓清单。保存快照仍然只保存本地数据，发布由按钮明确触发。

## 数据与状态

`src/github_publish.py` 从各账户已保存的 portfolio.csv 生成 PublicationPlan。主基金和儿子基金分别使用自己的最新日期，允许日期不同；儿子基金没有账本时展示无数据，主基金缺失或账户数据无效时停止发布。预览和发布均不调用行情 API，也不读取尚未保存的编辑草稿，不修改原始账本。

每次重新生成最新快照、基金总览、持仓说明和周报；主基金同时生成决策一览与最小每日推送清单。周报复用 `weekly_report.render_weekly_report()`，既有 `generate_weekly_report()` 保存接口保持兼容。儿子基金现金计入总资产，排除在持仓盈亏表之外。

**标的报价表（2026-12-28）**：两只基金的_dashboard.md从各自raw_df最新快照新增标的名称（代码）、单位净值／价格、原始报价币种和快照日期。不查询新行情、不反推报价，黄金按人民币／克；排除Cash和清仓行。按用户约定，日期列统一使用该基金最后保存的快照日期，去掉未记录／待确认提示，不要求额外核验；该展示调整不修改CSV中的来源日期或价格绑定数据。Weekly Update同步与GitHub发布共用renderer，Son原始数据通过可选son_raw_df传入，读取CSV保留代码前导零；原有盈亏表和图表保留。51项报价表、Obsidian、发布与导航回归测试通过。

两份真实看板已发布为知识库版本7472b4d：主基金33条报价、儿子基金2条报价。验证剔除新增报价节后，原有看板内容完整保留；CSV原文未变，未重写其他报告，发布预览无待更新文件。

按用户要求简化日期展示后，两份看板更新至知识库版本763f8156；均显示各自保存的2026-12-25快照日期，去掉未记录／待确认提示。原有看板内容和CSV未变，51项相关测试通过。

**百分数口径（2026-12-28修复）**：nav_engine的Max_Drawdown(%)列已是百分数，例如-3.99；既有Obsidian快照renderer的max_drawdown参数是小数比例，例如-0.0399，内部乘100导出百分数。GitHub发布调用处必须先除100，与Weekly Update的同步路径保持一致。此前新发布路径遗漏转换，导致12-25快照错误显示-399.0，真实回撤为-3.99%；修复不修改CSV或净值算法。回归用基金从1200降到1100、无外部现金流的例子，验证生成和Git提交均为-8.33%。

本轮40项发布、Obsidian导出与侧边栏回归测试通过。已备份并将12-25快照修正为-3.99，随当前来源摘要提交为知识库版本4801b1c；金额、净值和其他业务字段不变，所有CSV原文未变，未重写其他报告。扫描历史快照仅此文件出现超过100%的错误；修正后标准发布预览无待更新文件。

状态比较待生成文件的完整内容与本地 origin 跟踪记录，展示「已发布／待发布／待核验／无数据」。这是上次已知的 GitHub 版本；浏览页面不会自动 fetch，点击发布才联网核验。快照 frontmatter 的 `source_sha256` 绑定对应账户来源摘要，所以日期相同但 CSV 内容改变仍会成为待发布。相同每日清单保留原 generated_at，避免重复生成造成无意义提交。预览缓存最多20秒，并以来源内容摘要失效。

**大类收益统计（2026-12-28）**：两只基金看板增加权益、固收、黄金的市值、含现金占比、净值、累计／本期TWR和累计盈亏，以及大类净值走势。现金仅展示余额和占比；从各自已保存历史聚合，复用同一计算模块，无新增行情查询或CSV字段。Web和Obsidian口径一致，见[大类收益设计](DESIGN_ASSET_GROUP_PERFORMANCE.md)。

两份看板已更新并推送为知识库版本95ce21d，逐行核验与Web计算模块输出一致；原有看板内容和全部CSV原文未变，108项相关测试通过。

## 提交范围

仅允许以下明确生成的文件，Git add 和 commit 均显式指定路径：

- `familyfund/_dashboard.md`、`familyfund/_decisions.md`。
- `familyfund/snapshots/YYYY-MM-DD.md`、`familyfund/weekly_reports/YYYY-MM-DD.md`、`familyfund/holdings/*.md`。
- `familyfund/son_fund/` 下相应总览、快照、周报和持仓说明。
- `familyfund/push/daily_monitor.json`。

研报、PDF、原始 CSV、导航和工作目录不会被附带提交。历史文件不删除；持仓说明的人工保留区以及决策一览的人工说明保留。旧决策一览在固定自动生成尾注之后的说明迁入人工区。自动内容区域按已保存账本重新生成，人工笔记应写在标记区域。

## 发布过程与失败处理

1. 点击时重新读取来源并生成计划，取得账户发布锁，确认仓库根目录和正常 origin 跟踪分支。
2. 若已有其他暂存文件则停止。Fetch 当前分支，远端领先时仅允许 fast-forward；分叉时停止；不强推、不自动解决冲突。已有未推送提交只能包含允许的周更路径。
3. 复核来源和人工内容摘要。生成文件变更前备份到 `$FAMILYFUND_DATA/backups/github_publish/`，原子替换，保留宿主机文件所有权；同步 iCloud 的本地周报副本。
4. 显式暂存，验证路径、内容和来源，再以 `commit --only` 提交所列文件，核验提交内容后 push。
5. 写入 `$FAMILYFUND_DATA/cache/github_publish.json`，记录成功时间、提交 SHA、各账户日期或脱敏错误。

推送失败保留本地提交，下次点击先核验远端，再重试；相同内容不重复 commit。提交前失败只清理本次路径的暂存状态，生成文件和原始账本保留。其他任务的未暂存文件不受影响。来源或人工笔记在发布期间变化则停止并要求刷新，不发布旧预览。

## Docker 与 SSH

Docker 镜像增加 Git 和 OpenSSH client。Mac Docker Desktop 的 `/run/host-services/ssh-auth.sock` 以只读 bind 挂载，容器通过 SSH_AUTH_SOCK 调用宿主机 agent。只挂载已验证的 GitHub 主机公钥文件到 `/etc/ssh/ssh_known_hosts`，启用 BatchMode、连接超时和严格主机验证。私钥留在 Mac，不挂载整个 ~/.ssh，不复制私钥，不在代码或文档写入 Git 身份或连接凭据。

重建验证发现新版Streamlit移除了现有Tab状态保留所需的上下文属性，MCP 2移除了FastMCP入口，因此requirements固定到原容器已验证的Streamlit 1.57.0与MCP 1.27.1。升级这两项须先验证导航及MCP接口，不随发布功能重建而自动升级。

首次在宿主机执行：

```bash
python3 scripts/setup_github_publish.py --write
docker compose up -d --build
```

设置脚本先验证既有 GitHub SSH 身份；agent 为空时尝试将已被接受的现有身份加入 Mac Keychain agent。Git 作者沿用宿主机配置，仅写入知识库本地 `.git/config`。已验证的主机公钥生成在被 Git 忽略的 `.local/github_known_hosts`，可用 FAMILYFUND_GITHUB_KNOWN_HOSTS 指定其他本地文件。此方案针对 Mac Docker Desktop；重启或 agent 锁定后若认证失败，先在宿主机解锁现有身份，再运行设置脚本，不需要另建密钥。

### SSH恢复与文件挂载（2026-12-31修复）

发布失败时已实测出现agent没有身份，以及容器内可信主机文件缺失的情况。先运行宿主机设置脚本重新加载已获授权的现有身份并核验主机公钥；如果可信文件的旧挂载已经失效，用 docker compose up -d --force-recreate familyfund 重新建立挂载，再核验容器认证。仅重启已有容器不重新建立文件挂载。

设置脚本此前用os.replace刷新已有可信主机文件，会更换inode；Docker Desktop的单文件bind mount可能继续引用旧文件或无法读取。现在首次创建仍用临时文件原子替换，刷新已有文件时保留inode、权限与所有者，拒绝软链接。刷新必须先通过宿主机SSH认证并取得已经验证的主机公钥；私钥仍只在宿主机，严格主机验证保持启用。并发认证可能短暂失败，可重试，不能关闭主机验证。

4项相关配置测试通过。回归测试用已打开的文件描述符模拟旧挂载，验证刷新后读到新内容且inode、权限与所有者不变；另覆盖首次创建、临时文件清理及软链接拒绝。原发布范围、账户数据与失败重试规则不变。

恢复后从容器按现有发布流程成功推送两只基金2027-01-01快照，知识库提交d5f9b46，待发布文件0；发布前后原始portfolio／transaction／SAP计划CSV摘要一致。没有修改原始账户流水或推送其他目录。

## 验证

仅运行本次相关测试：`test_github_publish.py`、`test_github_publish_sidebar.py`、`test_github_publish_environment.py`、`test_obsidian_sync.py`、`test_weekly_report.py`。使用临时 bare origin 验证实际 Git 提交／推送及重试，用 Streamlit AppTest 验证按钮读取新保存内容和错误反馈；回归覆盖同日修改、日期不同、人工区、Cash 盈亏排除、暂存保护、分叉、来源并发修改及发布锁。部署后核验容器认证、健康检查和真实账本发布回执。

2026-12-28完成验证：容器内发布、侧边栏、Obsidian、周报、每日清单与Tab导航共64项相关测试通过；宿主机SSH配置与挂载契约2项测试通过。Dashboard健康检查、MCP导入与SSE入口、容器GitHub agent认证均通过。真实主基金／儿子基金12-25数据从容器发布为知识库提交 `59e4895`，发布后待更新文件0；原始账户CSV与无关笔记原文未变。最终容器真实发布预览约1.1秒，不含联网push耗时。
