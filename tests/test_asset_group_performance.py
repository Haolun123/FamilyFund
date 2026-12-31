from pathlib import Path
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from asset_group_performance import compute_asset_group_performance, format_asset_group_summary, GROUP_MAP
from nav_engine import _run_nav_calculation


def frame(rows):
    return pd.DataFrame(rows, columns=['Date', 'Asset_Class', 'Total_Value', 'Net_Cash_Flow'])


def summary(result, group):
    return result.summary.set_index('Group').loc[group]


@pytest.mark.parametrize('asset_class', ['Company_Stock', 'Individual_Stock', 'Smart_Beta',
    'US_Blend_Fund', 'US_Growth_Fund', 'CN_Index_Fund', 'ETF_Stock', 'Stock'])
def test_equity_mapping_includes_company_stock_dividend_and_legacy_classes(asset_class):
    assert GROUP_MAP[asset_class] == 'Equity'


def test_aggregate_returns_are_value_weighted_not_average_of_asset_returns():
    raw = frame([('2026-12-18', 'US_Blend_Fund', 100, 100),
                 ('2026-12-18', 'Company_Stock', 900, 900),
                 ('2026-12-25', 'US_Blend_Fund', 110, 0),
                 ('2026-12-25', 'Company_Stock', 900, 0)])
    result = compute_asset_group_performance(raw)
    equity = summary(result, 'Equity')
    assert equity.NAV == 1.01
    assert equity['Cumulative_Return(%)'] == 1
    assert equity['Period_Return(%)'] == pytest.approx(1)
    assert equity.Profit_Loss == 10
    assert equity['Allocation(%)'] == 100
    display = format_asset_group_summary(result).set_index('大类')
    assert display.loc['权益', '累计收益率(TWR)'] == '+1.00%'


def test_internal_equity_rebalance_has_no_external_flow_or_return():
    raw = frame([('2026-12-18', 'Individual_Stock', 100, 100),
                 ('2026-12-25', 'Individual_Stock', 40, -60),
                 ('2026-12-25', 'US_Growth_Fund', 60, 60)])
    equity = summary(compute_asset_group_performance(raw), 'Equity')
    assert equity.NAV == 1 and equity['Cumulative_Return(%)'] == 0
    assert equity.Profit_Loss == 0


@pytest.mark.parametrize('stock_flow, expected_return, expected_profit', [(80, 2, 20), (100, 0, 0)])
def test_espp_discount_is_return_but_rsu_market_value_is_new_capital(stock_flow, expected_return, expected_profit):
    raw = frame([('2026-12-18', 'US_Blend_Fund', 1000, 1000),
                 ('2026-12-25', 'US_Blend_Fund', 1000, 0),
                 ('2026-12-25', 'Company_Stock', 100, stock_flow)])
    equity = summary(compute_asset_group_performance(raw), 'Equity')
    assert equity['Cumulative_Return(%)'] == expected_return
    assert equity.Profit_Loss == expected_profit


def test_new_purchases_do_not_become_profit_and_cash_has_no_return():
    raw = frame([('2026-12-18', 'US_Growth_Fund', 100, 100),
                 ('2026-12-18', 'Cash', 500, 500),
                 ('2026-12-25', 'US_Growth_Fund', 200, 100),
                 ('2026-12-25', 'Cash', 400, 0)])
    before = raw.copy(deep=True)
    result = compute_asset_group_performance(raw)
    assert summary(result, 'Equity')['Cumulative_Return(%)'] == 0
    cash = summary(result, 'Cash')
    assert cash.Total_Value == 400
    assert cash['Allocation(%)'] == pytest.approx(400 / 600 * 100)
    assert all(pd.isna(cash[key]) for key in ['NAV', 'Profit_Loss', 'Cumulative_Return(%)', 'Annualized_Return(%)', 'Period_Return(%)'])
    assert 'Cash' not in result.navs
    pd.testing.assert_frame_equal(raw, before)


def test_allocation_includes_cash_and_all_three_investment_groups():
    raw = frame([('2026-12-25', 'Individual_Stock', 100, 100),
                 ('2026-12-25', 'Fixed_Income', 200, 200),
                 ('2026-12-25', 'Gold', 50, 50),
                 ('2026-12-25', 'Cash', 150, 150)])
    result = compute_asset_group_performance(raw)
    assert result.summary['Allocation(%)'].sum() == pytest.approx(100)
    assert summary(result, 'Equity')['Allocation(%)'] == 20
    assert summary(result, 'Fixed_Income')['Allocation(%)'] == 40
    assert summary(result, 'Gold')['Allocation(%)'] == 10
    assert summary(result, 'Cash')['Allocation(%)'] == 30


def test_absent_groups_have_no_invented_zero_return():
    result = compute_asset_group_performance(frame([('2026-12-25', 'Cash', 100, 100)]))
    assert not result.navs
    for group in ['Equity', 'Fixed_Income', 'Gold']:
        row = summary(result, group)
        assert row.Total_Value == 0 and pd.isna(row.NAV)
        assert pd.isna(row['Cumulative_Return(%)'])
        assert pd.isna(row['Annualized_Return(%)'])
    assert format_asset_group_summary(result).set_index('大类').loc['权益', '累计收益率(TWR)'] == '—'


