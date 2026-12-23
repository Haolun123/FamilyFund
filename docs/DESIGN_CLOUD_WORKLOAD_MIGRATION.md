# AWS → GCP：后台负载迁移记录

核验日期：2026-12-23。当前状态：按用户要求停用GCP的FlightRMS常驻服务及航空周／月报任务；市场温度计工作日北京时间08:30采集与推送保留。AWS至GCP迁移及每日cron修复已完成，历史记录保留；腾讯计算节点方案弃用，COS存储继续使用原配置。连接地址、主机名及密钥文件使用占位符；真实信息见本机SSH及本地配置，不入Git。

**部署与验收见第十二节，调度修复见第十三节，当前航空停用状态见第十四节。**第一至十三节为历史记录，不能将其中航空active／enabled等迁移时状态当作当前状态。

## 一、结论和资源

按当前负载，腾讯实例容量足以承接业务，但其直连Yahoo测试未通过；GCP核心Yahoo客户端测试通过，资源容量仍待核验。AWS与腾讯均未运行Docker，也未发现这两个业务的Web服务。迁移主要是Python Worker、定时任务、配置和状态，不涉及网站域名或数据库服务切换。下方账户、路径及时区步骤最初针对腾讯拟定；如选择GCP，须核实目标实际配置后调整，不能直接照搬。

采样时间约2026-12-15 04:09 UTC，CPU为10秒窗口，不能代替长期峰值或IO、带宽测试。

| 项目 | AWS源机 | 腾讯目标机 |
|---|---:|---:|
| 架构／逻辑CPU | x86_64／2 | x86_64／2 |
| 内存总量 | 915 MiB | 1,962 MiB |
| 可用内存 | 447 MiB | 1,550 MiB |
| Swap | 0 | 2,048 MiB，采样时未使用 |
| 磁盘总量／可用 | 约10／5.95 GiB | 约39／31.46 GiB |
| CPU忙碌率／10秒 | 约0.0% | 约1.2% |
| 操作系统 | SUSE Linux Enterprise Server 16.0 | Ubuntu 26.04 LTS |
| 系统Python | 3.13.11 | 3.14.4 |
| 时区 | UTC | Asia/Shanghai |

FlightRMS常驻进程RSS约103 MiB，启动以来VmHWM约115 MiB；这是单进程水位，不是全部任务总峰值。服务从11月6日起运行，NRestarts为0；近两天所取300行日志无ERROR或Traceback。

旧部署文档的Amazon Linux描述与当前实测不符，不能照搬yum/dnf安装脚本。目标Ubuntu需使用适合其系统的安装路径。

## 二、迁移的四项任务

| 工作负载 | 实际执行方式 | UTC时间 | 北京时间 |
|---|---|---|---|
| FlightRMS Worker | `flightrms.service`常驻，轮询COS | 持续 | 持续 |
| FlightRMS周报 | 用户cron＋weekly包装脚本 | 周日00:30 | 周日08:30 |
| FlightRMS月报 | 用户cron＋monthly包装脚本，内部判断月末 | 每日00:30 | 每日08:30，实际仅月末 |
| FamilyFund每日采集与推送 | 用户cron＋`daily_push.py` | 周一至周五00:30 | 周一至周五08:30 |

PE/PB历史采集是`daily_push.py`的一部分，不是独立常驻服务。此入口还追加波动率历史并推送市场摘要。迁移这一整条任务即可。

本地Streamlit Dashboard、iCloud的`portfolio.csv`和用户持仓输入不属于服务器迁移范围。

## 三、必须保留的源状态

### FlightRMS

- 生产仓库基准`9a7411583c37`，有19项工作区变化，包含业务Python、部署脚本、测试及文档。重新clone不能复现生产状态，迁移必须包含修改和未跟踪文件。
- 实际服务使用`ec2-user`、`/home/ec2-user/FlightRMS`、`/etc/flightrms.env`。不要把仓库服务模板当作当前生产unit；另有`deploy/.env`，需核对实际有效配置。
- 保留完整业务数据：`data/output/snapshots/`、`booking_curve_log.csv`、输入、输出、参考日历及竞品文件。仓库约188 MiB，包含旧venv。
- Worker有三处旧账户快照路径硬编码。首轮保留原账户和目录，避免迁移时重构业务代码。
- COS只读验证成功，有23个输入日期，最新11月19日。这解释了本地最新快照日期，不能仅凭12月没有新CSV认定Worker停摆。
- 周报、月报日志为空，不能单独证明任务失败；需结合实际包装脚本和COS输出核验。

