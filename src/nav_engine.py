import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import os
import sys
import fcntl
import json

matplotlib.rcParams['font.sans-serif'] = ['Arial Unicode MS', 'SimHei', 'PingFang SC']
matplotlib.rcParams['axes.unicode_minus'] = False

# --- 配置路径 ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_INPUT = os.path.join(BASE_DIR, 'data', 'portfolio.csv')
OUTPUT_FUND_NAV = os.path.join(BASE_DIR, 'data', 'output_fund_nav.csv')
OUTPUT_CLASS_NAV = os.path.join(BASE_DIR, 'data', 'output_class_nav.csv')
OUTPUT_ALLOCATION = os.path.join(BASE_DIR, 'data', 'output_allocation.csv')
OUTPUT_FUND_CHART = os.path.join(BASE_DIR, 'output', 'fund_nav_trend.png')
OUTPUT_CLASS_CHART = os.path.join(BASE_DIR, 'output', 'class_nav_trend.png')
OUTPUT_PIE_CHART = os.path.join(BASE_DIR, 'output', 'asset_allocation.png')

VALID_ASSET_CLASSES = {
    'US_Blend_Fund', 'US_Growth_Fund', 'CN_Index_Fund',
    'Smart_Beta', 'Individual_Stock',
    'Fixed_Income', 'Gold', 'Company_Stock', 'Cash',
}

CLASS_DISPLAY_NAMES = {
    'US_Blend_Fund':    '美股宽基基金',
    'US_Growth_Fund':   '美股成长基金',
    'CN_Index_Fund':    'A股指数基金',
    'Smart_Beta':       'Smart Beta',
    'Individual_Stock': '个股',
    'Fixed_Income':     '固定收益',
    'Gold':             '黄金',
    'Company_Stock':    '公司股票',
    'Cash':             '现金',
}

REQUIRED_COLUMNS = [
    'Date', 'Asset_Class', 'Platform', 'Name', 'Currency',
    'Exchange_Rate', 'Shares', 'Current_Price', 'Total_Value', 'Net_Cash_Flow',
]


# ============================================================
# Data Loading & Validation
# ============================================================

def load_portfolio(csv_path=None):
    """读取 portfolio.csv 并返回 DataFrame。"""
    if csv_path is None:
        csv_path = DEFAULT_INPUT

    if not os.path.exists(csv_path):
        print(f"错误: 找不到输入文件 {csv_path}")
        return None

    df = pd.read_csv(csv_path, dtype={'Code': str})
    df['Date'] = pd.to_datetime(df['Date']).dt.strftime('%Y-%m-%d')
    df['Code'] = df['Code'].fillna('')
    df['Exchange_Rate'] = df['Exchange_Rate'].fillna(1.0)
    return df


def validate_portfolio(df):
    """校验 portfolio DataFrame，返回 (errors, warnings) 列表。"""
    errors = []
    warnings = []

    # Check required columns
    missing = set(REQUIRED_COLUMNS) - set(df.columns)
    if missing:
        errors.append(f"缺少必需列: {missing}")
        return errors, warnings

    # Check Asset_Class values
    invalid_classes = set(df['Asset_Class'].unique()) - VALID_ASSET_CLASSES
    if invalid_classes:
        errors.append(f"无效的 Asset_Class 值: {invalid_classes}")

    # Check Exchange_Rate > 0
    bad_rates = df[df['Exchange_Rate'] <= 0]
    if len(bad_rates) > 0:
        for _, row in bad_rates.iterrows():
            errors.append(f"Exchange_Rate 必须 > 0: {row['Name']} ({row['Exchange_Rate']})")

    # Check dates are sorted
    dates = df['Date'].unique().tolist()
    if dates != sorted(dates):
        errors.append("日期未按升序排列")

    # Check Day 0 constraint: NCF == TV for each holding on the first date
    first_date = dates[0] if dates else None
    if first_date:
        day0 = df[df['Date'] == first_date]
        for _, row in day0.iterrows():
            tv = float(row['Total_Value'])
            ncf = float(row['Net_Cash_Flow'])
            if abs(tv - ncf) > 0.01:
                warnings.append(
                    f"建仓日 {row['Name']}: Total_Value({tv}) != Net_Cash_Flow({ncf})"
                )

    return errors, warnings


# ============================================================
# Core NAV Algorithm (reusable at any aggregation level)
# ============================================================