def test_category_starts_on_its_own_first_investment_date():
    raw = frame([('2026-12-18', 'Cash', 200, 200),
                 ('2026-12-25', 'Cash', 100, 0),
                 ('2026-12-25', 'Gold', 100, 100)])
    result = compute_asset_group_performance(raw)
    gold = summary(result, 'Gold')
    assert gold.Start_Date == '2026-12-25' and gold.NAV == 1
    assert pd.isna(gold['Period_Return(%)'])


@pytest.mark.parametrize('scale', [1, 1e9])
def test_liquidation_empty_period_and_reentry_keep_nav_and_realized_profit(scale):
    raw = frame([('2026-12-04', 'Individual_Stock', 100, 100),
                 ('2026-12-04', 'Cash', 1000, 1000),
                 ('2026-12-11', 'Individual_Stock', 0, -120),
                 ('2026-12-11', 'Cash', 1120, 0),
                 ('2026-12-18', 'Cash', 1120, 0),
                 ('2026-12-25', 'Stock', 110, 100),
                 ('2026-12-25', 'Cash', 1020, 0)])
    raw[['Total_Value', 'Net_Cash_Flow']] *= scale
    result = compute_asset_group_performance(raw)
    assert result.navs['Equity'].NAV.tolist() == [1, 1.2, 1.2, 1.32]
    assert summary(result, 'Equity').Profit_Loss == 30 * scale
    assert summary(result, 'Equity')['Cumulative_Return(%)'] == 32
    assert summary(result, 'Equity')['Period_Return(%)'] == pytest.approx(10)


def test_closed_group_stays_zero_value_without_losing_realized_return():
    raw = frame([('2026-12-11', 'Gold', 100, 100),
                 ('2026-12-18', 'Gold', 0, -120),
                 ('2026-12-25', 'Cash', 120, 0)])
    row = summary(compute_asset_group_performance(raw), 'Gold')
    assert row.Total_Value == 0 and row['Allocation(%)'] == 0
    assert row.NAV == 1.2 and row.Profit_Loss == 20
    assert row['Cumulative_Return(%)'] == 20


def test_nav_engine_original_callers_keep_default_empty_period_behavior():
    dates = ['2026-12-11', '2026-12-18', '2026-12-25']
    default = _run_nav_calculation(dates, [100, 0, 0], [100, -120, 0])
    grouped = _run_nav_calculation(dates, [100, 0, 0], [100, -120, 0], carry_nav_on_empty=True)
    assert default[-1]['NAV'] == 1
    assert grouped[-1]['NAV'] == 1.2


def test_unknown_class_is_included_in_total_instead_of_disappearing():
    result = compute_asset_group_performance(frame([('2026-12-25', 'Unknown', 100, 100),
                                                   ('2026-12-25', 'Cash', 100, 100)]))
    assert summary(result, 'Other').Total_Value == 100
    assert result.summary['Allocation(%)'].sum() == pytest.approx(100)
    assert summary(result, 'Cash')['Allocation(%)'] == 50


def test_empty_account_is_supported():
    result = compute_asset_group_performance(pd.DataFrame())
    assert result.summary.empty and not result.navs and result.date is None


def test_annualized_return_excludes_new_money_and_preserves_input():
    raw = frame([('2025-01-01', 'Fixed_Income', 100, 100),
                 ('2025-01-01', 'Cash', 200, 200),
                 ('2026-01-01', 'Fixed_Income', 253, 150),
                 ('2026-01-01', 'Cash', 50, 0)])
    before = raw.copy(deep=True)
    result = compute_asset_group_performance(raw)
    fixed_income = summary(result, 'Fixed_Income')
    assert fixed_income['Cumulative_Return(%)'] == 3
    assert fixed_income['Annualized_Return(%)'] == 3
    display = format_asset_group_summary(result).set_index('大类')
    assert display.loc['固收', '年化折算(TWR)'] == '+3.00%'
    assert display.loc['现金', '年化折算(TWR)'] == '—'
    assert display.loc['黄金', '年化折算(TWR)'] == '—'
    pd.testing.assert_frame_equal(raw, before)


def test_annualization_uses_the_groups_own_inception_date():
    raw = frame([('2026-01-01', 'Cash', 100, 100),
                 ('2026-03-01', 'Fixed_Income', 100, 100),
                 ('2026-04-01', 'Fixed_Income', 101, 0)])
    result = compute_asset_group_performance(raw)
    fixed_income = summary(result, 'Fixed_Income')
    assert fixed_income.Start_Date == '2026-03-01'
    assert fixed_income['Cumulative_Return(%)'] == 1
    assert fixed_income['Annualized_Return(%)'] == pytest.approx(12.43, abs=.01)


@pytest.mark.parametrize('days,expected', [(29, '—'), (30, '+12.87%')])
def test_annualization_keeps_existing_thirty_day_threshold(days, expected):
    end = (pd.Timestamp('2026-01-01') + pd.Timedelta(days=days)).strftime('%Y-%m-%d')
    raw = frame([('2026-01-01', 'Fixed_Income', 100, 100),
                 (end, 'Fixed_Income', 101, 0)])
    display = format_asset_group_summary(compute_asset_group_performance(raw)).set_index('大类')
    assert display.loc['固收', '年化折算(TWR)'] == expected


@pytest.mark.parametrize('invalid', [float('nan'), float('inf'), float('-inf')])
def test_invalid_values_are_not_used_to_generate_returns(invalid):
    with pytest.raises(ValueError):
        compute_asset_group_performance(frame([('2026-12-25', 'Gold', invalid, 100)]))