### FamilyFund

- 源仓库`8c30d5680d32`，工作区无修改。首轮迁移源版本，不顺便升级到本机最新开发分支。
- 目录`/home/ec2-user/familyfund`，独立venv为`familyfund-venv`，配置为`familyfund.env`。
- 保留整个`~/data/`，至少包括`market_cache.json`、`fundamentals_history.json`、`vol_history.json`、`watch_symbols.json`，及存在时的其他配置和历史文件。
- 腾讯、SAP、VOO、QQQ、VTI、ASHR、MCHI分别有141—153条基本面历史，最新均为12月15日；QVIX有151条，最新12月15日。迁移后逐标的核对条数、日期范围和摘要，不以重新抓今天数据代替历史。
- 12月15日采集、推送成功，最近所取日志片段无ERROR或WARNING。源环境是目标验证的比较基准。

## 四、目标环境选择

建议继续采用systemd＋cron，避免同时增加Docker层。

1. SSH仍用`ubuntu`管理，在目标创建独立`ec2-user`运行账户及原目录。保留快照硬编码路径；复制后设置目标账户所有权，不照搬数字UID。
2. 另装Python 3.13兼容运行时，优先复现3.13.11；补丁版不可得时在3.13次版本内验证。不直接改用目标系统3.14。
3. 分别重建两个venv，按源机包名和版本安装。FlightRMS的pandas为3.0.5，FamilyFund为3.0.2，不合并依赖，也不跨系统复制旧venv解释器和二进制。
4. 保持目标Asia/Shanghai时区，业务cron改为`30 8`：周报星期日，月报每日带原月末判断，FamilyFund周一至周五。保留腾讯代理及系统维护任务。
5. 保持原COS bucket、region、前缀和Webhook。实例位于新加坡不意味着bucket已迁移，不能自动修改`COS_REGION`。

## 五、网络验证关卡

两轮直接HTTP探测：Yahoo主chart和备用chart接口AWS均为200、腾讯均为429；东方财富公开接口两边均为502；PyPI入口两边均为200。源FlightRMS的COS认证读取通过，实际轮询周期300秒。

urllib探测不能代替正式yfinance客户端验证。目标venv准备好后必须读取实际市场摘要、股价、PE/PB和波动率，必要时核验备用数据源或稳定出口。包索引可达也不保证全部wheel兼容。