def _run_nav_calculation(dates, total_values, net_cash_flows, *, carry_nav_on_empty=False):
    """核心净值核算算法。

    Args:
        dates: 日期列表
        total_values: 每期总市值列表
        net_cash_flows: 每期净现金流列表
        carry_nav_on_empty: 大类清仓后保持净值连续；默认保留原有基金／小类行为

    Returns:
        list[dict]: 每期的 NAV 核算快照，含年化收益率和最大回撤
    """
    import datetime

    current_shares = 0.0
    records = []
    start_date = pd.to_datetime(dates[0])

    for i, (date, tv, ncf) in enumerate(zip(dates, total_values, net_cash_flows)):
        if i == 0:
            nav = 1.0
            current_shares = tv / nav if tv != 0 else 0.0
            cumulative_return = 0.0
        else:
            value_before_cf = tv - ncf
            if carry_nav_on_empty and abs(current_shares) < 1e-9:
                current_shares = 0.0
            if current_shares == 0:
                if carry_nav_on_empty:
                    # Empty periods keep the closing NAV. New capital receives
                    # units at that NAV; entry fees/discounts affect its return.
                    if ncf > 0:
                        nav *= tv / ncf
                    cumulative_return = nav - 1.0
                else:
                    nav = 1.0
                    cumulative_return = 0.0
            else:
                nav = value_before_cf / current_shares
                cumulative_return = nav - 1.0

            if nav != 0:
                new_shares = ncf / nav
            else:
                new_shares = 0.0
            current_shares += new_shares
            if carry_nav_on_empty and tv == 0 and ncf < 0:
                # Full liquidation closes the virtual units exactly, avoiding
                # floating-point residue before an empty period or reentry.
                current_shares = 0.0

        # 年化收益率: (1 + cumulative_return)^(365/days) - 1
        days_elapsed = (pd.to_datetime(date) - start_date).days
        if days_elapsed >= 30 and (1 + cumulative_return) > 0:  # 至少30天且基数为正
            try:
                annualized_return = ((1 + cumulative_return) ** (365.0 / days_elapsed) - 1) * 100
                # 确保结果是实数
                if isinstance(annualized_return, complex):
                    annualized_return = None
            except (ValueError, OverflowError, ZeroDivisionError):
                annualized_return = None
        else:
            annualized_return = None

        records.append({
            'Date': date,
            'Total_Value': round(tv, 2),
            'Net_Cash_Flow': round(ncf, 2),
            'NAV': round(nav, 4),
            'Total_Shares': round(current_shares, 2),
            'Cumulative_Return(%)': round(cumulative_return * 100, 2),
            'Annualized_Return(%)': round(annualized_return, 2) if annualized_return is not None else None,
        })

    # 计算最大回撤: 在完整序列上回填到每行
    nav_series = [r['NAV'] for r in records]
    max_drawdowns = _compute_max_drawdown_series(nav_series)
    for r, mdd in zip(records, max_drawdowns):
        r['Max_Drawdown(%)'] = round(mdd * 100, 2)

    return records


def _compute_max_drawdown_series(nav_series):
    """计算截至每个时间点的最大回撤序列（从历史最高点的最大跌幅）。

    Returns:
        list[float]: 每期的最大回撤（负值，如 -0.15 表示回撤 15%）
    """
    result = []
    peak = nav_series[0]
    max_dd = 0.0
    for nav in nav_series:
        if nav > peak:
            peak = nav
        drawdown = (nav - peak) / peak if peak > 0 else 0.0
        if drawdown < max_dd:
            max_dd = drawdown
        result.append(max_dd)
    return result


# ============================================================
# Fund-Level NAV
# ============================================================

