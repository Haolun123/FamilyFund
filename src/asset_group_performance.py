"""Economic asset groups, using saved values and the existing unit-NAV engine."""
from dataclasses import dataclass

import pandas as pd

from nav_engine import _run_nav_calculation


GROUP_LABELS = {'Equity': '权益', 'Fixed_Income': '固收', 'Gold': '黄金',
                'Cash': '现金', 'Other': '其他'}
GROUP_MAP = {cls: 'Equity' for cls in [
    'Company_Stock', 'Individual_Stock', 'Smart_Beta', 'US_Blend_Fund',
    'US_Growth_Fund', 'CN_Index_Fund', 'ETF_Stock', 'Stock']}
GROUP_MAP.update({cls: cls for cls in ['Fixed_Income', 'Gold', 'Cash']})
SUMMARY_COLUMNS = ['Group', 'Start_Date', 'Total_Value', 'Allocation(%)', 'NAV',
                   'Cumulative_Return(%)', 'Annualized_Return(%)', 'Period_Return(%)', 'Profit_Loss']


@dataclass
class AssetGroupPerformance:
    summary: pd.DataFrame
    navs: dict
    date: str | None


def compute_asset_group_performance(raw_df):
    """Aggregate market values and NCF before NAV; cash has no return series."""
    if raw_df is None or raw_df.empty:
        return AssetGroupPerformance(pd.DataFrame(columns=SUMMARY_COLUMNS), {}, None)
    required = {'Date', 'Asset_Class', 'Total_Value', 'Net_Cash_Flow'}
    if not required.issubset(raw_df.columns):
        raise ValueError('大类收益统计缺少日期、资产类别、市值或资金流字段')
    frame = raw_df[list(required)].copy()
    frame['Date'] = pd.to_datetime(frame['Date']).dt.strftime('%Y-%m-%d')
    if frame.Date.isna().any():
        raise ValueError('大类收益统计缺少有效快照日期')
    for col in ['Total_Value', 'Net_Cash_Flow']:
        frame[col] = pd.to_numeric(frame[col], errors='raise')
        if frame[col].isna().any() or not frame[col].map(lambda v: float('-inf') < v < float('inf')).all():
            raise ValueError('大类收益统计的市值或资金流无效')
    frame['Group'] = frame.Asset_Class.map(GROUP_MAP).fillna('Other')
    dates = sorted(frame.Date.unique())
    latest_date = dates[-1]
    current = frame[frame.Date == latest_date].groupby('Group').Total_Value.sum()
    total = float(current.sum())
    groups = ['Equity', 'Fixed_Income', 'Gold', 'Cash']
    if (frame.Group == 'Other').any():
        groups.append('Other')
    rows, navs = [], {}
    for group in groups:
        value = float(current.get(group, 0.0))
        row = dict(Group=group, Start_Date=None, Total_Value=value,
            **{'Allocation(%)': value / total * 100 if total else 0.0, 'NAV': None,
               'Cumulative_Return(%)': None, 'Annualized_Return(%)': None,
               'Period_Return(%)': None, 'Profit_Loss': None})
        if group != 'Cash':
            source = frame[frame.Group == group]
            daily = source.groupby('Date')[['Total_Value', 'Net_Cash_Flow']].sum().reindex(dates, fill_value=0)
            observed = daily[(daily.Total_Value != 0) | (daily.Net_Cash_Flow != 0)]
            if not observed.empty:
                start = observed.index[0]
                daily = daily.loc[start:]
                nav = pd.DataFrame(_run_nav_calculation(daily.index.tolist(),
                    daily.Total_Value.tolist(), daily.Net_Cash_Flow.tolist(), carry_nav_on_empty=True))
                nav['Asset_Class'] = group
                navs[group] = nav
                last = nav.iloc[-1]
                row.update(Start_Date=start, NAV=float(last.NAV),
                    Profit_Loss=value - float(source.Net_Cash_Flow.sum()))
                row['Cumulative_Return(%)'] = float(last['Cumulative_Return(%)'])
                row['Annualized_Return(%)'] = last['Annualized_Return(%)']
                if len(nav) > 1 and nav.iloc[-2].NAV > 0:
                    row['Period_Return(%)'] = (float(last.NAV) / float(nav.iloc[-2].NAV) - 1) * 100
        rows.append(row)
    return AssetGroupPerformance(pd.DataFrame(rows, columns=SUMMARY_COLUMNS), navs, latest_date)


def format_asset_group_summary(performance):
    """Shared human-facing percent and CNY units for web and Markdown tables."""
    rows = []
    def number(value, pattern):
        return pattern.format(value) if pd.notna(value) else '—'
    for _, row in performance.summary.iterrows():
        rows.append({'大类': GROUP_LABELS[row.Group], '起始日期': row.Start_Date if pd.notna(row.Start_Date) else '—',
            '市值': number(row.Total_Value, '¥{:,.0f}'), '占比': number(row['Allocation(%)'], '{:.1f}%'),
            '净值': number(row.NAV, '{:.4f}'),
            '累计收益率(TWR)': number(row['Cumulative_Return(%)'], '{:+.2f}%'),
            '年化折算(TWR)': number(row['Annualized_Return(%)'], '{:+.2f}%'),
            '本期收益率(TWR)': number(row['Period_Return(%)'], '{:+.2f}%'),
            '累计盈亏': number(row.Profit_Loss, '¥{:+,.0f}')})
    return pd.DataFrame(rows)