2026-12-15公开资料复核：未找到Yahoo或yfinance针对腾讯云、新加坡机房的明确禁用公告。yfinance是调用Yahoo接口的第三方客户端；官方项目[issue #2422](https://github.com/ranaroussi/yfinance/issues/2422)包含AWS Lambda与本地环境同样429的案例，也有相同请求头下浏览器／curl成功而Python requests失败的报告，涉及TLS客户端指纹及会话差异。[issue #2518](https://github.com/ranaroussi/yfinance/issues/2518)显示升级和更换HTTP后端也不保证解决。社区案例是诊断线索，不是Yahoo公开的完整限流政策。

因此当前证据仅支持“该腾讯出口＋urllib请求方式被Yahoo拒绝”，不能写成“腾讯云禁止yfinance”。新加坡地域不能保证云IP段信誉或客户端会话被接受。下一步比较相同版本、完整Cookie／crumb会话与HTTP后端的低频yfinance读取，再决定是否需要改数据源或出口。

用户已明确AWS近期回收，不采用AWS作为跳板或长期数据出口。如果目标正式客户端仍持续限流且备用来源不能满足需求，不能因文件复制完成就宣布迁移成功；应选择已验证的其他目标或补齐替代数据源。FlightRMS若先验证通过，可按应用分别切换。后续备用接口探测及正式客户端结果另行记录，不能用一次探测推定永久封禁。

目标COS认证验证只列举／下载，不在准备阶段启动会上传报告或发消息的Worker。

## 六、执行步骤

### A. 备份、同步与目标准备

- 保存源实际systemd unit、业务用户cron、周报/月报包装脚本、logrotate、代码与状态清单，包含全部生产修改。
- 先同步静态代码和参考文件。凭证仅通过加密连接传输，临时备份目录权限受限，不入Git；本机SSH私钥不上传服务器。
- 创建账户、Python和独立venv，恢复配置；业务服务和任务保持未启用状态。
- 对照实际服务命令生成目标unit和包装脚本，不直接运行面向旧OS的初始化脚本。

### B. 隔离验证

- 校验历史摘要、逐标的条数和日期、模块导入、COS认证读取及真实行情客户端。
- FlightRMS使用临时工作目录和独立输入、输出、快照、曲线日志验证报表；仅设置`--out-dir`不能隔离全部副作用。运行源版本座位配置相关回归测试，比较关键报表数据，不用包含生成时间的Excel哈希当业务一致性证据。
- FamilyFund运行匹配源版本的market_monitor、fundamentals相关检查及真实数据读取，不用会推送的`daily_push.py --force`作为普通测试。
- 记录目标实际耗时、内存峰值和失败情况。

### C. 单写方切换

1. 避开08:30窗口，确认源机没有正在生成报告的任务。
2. 暂停源业务cron，等待在途任务结束，保留其他系统cron。
3. 停止源FlightRMS Worker，确认业务进程已退出。
4. 最后同步动态快照、曲线日志和市场历史，重新校验摘要与条数。
5. 启动目标Worker、启用目标业务cron，确保只有一台负责写COS和发送通知。
6. 更新本机`ff-pull`连接配置，从腾讯读取市场数据；保留原`ec2`命令作为回滚入口。

COS输出检查不是分布式锁，两机并行可能同时通过检查并重复生成报告／通知。切换时必须确认旧机退出再启新机。

FlightRMS轮询会暂停数分钟，COS仍可接收客户输入，恢复后继续处理；实际停顿取决于最后同步和验证耗时。

### D. 观察与AWS退出

- 验证旧COS输出不重复处理，下一批真实输入生成正确报告。
- 验证下一次交易日08:30采集成功，历史正确追加，`ff-pull`取到同一份新数据。
- 周报/月报先完成隔离验证和调度检查，再观察实际运行。
- 建议观察1—3天后停止AWS并保留恢复所需磁盘和配置；终止实例属于后续独立操作。

## 七、回滚与验收

回滚先停目标业务cron和Worker并等待在途任务退出，再将目标新增状态同步回源，核对COS已生成输出和本地快照，最后恢复源服务。不能两台同时写，也不能用旧缓存覆盖目标新增历史。

| 验收点 | 标准 |
|---|---|
| 代码与依赖 | 源生产修改完整，两套venv版本差异经过验证 |
| 历史 | 摘要、PE/PB及QVIX条数、日期范围一致 |
| FlightRMS | COS可读，隔离报表关键数据一致，正式启动不重报旧输入 |
| FamilyFund | 正式客户端取得有效数据，下一次调度日期及追加正确 |
| 时区 | 北京时间08:30、周报星期和月末判断不偏移 |
| 单写方 | 源停止后才启目标，在途进程已确认 |
| 本机同步 | `ff-pull`读取腾讯新状态，iCloud历史保留 |

## 八、工作量和当前状态

预计环境准备、同步和隔离验证约1—2小时，正式切换目标为几分钟。行情限流、Python运行时和wheel获取可能延长时间。

当前业务仍由AWS运行。AWS／腾讯资源、服务、cron、配置路径、依赖、状态及公共接口盘点已完成，源COS只读验证通过。腾讯和GCP均未安装目标生产环境；两者/tmp分别建立了隔离Python／yfinance测试环境，腾讯直连测试失败（第十节），GCP核心客户端测试通过（第十一节）。目标COS认证读取仍待验证；GCP还需资源、完整业务依赖及调度验证。

## 九、替代数据源及腾讯机实测

2026-12-15补充：项目已有AKShare、东方财富、CBOE、理杏仁及Frankfurter，但各模块按字段分工，不等于每个Yahoo字段都有有效备用源。理杏仁目前主要用于红利指数分析，市场温度计的美股部分和基本面历史仍主要走Yahoo。

使用现有Token在腾讯实例进行少量只读调用，补齐理杏仁要求的Accept-Encoding:gzip并解压响应后，以下接口HTTP200、业务code=1：

| 数据 | 实测可用来源 | 最新返回日期 | 边界 |
|---|---|---|---|
| 标普500点位、PE-TTM、PB | 理杏仁美股指数接口，.INX | 2026-12-14 | 新PE口径需与原VOO代理校准 |
| 沪深300点位、PE-TTM、PB | 理杏仁大陆指数接口，000300 | 2026-12-14 | 其他指数需逐项核验 |
| 腾讯港股价格、PE-TTM、PB | 理杏仁港股非金融公司接口，00700 | 2026-12-14 | 银行、保险等使用各自接口；其他财务字段另核验 |
| 伦敦金价格 | 理杏仁黄金宏观接口 | 2026-12-11 | 现货与原GC=F期货不同，且本次有更新滞后 |
| 美国10年期国债收益率 | 理杏仁国债宏观接口 | 2026-12-10 | 本次有滞后；比例与百分数单位需统一 |
| VIX日线 | CBOE官方CSV | 2026-12-14 | 实测HTTP200；项目现有VXN也使用CBOE，但本轮未单独测试VXN |

早先理杏仁HTTP400是诊断脚本缺少gzip请求头，已定位并修复，不能视为腾讯云或账号禁用。API通过不等于所有数据符合当日新鲜度要求；黄金和国债必须保留实际日期。

建议按字段接入备用来源：大陆／港股与已确认美股指数估值优先理杏仁；VIX/VXN用CBOE，FRED可作为日频候选；汇率保留现有Frankfurter并验证目标连通性。纳指100、SAP及美股ETF基本面仍需要单独核验来源，不能把只返回.INX的美国指数元数据当成全部美股覆盖。

补充纳指权限核验：当前Token请求.NDX元信息及基本面均返回HTTP403、业务code=0，错误为“你不能够访问纳斯达克指数的信息”。这说明当前账号不能直接使用该接口；是否可开通、所需套餐和授权范围应向理杏仁确认，不能推断为腾讯网络失败，也不能保证购买任意套餐就能解决。

美股股票与ETF可进一步评估EODHD、FMP等商业API。EODHD文档提供股票估值与ETF基本面，FMP提供TTM财务比率；未验证这些商业API在本账号、目标机和具体标的上的权限、价格和字段完整性，不声称可立即替换。

接口切换必须保存来源、原始代码、币种、行情日期和估值口径。VOO／QQQ的ETF PE不自动等于指数PE；理杏仁统计有多种权重方式。用既有历史做重叠期比较，再决定是否沿用矩阵阈值。黄金现货替换期货时，应重新构建同源历史和均线，不拼接两种价格序列。旧历史保留，不用新来源重写此前记录。

官方参考：[理杏仁美股指数基本面](https://www.lixinger.com/api/open-api/html-doc/us/index/fundamental)、[港股公司基本面](https://www.lixinger.com/api/open-api/html-doc/hk/company/fundamental/non_financial)、[API目录](https://www.lixinger.com/api/open-api/url-doc)、[CBOE VIX历史](https://www.cboe.com/tradable_products/vix/vix_historical_data/)、[EODHD基本面](https://eodhd.com/financial-apis/stock-etfs-fundamental-data-feeds)。

### VOO／QQQ东方财富通道：补充实测

2026-12-15直接核验东方财富美股ETF页面和接口，确认QQQ为105.QQQ、VOO为107.VOO。腾讯与AWS均取得两只ETF各300条日线，日期从2025-10-06至2026-12-14；可从最新日线读取收盘价，并计算日频均线。对应AKShare接口为stock_us_hist；stock_us_spot_em也封装东方财富美股报价。

报价与估值分开处理：AWS的东方财富单证券报价成功，VOO／QQQ的动态、静态、TTM PE及PB均返回0.0，属于缺失／无效值，不代表零倍估值。腾讯的该实时报价请求本次连接被关闭，但日线通道正常，日频采集无需因此放弃东方财富。

因此东方财富已是价格历史的可用替代来源，不能把“美股ETF基本面仍待补齐”误写成“VOO／QQQ价格也只能使用Yahoo”。PE仍需ETF组合估值来源；EODHD文档有ETF估值数据，StockAnalysis公开QQQ页面也有PE指标，但后者是网页数据而非已验证的稳定API，均需核验字段口径和更新日期。现有温度计主行情序列仍是指数，采用ETF作为代理时应显式配置并核对复权和均线口径。

页面参考：[QQQ行情](https://quote.eastmoney.com/us/qqq.html)、[VOO行情](https://quote.eastmoney.com/us/VOO.html)。

## 十、完整yfinance客户端直连测试

2026-12-15约05:06 UTC完成核验。用户明确AWS近期回收，不采用AWS作为跳板或长期数据出口。本次Yahoo请求全部由腾讯实例直接发起，没有代理或AWS转发。

测试环境完全位于腾讯/tmp/familyfund_yahoo_client_20261215，独立缓存，不写FamilyFund正式数据或定时任务。固定为此前核验的AWS环境版本：Python3.13.11、yfinance1.2.2、curl_cffi0.15.0、requests2.33.1、pandas3.0.2、numpy2.4.4。实际默认后端为curl_cffi.requests.session.Session，浏览器模拟配置为chrome；已清除测试进程的代理环境变量。

| 检查 | 结果 |
|---|---|
| QQQ最近5日日线 | YFRateLimitError；HTTP429 |
| QQQ.info，包括PE | YFRateLimitError；HTTP429 |
| VOO最近5日日线 | YFRateLimitError；HTTP429 |
| VOO.info，包括PE | YFRateLimitError；HTTP429 |
| SAP.info，股票基本面 | YFRateLimitError；HTTP429 |

共记录10个HTTP响应，包含会话初始化、crumb、chart及quoteSummary，全部429。每个检查仅执行一次，检查之间间隔4秒；不进行持续重试。不是只有普通urllib失败，匹配版本的完整默认客户端也未能读取数据。

结论限定于当前实例／出口／时点：当前直连Yahoo不适合作为迁移后的生产采集路径。尚不能区分单个IP信誉、云网段、网络路径或Yahoo临时策略，也不能推广为所有腾讯云／新加坡实例永久禁用。

用户不新增实例试错，也不使用AWS跳转。后续优先推进已验证的东方财富、理杏仁和CBOE通道，再补齐ETF估值与SAP基本面缺口。改公网IP或采购数据API属于另外的决策，不在本次测试中执行。

原始客户端结果保存在[evidence/tencent_yfinance_test_20261215.json](evidence/tencent_yfinance_test_20261215.json)。

### 更换公网IP后的复测

2026-12-15约05:11 UTC，用户已更换现有腾讯实例公网IP。SSH主机密钥与此前一致，确认是同一实例；两个独立公网回显服务均确认实际请求出口匹配新IP，不再匹配旧IP。

保持Python和所有关键依赖版本不变，使用新独立缓存路径复测相同五项：QQQ历史、QQQ.info、VOO历史、VOO.info、SAP.info。五项均为YFRateLimitError，10个HTTP响应仍全部429。默认curl_cffi后端及chrome模拟不变，未使用AWS或其他代理。

更换入口与实际出口均未解决问题，不能仅用旧公网IP或旧缓存解释现象。仍不能据此确认整个腾讯云被永久禁用。迁移方案按当前实例直连Yahoo不可用处理，避免继续购买其他地区实例试错。

复测证据：[evidence/tencent_yfinance_after_ip_change_20261215.json](evidence/tencent_yfinance_after_ip_change_20261215.json)。

## 十一、GCP完整客户端直连测试

2026-12-15约05:43 UTC，在用户新建的GCP实例完成与腾讯一致的五项测试。SSH连接已验证；本机私钥仅用于连接，没有上传。测试在/tmp独立环境运行，Python3.13.11及yfinance、curl_cffi、requests、pandas、numpy版本与第十节一致。默认后端为curl_cffi.requests.session.Session，chrome浏览器模拟，清除全部代理环境变量，使用独立缓存；未使用AWS转发。

| 检查 | 返回结果 | 结论 |
|---|---|---|
| Invesco纳斯达克100ETF（QQQ）最近5日日线 | 5条，最新2026-12-14，收盘631.80 USD | 成功 |
| Invesco纳斯达克100ETF（QQQ）.info | trailingPE=23.729887，PB=1.7659193 | 成功，PE有效非空 |
| Vanguard标普500ETF（VOO）最近5日日线 | 5条，最新2026-12-14，收盘641.02 USD | 成功 |
| Vanguard标普500ETF（VOO）.info | trailingPE=21.655447，PB未返回 | 成功，PE有效非空 |
| SAP美国ADR（SAP）.info | 价格196.05 USD，trailingPE=24.414696，forwardPE=20.691925，ROE=0.18178 | 成功 |

记录的15个HTTP响应中，14个为200，首次会话初始化为404，客户端随后正常取得crumb及行情，未出现429。这里的“成功”指完整客户端取得价格历史及所需PE，不能推断所有可选财务字段齐全或供应商估值口径准确。VOO的PB缺失保持缺失；上述估值数值是接口原值，不直接视作投资分析结论。

本次证据支持GCP当前出口可以运行完整yfinance客户端，与腾讯两次五项均失败的结果有明确差异。优先将GCP作为FamilyFund迁移候选，暂不需要为这条路径部署额外代理。一次低频测试不能保证长期不被限流；正式切换仍需核验完整日常依赖、资源、历史状态、COS访问及调度，且保持单写方。此次没有启动生产Worker、推送或cron，也没有修改正式数据。

核心测试证据：[evidence/gcp_yfinance_test_20261215.json](evidence/gcp_yfinance_test_20261215.json)。

### 实际依赖补测与SAP.DE空值核验

约05:46 UTC完成15项补测，14项取得有效返回；一项SAP.DE历史的末行价格为空。补测使用新的独立缓存及同一套依赖版本，检查间隔4秒。已捕获的36个响应中35个为200、首次会话初始化为404，没有429。

| 范围 | 返回结果 |
|---|---|
| 标普500（^GSPC）、纳斯达克100（^NDX） | 各251条一年日线，最新2026-12-14，末行价格有效 |
| 黄金期货（GC=F） | 252条一年日线，最新2026-12-15，末行价格有效 |
| VIX（^VIX）、美国10年国债收益率（^TNX）、VXN（^VXN） | 一年日线正常，最新2026-12-14，末行价格有效 |
| 腾讯控股（0700.HK）、Vanguard美国全市场ETF（VTI）、Xtrackers沪深300ETF（ASHR）、iShares MSCI中国ETF（MCHI） | .info均正常返回价格和正数trailingPE；ETF其余可选财务字段部分缺失 |
| 道指ETF（513400.SS）、纳指ETF（513390.SS）、标普ETF（513650.SS） | 场内价格历史正常，最新2026-12-15 |
| 美元兑人民币（USDCNY=X） | 历史正常，最新2026-12-15 |
| SAP法兰克福（SAP.DE）历史 | 请求HTTP200，有5行，但2026-12-14的Close为NaN，不能当有效价格 |

截至本轮，AWS每日Yahoo依赖的指数、黄金、VIX、国债收益率、两只ETF的PE及七个基本面标的均取得客户端数据；这不等于所有11个财务字段齐全，也未运行完整daily_push业务、国内数据源或推送。12月15日盘中行情可能尚未收盘，历史末行日期不能自动当作最终收盘确认。

针对SAP.DE，约05:47 UTC将本地market_monitor._fetch_yfinance函数原文放入临时环境，分别用5d及1mo验证项目实际yf.download(auto_adjust=True)调用。两者均保留12月14日空价格，扩大历史范围没有补齐；最近有效收盘为12月11日183.119995 EUR。随后SAP.DE.info返回价格184.02 EUR及报价时间。这说明当前问题表现为历史末行缺失，与腾讯的整条HTTP429失败不同，不能简单用最近有效旧价冒充12月14日行情。

现有price_fetcher._fetch_sap_with_fx取series.iloc[-1]，仅检查序列为空，可能将NaN标为ok；应在后续处理时校验有限正数并保留真实报价日期，必要时采用同市场的.info报价备用及其时间，失败则明确提示。不能直接用美元ADR价格覆盖欧元持仓。本次仅记录问题，没有改业务代码或持仓。该后续检查的yf.download会替换客户端会话，原观察器未捕获HTTP轨迹，空轨迹不能解释为未联网或全部HTTP200。

补测证据：[evidence/gcp_yfinance_extended_20261215.json](evidence/gcp_yfinance_extended_20261215.json)；SAP核验证据：[evidence/gcp_yfinance_sap_followup_20261215.json](evidence/gcp_yfinance_sap_followup_20261215.json)。证据JSON将原始NaN序列化为null，并保留invalid_price状态。

## 十二、GCP迁移实施与验收（2026-12-15）

### 现行部署

用户确认采用GCP，弃用腾讯计算节点方案。GCP为Debian 13、2个逻辑CPU、约965MiB内存，准备前磁盘可用6.77GiB。新增1GiB Swap并写入fstab，保留GCP系统Python；两个应用使用独立持久化Python3.13.11及venv，运行时位于/opt/familyfund-runtime，不依赖/tmp测试解释器。

| 任务 | GCP执行方式 | 调度／状态 |
|---|---|---|
| FlightRMS Worker | flightrms.service，后台运行账户及原工作目录 | active/running，enabled，300秒轮询 |
| FlightRMS周报 | 原weekly包装脚本＋用户cron | 周日00:30 UTC＝周日北京时间08:30 |
| FlightRMS月报 | monthly包装脚本＋用户cron | 每日00:30 UTC，仅月末执行 |
| FamilyFund市场采集及推送 | 原daily_push.py＋用户cron | 周一至周五00:30 UTC＝北京时间08:30，脚本检查交易日 |

GCP保持UTC时区，直接保留AWS调度；不采用原腾讯草案的本地时区转换。月末包装脚本改用GNU date判断最后一天，消除对cal的依赖。COS bucket、region、路径前缀和既有通知配置未改；计算节点迁移不意味着迁移COS存储。

FamilyFund保留源生产基准8c30d5680d32，FlightRMS保留9a7411583c37及19项未提交修改。分别复现源21／42个生产包，另为FamilyFund安装pytest以运行相关测试。没有用本机最新Dashboard版本替换源机业务。

### 状态与两处继承问题

完整恢复代码、数据、日志、环境文件、启动／报表包装脚本及logrotate配置，211个文件内容和Git工作区与源基准一致。切换时停用AWS三项业务cron和FlightRMS服务，确认无业务进程，再复制最终状态、核对211个文件并启动GCP。最终AWS服务inactive/disabled，业务cron为0；GCP服务active/enabled，业务进程1个，业务cron3项，NRestarts=0，近期日志无ERROR或Traceback。

迁移检查发现并修正两处AWS已存在的问题：

- 生产旧版QVIX直接读取末行，接口末尾NaN进入市场缓存。仅修改_fetch_qvix，过滤非有限／非正数，沿用原float返回接口；新增3个回归用例。本机新版模块已有更完整的日期处理，本次不将新版整模块替换到生产。生产补丁见[evidence/gcp_familyfund_hotfix_20261215.patch](evidence/gcp_familyfund_hotfix_20261215.patch)。
- booking_curve_log.csv保留6列表头，却追加了1600行7列记录，导致月报把market读成snapshot_date。统一为7列，原96行旧记录market留空，保留全部1696行且删除0行；逐行验证两个日期字段。原文独立备份，先在隔离目录验证再修复目标状态，不改写源AWS历史。

两次源归档和原运行配置已持久保存于GCP的root受限备份目录；文件模式0600、目录0700，并核验摘要。本机亦保留受限备份。环境文件和凭证仅在受限目录及加密连接内处理，不写入Git。

### 功能验证

相关测试为FlightRMS20项、FamilyFund原114项全部通过，另有3个QVIX回归用例通过；未运行完整测试套件。市场温度计隔离实测取得A股／美股／黄金、PE及利率数据；修复后QVIX有效值20.46，摘要正常渲染。切换后再次运行正式daily_push入口，发送函数替换为预览，退出码0，10个核心字段均为有限正数，555字符摘要正常，未使用过期缓存。该次检查不发送消息。

基本面历史完整保留：腾讯控股150行、SAP153行，VOO／QQQ／VTI／ASHR／MCHI各141行，最新均为2026-12-15。当天重跑幂等跳过已有记录，不以重新采集替代旧历史。波动率旧历史不删除；此前已有NaN的历史记录未追溯重写，后续有效采集由修复后的入口继续追加。

航空实测通过COS认证读取，23个输入日期，最新2026-11-19。隔离目录从真实输入生成控舱建议、订座快照、周报及月报4个Excel，并打开核对工作表及行数；该次验证不上传文件、不发送通知、不修改正式快照或曲线日志。服务启动仍按原生产行为轮询和处理后续新输入。

本机.zshrc已新增gcp直连alias，ff-pull改为从GCP读取三份JSON。语法检查和临时目录拉取均通过；此次拉取验证未覆盖本机iCloud文件。操作见[用户手册第8节](USER_MANUAL.md#8-gcp-数据拉取)。

即时检查已完成；下一次真实定时调度仍需自然到点后观察。按用户追加要求，全部迁移检查完成后从GCP额外触发一次真实企业微信市场推送：仅1次请求，HTTP200、errcode=0，555字符，企业微信确认成功。该动作与上述不发送的工程验证分开；回执见[evidence/gcp_wecom_delivery_20261215.json](evidence/gcp_wecom_delivery_20261215.json)。完整脱敏验收数据见[evidence/gcp_migration_20261215.json](evidence/gcp_migration_20261215.json)。

## 十三、首次每日cron启动失败及修复（2026-12-16）

北京时间08:30任务按时触发，但原cron命令包含source，GCP的/bin/sh实际为dash，邮件记录“/bin/sh: 1: source: not found”。Python采集入口未启动，当日push.log无启动或成功记录。迁移时的Python入口测试绕过了cron的shell环境，未覆盖此差异，这是迁移验证遗漏。

新增scripts/run_daily_push.sh，使用POSIX的`.`载入环境、set -a导出变量、切换仓库目录并执行timeout 660。日志重定向放在环境加载之前，启动错误也进入push.log。仅替换每日市场cron，航空周／月报两条保留。现行任务为：

```cron
30 0 * * 1-5 /bin/sh /home/ec2-user/familyfund/scripts/run_daily_push.sh
```

3个回归用例覆盖未export的环境变量和带空格路径、Python失败退出码，以及环境文件缺失日志。本机和GCP均通过。使用ec2-user、实际/bin/sh和cron最小环境运行同一新命令完成补发；2026-12-16 03:18:58 UTC（北京时间11:18:58）企业微信确认HTTP200、errcode=0，仅1次发送请求，采集未降级旧缓存。基本面当日新增7条且错误0，波动率快照正常更新。证据见[evidence/gcp_cron_repair_20261216.json](evidence/gcp_cron_repair_20261216.json)。

## 十四、按用户要求停用FlightRMS（2026-12-23）

2026-12-23 03:35 UTC完成停用并实机核验。停止并禁用flightrms.service，状态为inactive／dead、disabled、MainPID=0；没有残留航空进程。用户cron中两条航空周报／月报命令已加停用注释，保留原命令以便恢复，不再自动生成航空报告。

市场温度计独立任务保留：工作日00:30 UTC，即北京时间08:30。停用前后该任务原文SHA-256一致；逐字核对其余cron内容，实际修改仅为两条航空任务的注释。cron服务保持active，业务定时任务从三条变为一条。此次未额外触发市场推送。

停用前将实际systemd配置与原用户crontab备份到GCP的root受限目录，目录0700、文件0600。FlightRMS代码、输入、输出、历史快照和COS数据保留。后续恢复航空服务须另获用户指令，不因常规市场温度计维护或部署自动重新启用。