def compute_fund_nav(df):
    """汇总全部持仓，计算基金整体净值。

    整体 NCF 只取 Cash 行（外部入金/取出）。
    其他资产行的 NCF 是内部调仓记录（买入=正、卖出=负），
    对整体基金净影响为零（Cash 减少 = 其他资产增加），
    不应计入整体 NCF，否则会导致 NAV 失真。

    Company_Stock 行 NCF 例外:SAP ESPP/RSU 归属是"从家庭外部新入资金",
    不是内部调仓,应计入外部现金流(2026-05-30 修)。

    建仓日例外:第一天所有行的 NCF 都是本金(NCF == Total_Value 约束),
    全部计入外部现金流。
    """
    tv_agg = df.groupby('Date')['Total_Value'].sum().reset_index()

    # 外部现金流 =
    #   建仓日:所有行 NCF (本金)
    #   后续日:Cash 行 NCF (银行入金/取出) + Company_Stock 行 NCF (SAP 归属)
    #
    # 例外：若 portfolio 里完全没有 Cash 行（如纯定投子基金），
    # 则所有行的 NCF 均视为外部现金流（定投直接进投资标的，无 Cash 中转）。
    first_date = df['Date'].min()
    has_cash = (df['Asset_Class'] == 'Cash').any()
    if has_cash:
        cash_ncf = (
            df[
                (df['Date'] == first_date)
                | (df['Asset_Class'].isin(['Cash', 'Company_Stock']))
            ]
            .groupby('Date')['Net_Cash_Flow']
            .sum()
            .reset_index()
        )
    else:
        # 无 Cash 行：所有 NCF 都是外部入金（建仓日 + 每笔定投）
        cash_ncf = (
            df.groupby('Date')['Net_Cash_Flow']
            .sum()
            .reset_index()
        )

    agg = tv_agg.merge(cash_ncf, on='Date', how='left')
    agg['Net_Cash_Flow'] = agg['Net_Cash_Flow'].fillna(0.0)
    agg = agg.sort_values('Date')

    records = _run_nav_calculation(
        agg['Date'].tolist(),
        agg['Total_Value'].tolist(),
        agg['Net_Cash_Flow'].tolist(),
    )
    return pd.DataFrame(records)


# ============================================================
# Per-Class NAV
# ============================================================

def compute_class_nav(df):
    """按 Asset_Class 分组，分别计算每个类别的净值。

    Returns:
        dict: {Asset_Class: DataFrame}
    """
    result = {}
    for cls in sorted(df['Asset_Class'].unique()):
        cls_df = df[df['Asset_Class'] == cls]
        agg = cls_df.groupby('Date').agg(
            Total_Value=('Total_Value', 'sum'),
            Net_Cash_Flow=('Net_Cash_Flow', 'sum'),
        ).reset_index().sort_values('Date')

        records = _run_nav_calculation(
            agg['Date'].tolist(),
            agg['Total_Value'].tolist(),
            agg['Net_Cash_Flow'].tolist(),
        )
        result_df = pd.DataFrame(records)
        result_df['Asset_Class'] = cls
        result[cls] = result_df

    return result


# ============================================================
# Allocation Snapshot
# ============================================================

def compute_allocation(df, date=None):
    """计算指定日期的资产配置比例。默认取最新日期。"""
    if date is None:
        date = df['Date'].max()

    snapshot = df[df['Date'] == date]
    agg = snapshot.groupby('Asset_Class')['Total_Value'].sum().reset_index()
    grand_total = agg['Total_Value'].sum()
    agg['Allocation_Percent'] = (agg['Total_Value'] / grand_total).round(4) if grand_total else 0
    agg['Display_Name'] = agg['Asset_Class'].map(CLASS_DISPLAY_NAMES)
    agg['Date'] = date
    return agg.sort_values('Total_Value', ascending=False).reset_index(drop=True)


# ============================================================
# Cost Basis & P/L
# ============================================================

def compute_cost_basis(df, own_sap_csv=None, move_sap_csv=None):
    """计算每个持仓的成本基础和盈亏。

    Cost_Basis = 该资产所有历史 Net_Cash_Flow 之和
    P/L = 最新市值 - Cost_Basis

    For Company_Stock rows, if SAP CSV paths are provided,
    the cost basis is overridden with values from SAP transaction history.

    Returns:
        DataFrame with: Asset_Class, Platform, Name, Cost_Basis,
                       Market_Value, Profit_Loss, Profit_Loss_Rate
    """
    latest_date = df['Date'].max()
    latest = df[df['Date'] == latest_date]

    group_cols = ['Asset_Class', 'Platform', 'Name', 'Code']
    cost = df.groupby(group_cols)['Net_Cash_Flow'].sum().reset_index()
    cost.rename(columns={'Net_Cash_Flow': 'Cost_Basis'}, inplace=True)

    market = latest[group_cols + ['Total_Value']].copy()
    market.rename(columns={'Total_Value': 'Market_Value'}, inplace=True)

    result = pd.merge(market, cost, on=group_cols, how='left')
    result['Cost_Basis'] = result['Cost_Basis'].fillna(0)

    # Override Company_Stock cost basis with SAP transaction data
    if own_sap_csv or move_sap_csv:
        from sap_stock import compute_sap_cost_basis
        sap = compute_sap_cost_basis(own_sap_csv, move_sap_csv)
        for idx, row in result.iterrows():
            if row['Asset_Class'] == 'Company_Stock':
                name = str(row['Name']).lower()
                if 'own' in name and 'own_sap' in sap:
                    result.at[idx, 'Cost_Basis'] = sap['own_sap']['total_cost']
                elif 'move' in name and 'move_sap' in sap:
                    result.at[idx, 'Cost_Basis'] = sap['move_sap']['total_cost']

    result['Profit_Loss'] = result['Market_Value'] - result['Cost_Basis']
    result['Profit_Loss_Rate'] = result.apply(
        lambda r: round(r['Profit_Loss'] / r['Cost_Basis'] * 100, 2)
        if r['Cost_Basis'] > 0 else None, axis=1
    )
    return result.sort_values('Market_Value', ascending=False).reset_index(drop=True)


