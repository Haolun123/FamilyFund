# Yahoo数据依赖清单

核验日期：2026-12-15。依据本地src/scripts/dashboard代码、现有映射及AWS生产代码。仅盘点，不修改采集或持仓。Yahoo既包括yfinance，也包括直接访问Yahoo chart接口。

## 一、AWS每日任务实际依赖

生产任务为scripts/daily_push.py，调用market_monitor和fundamentals。源FamilyFund代码提交8c30d5680d32，本地代码有后续变化。

| 数据 | Yahoo符号／字段 | 使用方式 |
|---|---|---|
| 标普500日线 | ^GSPC／Close | 当前价格、MA60、MA200、乖离率等由本地计算 |
| 纳斯达克100日线 | ^NDX／Close | 当前价格、均线、乖离率 |
| 黄金期货日线 | GC=F／Close | 美元／盎司价格、均线及黄金矩阵 |
| VIX | ^VIX／Close | 标普等矩阵的恐慌指标 |
| 美国10年期国债收益率 | ^TNX／Close | 展示宏观利率，不直接进入主要矩阵 |
| 标普500PE代理 | VOO／trailingPE | 作为pe_sp500输入 |
| 纳指100PE代理 | QQQ／trailingPE | 作为pe_ndx100输入 |
| VXN备用读取 | ^VXN／Close | 主来源为CBOE，Yahoo仅在相应失败路径使用 |

MA、乖离率、百分位及投资倍数不是Yahoo直接给出的全部结果；它提供行情／估值原值，程序计算派生指标。

### 每日基本面历史

AWS实际历史有7个symbol：

| 标的 | Yahoo代码 |
|---|---|
| 腾讯控股 | 0700.HK |
| SAP美国ADR | SAP |
| Vanguard标普500ETF | VOO |
| Invesco纳斯达克100ETF | QQQ |
| Vanguard美国全市场ETF | VTI |
| Xtrackers沪深300ETF | ASHR |
| iShares MSCI中国ETF | MCHI |

采集字段共11个数值项：当前价currentPrice、TTM PE trailingPE、预测PE forwardPE、PB priceToBook、ROE returnOnEquity、股息率dividendYield、历史EPS trailingEps、预测EPS forwardEps、收入增速revenueGrowth、盈利增速earningsGrowth、市值marketCap。不是每个标的都返回所有字段；缺失应保持缺失，不能填成有效0。

AWS没有显式yf_symbols.json，使用代码默认映射＋watch_symbols.json。不能把本地映射中的所有公司当作AWS正在每日采集的公司。

## 二、本地Dashboard及按需工具

| 功能 | 仍走Yahoo的数据 | 代码 |
|---|---|---|
| 持仓价格刷新 | 港股HK前缀／.HK报价；A股.SS/.SZ报价及映射到Yahoo的6位代码 | src/price_fetcher.py |
| 指定场内ETF价格 | 道指513400.SS、纳指513390.SS、标普513650.SS；映射配置中的其他场内ETF也可路由至Yahoo | src/price_fetcher.py |
| SAP价格刷新 | SAP.DE法兰克福欧元价格；SAP页还直接请求Yahoo chart | src/price_fetcher.py、src/fx_service.py |
| 黄金持仓估值 | GC=F美元价格，再用汇率换算人民币／克 | src/price_fetcher.py |
| 个股基本面面板及研究访问 | yf_symbols/ticker_map指定股票的当前价、PE/PB、ROE、股息率、EPS、增速、市值 | src/fundamentals.py |
| AH溢价 | ah_config中A股与H股的last_price | src/ah_monitor.py |
| 港股位置／历史分位 | 当前PE/PB、5年价格、52周高低、价格分位 | src/position_percentile.py |
| 515450走势 | 南方标普中国A股红利低波50ETF的周频价格 | dashboard/app.py |
| 基准对比 | ^GSPC、^NDX、GC=F历史行情，及USDCNY=X历史汇率 | src/benchmark.py |
| 定投回测 | 标普／纳指／黄金历史价格，^VIX历史；^VXN为CBOE失败路径的后备 | src/backtest.py |
| 组合压力测试 | ^GSPC、^NDX、SAP.DE、GC=F及USDCNY=X历史序列 | src/portfolio_stress_test.py |
| 本地新增布伦特展示 | BZ=F价格 | src/market_monitor.py；AWS当前生产版本未包含brent |

持仓价格刷新按Code及映射路由，不只针对“美股”类别。当前映射示例包括红利低波512890.SS、成都银行601838.SS、万华化学600309.SS、腾讯0700.HK、泡泡玛特9992.HK、SAP基本面SAP。配置保留某symbol不等于当前持仓，也可能引发按配置读取。

AH当前配置包括中国海洋石油、招商银行、中芯国际、重庆银行的A/H价格对，均使用Yahoo报价。港股位置分析的eniu旧参考是另一个来源，不是当前Yahoo PE/PB或5年价格的等价备用。

## 三、不要误归入Yahoo的数据

- 当前EUR/CNY、HKD/CNY、USD/CNY换汇主要走Frankfurter；但基准和压力测试中的USDCNY=X历史序列仍来自Yahoo。
- 国内场外基金净值主要走天天基金／东方财富，不因基金投资美股就变成Yahoo报价。
- 沪深300、中证A500日线、国内指数PE和QVIX主要走AKShare。
- VXN主源是CBOE，红利指数分析已接理杏仁。
- 回测中的标普历史PE采用Shiller数据，不是全部从Yahoo取历史PE。

## 四、与迁移的关系

优先替换第一节中的生产依赖：每日市场数据＋7个symbol的基本面。第二节主要由本地Dashboard或按需计算触发，是否改成统一来源可另行讨论，不必误认为全部都是AWS后台常驻任务。

已经验证的替代能力和权限边界见DESIGN_CLOUD_WORKLOAD_MIGRATION.md。东方财富可以在腾讯获取VOO／QQQ日线，但不能据此认为它也有有效ETF PE。尚未替换本项目任何Yahoo调用。

2026-12-15补充目标验证：GCP直连完整yfinance客户端取得本节所需指数、黄金、VIX、国债及七个基本面标的数据，VOO／QQQ的PE有效非空。三只场内ETF与USDCNY历史也返回有效末行价格。SAP.DE历史末行为空，但.info可取到欧元报价；需保留其价格日期并处理空值，不能将HTTP200当作价格有效。详细结果和证据见迁移文档第十一节。腾讯两次直连失败的原证据保留；本次未切换生产任务。