# ============================================================
# XIRR — Money-Weighted Return
# ============================================================

def compute_xirr(df):
    """计算基金整体的 XIRR（资金加权年化收益率）。

    现金流定义：
    - 只使用 Cash 行的 NCF 作为外部资金流入/流出
      （其他资产行的 NCF 是内部调仓记录，对整体基金净影响为零）
    - 最新期总市值作为终值（以负号表示"取回"）

    Returns:
        float | None: 年化收益率（如 0.12 表示 12%），无法求解时返回 None
    """
    from scipy.optimize import brentq

    # 总市值按日期汇总
    tv_agg = df.groupby('Date')['Total_Value'].sum().reset_index()

    # 外部现金流 = 建仓日所有 NCF(本金)+ 后续日 Cash + Company_Stock NCF
    # 2026-05-30 修:之前只看 Cash 行,漏算 SAP 归属
    first_date = df['Date'].min()
    cash_ncf = (
        df[
            (df['Date'] == first_date)
            | (df['Asset_Class'].isin(['Cash', 'Company_Stock']))
        ]
        .groupby('Date')['Net_Cash_Flow']
        .sum()
        .reset_index()
    )

    agg = tv_agg.merge(cash_ncf, on='Date', how='left')
    agg['Net_Cash_Flow'] = agg['Net_Cash_Flow'].fillna(0.0)
    agg = agg.sort_values('Date')

    dates = pd.to_datetime(agg['Date']).tolist()
    cashflows = agg['Net_Cash_Flow'].tolist()

    # 数据不足30天不展示 XIRR
    days_elapsed = (dates[-1] - dates[0]).days
    if days_elapsed < 30:
        return None

    # 终值：最新期总市值，符号取负（代表"卖出收回"）
    cashflows[-1] -= agg['Total_Value'].iloc[-1]

    # 过滤掉全为零的情况
    if all(cf == 0 for cf in cashflows):
        return None

    t0 = dates[0]
    # 每笔现金流距起始日的年数
    years = [(d - t0).days / 365.0 for d in dates]

    def npv(rate):
        return sum(cf / (1 + rate) ** y for cf, y in zip(cashflows, years))

    try:
        xirr = brentq(npv, -0.999, 100.0, maxiter=1000)
        return round(xirr, 6)
    except (ValueError, RuntimeError):
        return None

def _load_risk_free_rate(data_dir: str | None = None) -> float:
    """无风险利率获取（优先级：市场缓存中国10Y国债 > fund_config.json手动值 > 默认1.5%）。

    优先从 market_cache.json 读取中国10Y国债收益率（实时），
    缓存不可用时 fallback 到 fund_config.json 的手动配置值。
    """
    import json
    if data_dir is None:
        data_dir = os.environ.get('FAMILYFUND_DATA', '')

    # 优先：market_cache.json 中的中国10Y国债收益率
    cache_path = os.path.join(data_dir, 'cache', 'market_cache.json')
    try:
        with open(cache_path, encoding='utf-8') as f:
            cache = json.load(f)
        cn_bond = cache.get('cn_treasury_10y', {})
        if cn_bond and cn_bond.get('price') is not None:
            return round(float(cn_bond['price']) / 100.0, 6)  # 百分比转小数
    except Exception:
        pass

    # Fallback：fund_config.json 手动值
    config_path = os.path.join(data_dir, 'config', 'fund_config.json')
    try:
        with open(config_path, encoding='utf-8') as f:
            cfg = json.load(f)
        return float(cfg.get('risk_free_rate', 0.015))
    except Exception:
        return 0.015  # 默认1.5%


# ============================================================
# Sharpe Ratio
# ============================================================

def compute_sharpe(fund_nav_df, risk_free_rate: float | None = None, data_dir: str | None = None) -> float | None:
    """计算基金的年化夏普比率。

    基于 NAV 序列的周期收益率：
      - 周期收益率 = (NAV_t / NAV_{t-1}) - 1
      - 年化收益率 = 最新 NAV 对应的 Annualized_Return(%) / 100
      - 年化波动率 = 周期收益率的标准差 × √n（n 为年化因子，按实际间隔推算）
      - 夏普比率 = (年化收益率 - risk_free_rate) / 年化波动率

    Args:
        fund_nav_df: compute_fund_nav() 返回的 DataFrame，需含 NAV 和 Date 列
        risk_free_rate: 无风险年化利率。None 时从 fund_config.json 读取（默认 1.5%）
        data_dir: $FAMILYFUND_DATA 路径，用于读取 fund_config.json

    Returns:
        float: 夏普比率（保留两位小数），数据不足 4 个周期或波动率为 0 时返回 None
    """
    if fund_nav_df is None or len(fund_nav_df) < 4:
        return None

    if risk_free_rate is None:
        risk_free_rate = _load_risk_free_rate(data_dir)

    nav = fund_nav_df['NAV'].astype(float).tolist()
    dates = pd.to_datetime(fund_nav_df['Date']).tolist()

    # 周期收益率
    period_returns = [(nav[i] / nav[i - 1]) - 1 for i in range(1, len(nav))]

    if len(period_returns) < 3:
        return None

    # 推算年化因子：用平均周期天数折算到年（52周=年，实际天数更准）
    total_days = (dates[-1] - dates[0]).days
    avg_days_per_period = total_days / len(period_returns)
    periods_per_year = 365.0 / avg_days_per_period if avg_days_per_period > 0 else 52.0

    import statistics
    vol_per_period = statistics.stdev(period_returns)
    if vol_per_period == 0:
        return None

    vol_annualized = vol_per_period * (periods_per_year ** 0.5)

    # 年化收益率取 NAV 序列计算值
    ann_col = fund_nav_df['Annualized_Return(%)'].iloc[-1]
    if ann_col is None or pd.isna(ann_col):
        return None
    ann_return = float(ann_col) / 100.0

    sharpe = (ann_return - risk_free_rate) / vol_annualized
    return round(sharpe, 2)


# ============================================================
# Calmar Ratio
# ============================================================

def compute_calmar(fund_nav_df) -> float | None:
    """计算基金的卡尔马比率（Calmar Ratio）。

    卡尔马比率 = 年化收益率 / abs(最大回撤)
    衡量每承受一单位最大回撤所获得的年化回报。

    Args:
        fund_nav_df: compute_fund_nav() 返回的 DataFrame，
                     需含 Annualized_Return(%) 和 Max_Drawdown(%) 列

    Returns:
        float: 卡尔马比率（保留两位小数）
        None: 数据不足一年、最大回撤为 0 时返回 None
    """
    if fund_nav_df is None or len(fund_nav_df) < 2:
        return None

    ann_col = fund_nav_df['Annualized_Return(%)'].iloc[-1]
    mdd_col = fund_nav_df['Max_Drawdown(%)'].iloc[-1]

    if ann_col is None or pd.isna(ann_col):
        return None
    if mdd_col is None or pd.isna(mdd_col) or mdd_col == 0:
        return None

    ann_return = float(ann_col) / 100.0
    max_drawdown = abs(float(mdd_col) / 100.0)

    return round(ann_return / max_drawdown, 2)


def compute_attribution(
    raw_df: pd.DataFrame,
    fund_nav_df: pd.DataFrame,
    class_nav_dict: dict,
    start_date: str,
    end_date: str,
) -> list[dict]:
    """各资产类别 TWR 收益归因。

    归因口径：类别NAV涨跌幅 × 期初权重（单期 Brinson 简化版）。
    与基金总览的 TWR 口径一致，各类别贡献率之和 ≈ 基金总NAV变化幅度。

    Returns:
        list of dicts，每条含：
          asset_class, display_name, nav_start, nav_end,
          nav_return_pct, weight_start, contribution_pct
        Cash 行：nav_return_pct=None, contribution_pct=None（不参与归因）
        按贡献率绝对值降序，Cash 置末尾。
    """
    # 期初各类别市值（含 Cash）
    start_tv = (
        raw_df[raw_df['Date'] == start_date]
        .groupby('Asset_Class')['Total_Value']
        .sum()
    )
    fund_tv_start = start_tv.drop(index='Cash', errors='ignore').sum()
    if fund_tv_start <= 0:
        return []

    rows = []
    cash_row = None

    for cls, display_name in CLASS_DISPLAY_NAMES.items():
        cls_df = class_nav_dict.get(cls)

        # Cash 特殊处理：单独列出，不参与归因计算
        if cls == 'Cash':
            weight = start_tv.get('Cash', 0.0) / (fund_tv_start + start_tv.get('Cash', 0.0))
            cash_row = {
                'asset_class': cls,
                'display_name': display_name,
                'nav_start': None,
                'nav_end': None,
                'nav_return_pct': None,
                'weight_start': round(weight * 100, 1),
                'contribution_pct': None,
            }
            continue

        if cls_df is None or cls_df.empty:
            continue

        # 取 start / end NAV
        start_rows = cls_df[cls_df['Date'] == start_date]
        end_rows   = cls_df[cls_df['Date'] == end_date]
        if start_rows.empty or end_rows.empty:
            continue

        nav_start = float(start_rows.iloc[-1]['NAV'])
        nav_end   = float(end_rows.iloc[-1]['NAV'])
        nav_return = (nav_end - nav_start) / nav_start if nav_start > 0 else 0.0

        # 期初权重（分母不含 Cash）
        cls_tv_start = start_tv.get(cls, 0.0)
        weight = cls_tv_start / fund_tv_start if fund_tv_start > 0 else 0.0

        contribution = nav_return * weight

        rows.append({
            'asset_class': cls,
            'display_name': display_name,
            'nav_start': round(nav_start, 4),
            'nav_end': round(nav_end, 4),
            'nav_return_pct': round(nav_return * 100, 2),
            'weight_start': round(weight * 100, 1),
            'contribution_pct': round(contribution * 100, 2),
        })

    # 按贡献率绝对值降序
    rows.sort(key=lambda r: abs(r['contribution_pct']), reverse=True)

    # Cash 置末尾
    if cash_row:
        rows.append(cash_row)

    return rows


_TARGET_ALLOC_DEFAULT = {
    'US_Blend_Fund':    0.20,
    'US_Growth_Fund':   0.10,
    'CN_Index_Fund':    0.15,
    'Smart_Beta':       0.05,
    'Individual_Stock': 0.10,
    'Gold':             0.15,
    'Fixed_Income':     0.10,
    'Company_Stock':    0.10,
    'Cash':             0.05,
}


def load_target_allocation(data_dir: str) -> dict:
    """从 iCloud 目录加载目标配置比例。文件不存在时返回默认值。"""
    path = os.path.join(data_dir, 'config', 'target_allocation.json')
    if not os.path.exists(path):
        return dict(_TARGET_ALLOC_DEFAULT)
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    data.pop('_updated', None)
    # 确保所有类别都有值，缺失的补默认
    result = dict(_TARGET_ALLOC_DEFAULT)
    result.update({k: v for k, v in data.items() if k in _TARGET_ALLOC_DEFAULT})
    return result


def save_target_allocation(data_dir: str, alloc: dict):
    """保存目标配置比例到 iCloud 目录。"""
    from datetime import date
    path = os.path.join(data_dir, 'config', 'target_allocation.json')
    payload = {k: alloc[k] for k in _TARGET_ALLOC_DEFAULT if k in alloc}
    payload['_updated'] = date.today().isoformat()
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _atomic_write_csv(df, csv_path):
    """Write DataFrame to CSV with file lock + atomic replace.

    Before writing, creates a timestamped backup in data/backups/.
    Keeps the 30 most recent backups; older ones are deleted automatically.
    """
    import shutil
    from datetime import datetime

    # --- backup ---
    if os.path.exists(csv_path):
        backup_dir = os.path.join(os.path.dirname(csv_path), 'backups')
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_name = os.path.splitext(os.path.basename(csv_path))[0]
        backup_path = os.path.join(backup_dir, f'{backup_name}_{ts}.csv')
        shutil.copy2(csv_path, backup_path)

        # Prune: keep only the 30 most recent backups for this file
        prefix = backup_name + '_'
        all_backups = sorted([
            f for f in os.listdir(backup_dir) if f.startswith(prefix) and f.endswith('.csv')
        ])
        for old in all_backups[:-30]:
            os.remove(os.path.join(backup_dir, old))

    # --- atomic write ---
    lock_path = csv_path + '.lock'
    with open(lock_path, 'w') as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            tmp_path = csv_path + '.tmp'
            df.to_csv(tmp_path, index=False)
            os.replace(tmp_path, csv_path)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def update_snapshot(csv_path, date, updates_df):
    """Replace all rows for a given date with updated rows."""
    full_df = pd.read_csv(csv_path)
    full_df['Date'] = pd.to_datetime(full_df['Date']).dt.strftime('%Y-%m-%d')
    full_df = full_df[full_df['Date'] != date]
    updates_df = updates_df.copy()
    updates_df['Date'] = date
    combined = pd.concat([full_df, updates_df], ignore_index=True)
    combined = combined.sort_values('Date').reset_index(drop=True)
    _atomic_write_csv(combined, csv_path)


def delete_snapshot(csv_path, date):
    """Delete all rows for a given date."""
    full_df = pd.read_csv(csv_path)
    full_df['Date'] = pd.to_datetime(full_df['Date']).dt.strftime('%Y-%m-%d')
    filtered = full_df[full_df['Date'] != date].reset_index(drop=True)
    _atomic_write_csv(filtered, csv_path)


# ============================================================
# Terminal Reports
# ============================================================

def generate_combined_report(fund_nav_df, class_nav_dict, allocation_df):
    """生成完整的终端报告。"""
    latest_fund = fund_nav_df.iloc[-1]

    print("\n" + "=" * 60)
    print(" 📊 家庭基金综合报告 (FamilyFund Unified Report)")
    print("=" * 60)

    # Fund-level summary
    print("\n── 基金整体 ──")
    print(f"  统计日期     : {latest_fund['Date']}")
    print(f"  基金总市值   : ¥ {latest_fund['Total_Value']:>14,.2f}")
    print(f"  当前总份额   : {latest_fund['Total_Shares']:>14,.2f} 份")
    print(f"  💰 单位净值  : {latest_fund['NAV']:.4f}")
    print(f"  📈 累计收益率: {latest_fund['Cumulative_Return(%)']:+.2f}%")

    # Per-class NAV summary
    print("\n── 分类净值 ──")
    print(f"  {'资产类别':<16s} {'净值':>8s} {'收益率':>10s} {'市值':>16s} {'占比':>8s}")
    print("  " + "-" * 58)

    for _, alloc_row in allocation_df.iterrows():
        cls = alloc_row['Asset_Class']
        if cls in class_nav_dict:
            cls_latest = class_nav_dict[cls].iloc[-1]
            nav = cls_latest['NAV']
            ret = cls_latest['Cumulative_Return(%)']
        else:
            nav = 1.0
            ret = 0.0
        display = CLASS_DISPLAY_NAMES.get(cls, cls)
        tv = alloc_row['Total_Value']
        alloc_pct = alloc_row['Allocation_Percent'] * 100
        print(f"  {display:<14s} {nav:>8.4f} {ret:>+9.2f}% ¥{tv:>14,.2f} {alloc_pct:>6.1f}%")

    print("\n" + "=" * 60 + "\n")


# ============================================================
# Charts
# ============================================================

def plot_fund_nav(fund_nav_df, output_path=None):
    """绘制基金整体净值走势图。"""
    if output_path is None:
        output_path = OUTPUT_FUND_CHART
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    df = fund_nav_df.copy()
    df['Date'] = pd.to_datetime(df['Date'])

    plt.figure(figsize=(10, 5), dpi=150)
    plt.plot(df['Date'], df['NAV'], marker='o', linestyle='-', color='#1f77b4',
             linewidth=2, markersize=5)
    plt.title('Family Fund NAV Trend', fontsize=14, fontweight='bold', pad=15)
    plt.xlabel('Date', fontsize=10)
    plt.ylabel('Net Asset Value (NAV)', fontsize=10)
    plt.grid(True, linestyle='--', alpha=0.6)
    plt.axhline(y=1.0, color='r', linestyle='-', linewidth=1, alpha=0.5)
    plt.xticks(rotation=45)
    plt.tight_layout()
    plt.savefig(output_path)
    plt.close()
    print(f"✅ 基金净值走势图: {output_path}")


def plot_class_nav(class_nav_dict, output_path=None):
    """绘制各资产类别净值走势对比图。"""
    if output_path is None:
        output_path = OUTPUT_CLASS_CHART
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    colors = ['#2196F3', '#4CAF50', '#FF9800', '#9C27B0', '#F44336', '#00BCD4', '#795548']

    plt.figure(figsize=(12, 6), dpi=150)
    for i, (cls, nav_df) in enumerate(sorted(class_nav_dict.items())):
        df = nav_df.copy()
        df['Date'] = pd.to_datetime(df['Date'])
        display = CLASS_DISPLAY_NAMES.get(cls, cls)
        color = colors[i % len(colors)]
        plt.plot(df['Date'], df['NAV'], marker='o', linestyle='-', color=color,
                 linewidth=1.5, markersize=4, label=display)

    plt.title('Asset Class NAV Comparison', fontsize=14, fontweight='bold', pad=15)
    plt.xlabel('Date', fontsize=10)
    plt.ylabel('NAV', fontsize=10)
    plt.grid(True, linestyle='--', alpha=0.6)
    plt.axhline(y=1.0, color='r', linestyle='-', linewidth=1, alpha=0.3)
    plt.legend(loc='best', fontsize=9)
    plt.xticks(rotation=45)
    plt.tight_layout()
    plt.savefig(output_path)
    plt.close()
    print(f"✅ 分类净值对比图: {output_path}")


def plot_allocation_pie(allocation_df, output_path=None):
    """生成资产配置饼图。"""
    if output_path is None:
        output_path = OUTPUT_PIE_CHART
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    data = allocation_df[allocation_df['Total_Value'] > 0].sort_values('Total_Value', ascending=False)
    labels = data['Display_Name'].tolist()
    values = data['Total_Value'].tolist()
    colors = ['#2196F3', '#4CAF50', '#FF9800', '#9C27B0', '#F44336', '#00BCD4', '#795548']

    fig, ax = plt.subplots(figsize=(10, 7), dpi=150)
    wedges, texts, autotexts = ax.pie(
        values, labels=labels,
        autopct=lambda pct: f'{pct:.1f}%\n¥{pct / 100 * sum(values):,.0f}',
        colors=colors[:len(data)], startangle=90, pctdistance=0.75,
        wedgeprops=dict(width=0.5, edgecolor='white', linewidth=2),
    )
    for t in texts:
        t.set_fontsize(10)
    for t in autotexts:
        t.set_fontsize(8)

    ax.set_title('Family Asset Allocation', fontsize=14, fontweight='bold', pad=20)
    centre = plt.Circle((0, 0), 0.5, fc='white')
    ax.add_artist(centre)
    ax.text(0, 0, f'¥{sum(values):,.0f}', ha='center', va='center', fontsize=12, fontweight='bold')

    plt.tight_layout()
    plt.savefig(output_path)
    plt.close()
    print(f"✅ 资产配置饼图: {output_path}")


# ============================================================
# CSV Export
# ============================================================

def export_results(fund_nav_df, class_nav_dict, allocation_df,
                   fund_path=None, class_path=None, alloc_path=None):
    """导出所有计算结果到 CSV。"""
    fund_path = fund_path or OUTPUT_FUND_NAV
    class_path = class_path or OUTPUT_CLASS_NAV
    alloc_path = alloc_path or OUTPUT_ALLOCATION

    for p in [fund_path, class_path, alloc_path]:
        os.makedirs(os.path.dirname(p), exist_ok=True)

    fund_nav_df.to_csv(fund_path, index=False)
    print(f"✅ 基金净值底稿: {fund_path}")

    class_frames = []
    for cls, nav_df in sorted(class_nav_dict.items()):
        class_frames.append(nav_df)
    if class_frames:
        all_class = pd.concat(class_frames, ignore_index=True)
        all_class.to_csv(class_path, index=False)
        print(f"✅ 分类净值底稿: {class_path}")

    allocation_df.to_csv(alloc_path, index=False)
    print(f"✅ 资产配置快照: {alloc_path}")


# ============================================================
# Main Entry Point
# ============================================================

def run(csv_path=None):
    """完整运行流程：加载 → 校验 → 计算 → 报告 → 图表 → 导出。"""
    df = load_portfolio(csv_path)
    if df is None:
        return None

    errors, warnings = validate_portfolio(df)
    if errors:
        print("\n❌ 数据校验失败:")
        for e in errors:
            print(f"   {e}")
        return None
    if warnings:
        print("\n⚠️  数据校验警告:")
        for w in warnings:
            print(f"   {w}")

    fund_nav_df = compute_fund_nav(df)
    class_nav_dict = compute_class_nav(df)
    allocation_df = compute_allocation(df)

    generate_combined_report(fund_nav_df, class_nav_dict, allocation_df)
    plot_fund_nav(fund_nav_df)
    plot_class_nav(class_nav_dict)
    plot_allocation_pie(allocation_df)
    export_results(fund_nav_df, class_nav_dict, allocation_df)

    return fund_nav_df, class_nav_dict, allocation_df


if __name__ == "__main__":
    input_path = sys.argv[1] if len(sys.argv) > 1 else None
    run(input_path)
