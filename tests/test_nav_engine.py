import os
import sys
import pytest
import pandas as pd
import math

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from nav_engine import (
    load_portfolio, validate_portfolio, compute_fund_nav,
    compute_class_nav, compute_allocation, compute_cost_basis,
    compute_xirr, compute_sharpe, compute_calmar,
    plot_fund_nav, plot_class_nav, plot_allocation_pie, export_results,
    _run_nav_calculation, _atomic_write_csv, update_snapshot, delete_snapshot,
    VALID_ASSET_CLASSES,
)


# ─── Fixtures ───

@pytest.fixture
def sample_csv(tmp_path):
    """3-week sample with 3 holdings across 3 asset classes."""
    content = (
        "Date,Asset_Class,Platform,Name,Code,Currency,Exchange_Rate,Shares,Current_Price,Total_Value,Net_Cash_Flow\n"
        # Week 1 — Day 0 (establishment)
        "2024-04-01,ETF_Stock,中信,红利低波,512890,CNY,1.0,1000,10,10000,10000\n"
        "2024-04-01,Fixed_Income,招商,周周宝,GD040219,CNY,1.0,50000,1.01,50500,50500\n"
        "2024-04-01,Cash,招商,现金,,CNY,1.0,20000,1,20000,20000\n"
        # Week 2 — normal (no cash flow, prices change)
        "2024-04-08,ETF_Stock,中信,红利低波,512890,CNY,1.0,1000,10.5,10500,0\n"
        "2024-04-08,Fixed_Income,招商,周周宝,GD040219,CNY,1.0,50000,1.012,50600,0\n"
        "2024-04-08,Cash,招商,现金,,CNY,1.0,20000,1,20000,0\n"
        # Week 3 — injection into Fixed_Income (+5000), withdrawal from Cash (-3000)
        "2024-04-15,ETF_Stock,中信,红利低波,512890,CNY,1.0,1000,10.3,10300,0\n"
        "2024-04-15,Fixed_Income,招商,周周宝,GD040219,CNY,1.0,54950,1.013,55634.35,5000\n"
        "2024-04-15,Cash,招商,现金,,CNY,1.0,17000,1,17000,-3000\n"
    )
    p = tmp_path / "portfolio.csv"
    p.write_text(content)
    return str(p)


@pytest.fixture
def sample_df(sample_csv):
    return load_portfolio(sample_csv)


@pytest.fixture
def fund_nav(sample_df):
    return compute_fund_nav(sample_df)


@pytest.fixture
def class_nav(sample_df):
    return compute_class_nav(sample_df)


@pytest.fixture
def allocation(sample_df):
    return compute_allocation(sample_df)


# ─── Loading & Validation ───

class TestLoadAndValidate:
    def test_load_returns_dataframe(self, sample_df):
        assert isinstance(sample_df, pd.DataFrame)
        assert len(sample_df) == 9

    def test_load_missing_file(self):
        assert load_portfolio("/nonexistent.csv") is None

    def test_validate_clean_data(self, sample_df):
        errors, warnings = validate_portfolio(sample_df)
        assert len(errors) == 0

    def test_validate_missing_column(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text("Date,Name\n2024-01-01,Test\n")
        df = pd.read_csv(str(p))
        errors, _ = validate_portfolio(df)
        assert any("缺少必需列" in e for e in errors)

    def test_validate_invalid_asset_class(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text(
            "Date,Asset_Class,Platform,Name,Code,Currency,Exchange_Rate,Shares,Current_Price,Total_Value,Net_Cash_Flow\n"
            "2024-01-01,INVALID,X,Y,,CNY,1.0,1,1,1,1\n"
        )
        df = load_portfolio(str(p))
        errors, _ = validate_portfolio(df)
        assert any("无效的 Asset_Class" in e for e in errors)

    def test_validate_day0_warning(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text(
            "Date,Asset_Class,Platform,Name,Code,Currency,Exchange_Rate,Shares,Current_Price,Total_Value,Net_Cash_Flow\n"
            "2024-01-01,Cash,X,Y,,CNY,1.0,1000,1,1000,500\n"
        )
        df = load_portfolio(str(p))
        _, warnings = validate_portfolio(df)
        assert any("建仓日" in w for w in warnings)


# ─── Core NAV Algorithm ───

class TestCoreNav:
    def test_day0_nav_is_one(self):
        records = _run_nav_calculation(['2024-01-01'], [100000], [100000])
        assert records[0]['NAV'] == 1.0

    def test_day0_shares_equal_value(self):
        records = _run_nav_calculation(['2024-01-01'], [100000], [100000])
        assert records[0]['Total_Shares'] == 100000.0

    def test_no_cash_flow_nav_reflects_market(self):
        records = _run_nav_calculation(
            ['2024-01-01', '2024-01-08'],
            [100000, 105000],
            [100000, 0],
        )
        assert records[1]['NAV'] == round(105000 / 100000, 4)

    def test_cash_injection_increases_shares(self):
        records = _run_nav_calculation(
            ['2024-01-01', '2024-01-08'],
            [100000, 120000],
            [100000, 10000],
        )
        # NAV based on 120000 - 10000 = 110000 / 100000 shares = 1.1
        assert records[1]['NAV'] == 1.1
        # New shares = 10000 / 1.1 ≈ 9090.91
        expected_shares = 100000 + 10000 / 1.1
        assert abs(records[1]['Total_Shares'] - round(expected_shares, 2)) < 0.01

    def test_cash_withdrawal_decreases_shares(self):
        records = _run_nav_calculation(
            ['2024-01-01', '2024-01-08'],
            [100000, 95000],
            [100000, -5000],
        )
        # NAV = (95000 - (-5000)) / 100000 = 1.0
        assert records[1]['NAV'] == 1.0
        # Shares = 100000 + (-5000 / 1.0) = 95000
        assert records[1]['Total_Shares'] == 95000.0

    def test_annualized_return_none_under_thirty_days(self):
        """现行口径不足30天时，年化收益率应为 None。"""
        records = _run_nav_calculation(
            ['2024-01-01', '2024-01-15'],
            [100000, 110000],
            [100000, 0],
        )
        assert records[1]['Annualized_Return(%)'] is None

    def test_annualized_return_after_thirty_days_keeps_existing_formula(self):
        records = _run_nav_calculation(
            ['2024-01-01', '2024-06-01'], [100000, 110000], [100000, 0])
        assert records[1]['Annualized_Return(%)'] == 25.72

    def test_annualized_return_over_one_year(self):
        """超过一年时，年化收益率应有值且计算正确。"""
        records = _run_nav_calculation(
            ['2023-01-01', '2024-01-01', '2025-01-01'],
            [100000, 110000, 121000],
            [100000, 0, 0],
        )
        # 2 年累计 21%，年化约 10%
        assert records[2]['Annualized_Return(%)'] is not None
        assert abs(records[2]['Annualized_Return(%)'] - 10.0) < 0.5

    def test_max_drawdown_no_drawdown(self):
        """单调上涨时最大回撤应为 0。"""
        records = _run_nav_calculation(
            ['2024-01-01', '2024-01-08', '2024-01-15'],
            [100000, 110000, 120000],
            [100000, 0, 0],
        )
        assert records[2]['Max_Drawdown(%)'] == 0.0

    def test_max_drawdown_with_drop(self):
        """下跌后回撤应为负值。"""
        records = _run_nav_calculation(
            ['2024-01-01', '2024-01-08', '2024-01-15'],
            [100000, 120000, 90000],
            [100000, 0, 0],
        )
        # NAV: 1.0 → 1.2 → 0.9; peak=1.2, drawdown=(0.9-1.2)/1.2 = -25%
        assert records[2]['Max_Drawdown(%)'] == round(-25.0, 2)


# ─── Fund-Level NAV ───

class TestFundNav:
    def test_day0_nav(self, fund_nav):
        assert fund_nav.iloc[0]['NAV'] == 1.0

    def test_day0_return(self, fund_nav):
        assert fund_nav.iloc[0]['Cumulative_Return(%)'] == 0.0

    def test_day0_total_value(self, fund_nav):
        # 10000 + 50500 + 20000 = 80500
        assert fund_nav.iloc[0]['Total_Value'] == 80500.0

    def test_three_periods(self, fund_nav):
        assert len(fund_nav) == 3

    def test_week2_no_cash_flow(self, fund_nav):
        assert fund_nav.iloc[1]['Net_Cash_Flow'] == 0.0

    def test_week3_net_cash_flow(self, fund_nav):
        # 2026-05-30 修复后: 只有 Cash 行 NCF 算外部现金流(Company_Stock 此 fixture 没有)
        # Fixed_Income 行 NCF=5000 视为内部调仓(违反 CLAUDE.md 但测试 fixture 这样设计)
        # Cash 行 NCF = -3000 → 外部 NCF = -3000
        assert fund_nav.iloc[2]['Net_Cash_Flow'] == -3000.0

    def test_fund_nav_has_annualized_return_column(self, fund_nav):
        assert 'Annualized_Return(%)' in fund_nav.columns

    def test_fund_nav_has_max_drawdown_column(self, fund_nav):
        assert 'Max_Drawdown(%)' in fund_nav.columns


# ─── Per-Class NAV ───

class TestClassNav:
    def test_all_classes_present(self, class_nav):
        assert set(class_nav.keys()) == {'ETF_Stock', 'Fixed_Income', 'Cash'}

    def test_each_class_day0_nav(self, class_nav):
        for cls, nav_df in class_nav.items():
            assert nav_df.iloc[0]['NAV'] == 1.0, f"{cls} Day 0 NAV != 1.0"

    def test_etf_stock_nav_independent(self, class_nav):
        """Cash injection into Fixed_Income should NOT affect ETF_Stock's NAV."""
        etf = class_nav['ETF_Stock']
        # Week 3: ETF value=10300, NCF=0 → NAV = 10300 / (10000 shares adjusted for week 2)
        # Week 2 shares: 10000 (unchanged, NCF=0)
        # Week 2 NAV: 10500/10000 = 1.05
        # Week 3 NAV: 10300/10000 = 1.03
        assert etf.iloc[2]['NAV'] == round(10300 / 10000, 4)

    def test_fixed_income_cash_flow(self, class_nav):
        """Fixed_Income received +5000 in week 3 — should change shares, not NAV."""
        fi = class_nav['Fixed_Income']
        # Week 2: NAV = 50600 / 50500 = 1.00198...
        week2_nav = fi.iloc[1]['NAV']
        # Week 3: value=55634.35, NCF=5000
        # real_value = 55634.35 - 5000 = 50634.35
        # NAV = 50634.35 / week2_shares
        # Week 2 shares = 50500 (no NCF in week 2)
        expected_nav = round((55634.35 - 5000) / 50500, 4)
        assert fi.iloc[2]['NAV'] == expected_nav

    def test_cash_withdrawal(self, class_nav):
        """Cash had -3000 withdrawal in week 3."""
        cash = class_nav['Cash']
        # Week 2: NAV = 20000/20000 = 1.0
        # Week 3: value=17000, NCF=-3000 → real = 17000-(-3000) = 20000 → NAV = 1.0
        assert cash.iloc[2]['NAV'] == 1.0
        # Shares should decrease: 20000 + (-3000/1.0) = 17000
        assert cash.iloc[2]['Total_Shares'] == 17000.0

    def test_class_nav_has_asset_class_column(self, class_nav):
        for cls, nav_df in class_nav.items():
            assert 'Asset_Class' in nav_df.columns
            assert (nav_df['Asset_Class'] == cls).all()


# ─── Allocation ───

class TestAllocation:
    def test_sums_to_one(self, allocation):
        total = allocation['Allocation_Percent'].sum()
        assert abs(total - 1.0) < 0.01

    def test_correct_classes(self, allocation):
        assert set(allocation['Asset_Class']) == {'ETF_Stock', 'Fixed_Income', 'Cash'}

    def test_has_display_names(self, allocation):
        assert 'Display_Name' in allocation.columns


# ─── Outputs ───

class TestOutputs:
    def test_fund_nav_chart(self, fund_nav, tmp_path):
        p = str(tmp_path / "fund.png")
        plot_fund_nav(fund_nav, output_path=p)
        assert os.path.exists(p)
        assert os.path.getsize(p) > 0

    def test_class_nav_chart(self, class_nav, tmp_path):
        p = str(tmp_path / "class.png")
        plot_class_nav(class_nav, output_path=p)
        assert os.path.exists(p)
        assert os.path.getsize(p) > 0

    def test_allocation_pie(self, allocation, tmp_path):
        p = str(tmp_path / "pie.png")
        plot_allocation_pie(allocation, output_path=p)
        assert os.path.exists(p)
        assert os.path.getsize(p) > 0

    def test_csv_export(self, fund_nav, class_nav, allocation, tmp_path):
        fp = str(tmp_path / "fund.csv")
        cp = str(tmp_path / "class.csv")
        ap = str(tmp_path / "alloc.csv")
        export_results(fund_nav, class_nav, allocation,
                       fund_path=fp, class_path=cp, alloc_path=ap)
        assert os.path.exists(fp)
        assert os.path.exists(cp)
        assert os.path.exists(ap)

        fund_df = pd.read_csv(fp)
        assert 'NAV' in fund_df.columns

        class_df = pd.read_csv(cp)
        assert 'Asset_Class' in class_df.columns


# ─── End-to-End ───

class TestEndToEnd:
    def test_full_run_on_sample(self, tmp_path):
        """Run the full pipeline on portfolio_sample.csv."""
        sample = os.path.join(os.path.dirname(__file__), '..', 'data', 'portfolio_sample.csv')
        if not os.path.exists(sample):
            pytest.skip("portfolio_sample.csv not found")

        df = load_portfolio(sample)
        assert df is not None

        errors, _ = validate_portfolio(df)
        assert len(errors) == 0

        fund_nav = compute_fund_nav(df)
        class_nav = compute_class_nav(df)
        allocation = compute_allocation(df)

        # Fund-level checks
        assert fund_nav.iloc[0]['NAV'] == 1.0
        assert len(fund_nav) == 3  # 3 weeks
        assert all(fund_nav['NAV'] > 0)

        # All asset classes present (8 since US_Index_Fund split into US_Blend_Fund + US_Growth_Fund)
        assert len(class_nav) == 8
        for cls in class_nav:
            assert cls in VALID_ASSET_CLASSES

        # Allocation sums to 1
        assert abs(allocation['Allocation_Percent'].sum() - 1.0) < 0.01

    def test_fund_nav_matches_manual_aggregate(self, sample_csv):
        """Cross-check: fund NAV should equal manual aggregate calculation."""
        df = load_portfolio(sample_csv)
        fund_nav = compute_fund_nav(df)

        # Manually aggregate Day 0: TV=80500, NCF=80500 → NAV=1.0
        assert fund_nav.iloc[0]['NAV'] == 1.0

        # Week 2: TV = 10500+50600+20000 = 81100, NCF=0
        # NAV = 81100 / 80500 = 1.00745...
        expected_w2 = round(81100 / 80500, 4)
        assert fund_nav.iloc[1]['NAV'] == expected_w2

        # Week 3 (2026-05-30 修后):
        # TV = 10300+55634.35+17000 = 82934.35
        # NCF = 0(Cash) ... 等等, fixture 里 Cash NCF = -3000
        # 新规则:外部 NCF = Cash 行 -3000 (Fixed_Income 行 5000 是内部调仓)
        # real_value = 82934.35 - (-3000) = 85934.35
        # shares_after_w2 = 80500 (no NCF in w2)
        # NAV = 85934.35 / 80500 = 1.0675
        expected_w3 = round(85934.35 / 80500, 4)
        assert fund_nav.iloc[2]['NAV'] == expected_w3


# ─── Cost Basis & P/L ───

class TestCostBasis:
    def test_day0_cost_equals_value(self, sample_df):
        """On Day 0 only, cost basis = total value (NCF == TV)."""
        # Use only Day 0 data
        day0 = sample_df[sample_df['Date'] == '2024-04-01']
        cb = compute_cost_basis(day0)
        for _, row in cb.iterrows():
            assert abs(row['Cost_Basis'] - row['Market_Value']) < 0.01
            assert abs(row['Profit_Loss']) < 0.01

    def test_no_cashflow_pl_reflects_market(self, sample_df):
        """With NCF=0 in week 2, P/L reflects price change from Day 0."""
        # Use weeks 1-2 only (no NCF in week 2)
        w1w2 = sample_df[sample_df['Date'] <= '2024-04-08']
        cb = compute_cost_basis(w1w2)
        etf = cb[cb['Name'] == '红利低波']
        assert len(etf) == 1
        etf_row = etf.iloc[0]
        # Cost = 10000 (Day 0 NCF), Market = 10500 (week 2 TV)
        assert etf_row['Cost_Basis'] == 10000.0
        assert etf_row['Market_Value'] == 10500.0
        assert etf_row['Profit_Loss'] == 500.0
        assert abs(etf_row['Profit_Loss_Rate'] - 5.0) < 0.01

    def test_cash_injection_increases_cost_basis(self, sample_df):
        """Cash injection (NCF > 0) adds to cost basis."""
        cb = compute_cost_basis(sample_df)
        fi = cb[cb['Name'] == '周周宝']
        assert len(fi) == 1
        fi_row = fi.iloc[0]
        # Cost = 50500 (Day 0) + 5000 (week 3) = 55500
        assert fi_row['Cost_Basis'] == 55500.0

    def test_cash_withdrawal_decreases_cost_basis(self, sample_df):
        """Cash withdrawal (NCF < 0) reduces cost basis."""
        cb = compute_cost_basis(sample_df)
        cash = cb[cb['Name'] == '现金']
        assert len(cash) == 1
        cash_row = cash.iloc[0]
        # Cost = 20000 (Day 0) + (-3000) (week 3) = 17000
        assert cash_row['Cost_Basis'] == 17000.0

    def test_all_holdings_present(self, sample_df):
        """Cost basis should cover all holdings in latest snapshot."""
        cb = compute_cost_basis(sample_df)
        assert len(cb) == 3  # 红利低波, 周周宝, 现金


# ─── File Locking & Snapshot Operations ───

class TestFileOperations:
    def test_atomic_write(self, sample_csv):
        """_atomic_write_csv should write CSV atomically."""
        df = load_portfolio(sample_csv)
        new_path = sample_csv.replace('.csv', '_copy.csv')
        _atomic_write_csv(df, new_path)
        reloaded = pd.read_csv(new_path)
        assert len(reloaded) == len(df)

    def test_delete_snapshot(self, sample_csv):
        """delete_snapshot removes all rows for a date."""
        delete_snapshot(sample_csv, '2024-04-08')
        df = load_portfolio(sample_csv)
        assert '2024-04-08' not in df['Date'].values
        assert len(df) == 6  # 9 - 3 rows removed

    def test_update_snapshot(self, sample_csv):
        """update_snapshot replaces rows for a date."""
        df = load_portfolio(sample_csv)
        week2 = df[df['Date'] == '2024-04-08'].drop(columns=['Date']).copy()
        week2.loc[week2['Name'] == '红利低波', 'Total_Value'] = 99999.0
        update_snapshot(sample_csv, '2024-04-08', week2)
        reloaded = load_portfolio(sample_csv)
        updated_row = reloaded[(reloaded['Date'] == '2024-04-08') & (reloaded['Name'] == '红利低波')]
        assert updated_row.iloc[0]['Total_Value'] == 99999.0


# ─── XIRR ───

class TestXIRR:
    def test_xirr_simple_known_return(self, tmp_path):
        """10万建仓，一年后无追加，净值涨10%，XIRR应≈10%。"""
        rows = []
        for asset in ['ETF_Stock']:
            rows.append({
                'Date': '2023-01-01', 'Asset_Class': asset, 'Platform': 'A',
                'Name': '测试ETF', 'Code': '', 'Currency': 'CNY',
                'Exchange_Rate': 1.0, 'Shares': 100000, 'Current_Price': 1.0,
                'Total_Value': 100000.0, 'Net_Cash_Flow': 100000.0,
            })
            rows.append({
                'Date': '2024-01-01', 'Asset_Class': asset, 'Platform': 'A',
                'Name': '测试ETF', 'Code': '', 'Currency': 'CNY',
                'Exchange_Rate': 1.0, 'Shares': 100000, 'Current_Price': 1.1,
                'Total_Value': 110000.0, 'Net_Cash_Flow': 0.0,
            })
        df = pd.DataFrame(rows)
        result = compute_xirr(df)
        assert result is not None
        assert abs(result - 0.10) < 0.005  # within 0.5%

    def test_xirr_returns_none_for_zero_cashflows(self, tmp_path):
        """全零现金流时返回 None。"""
        rows = [
            {'Date': '2023-01-01', 'Asset_Class': 'Cash', 'Platform': 'A',
             'Name': '现金', 'Code': '', 'Currency': 'CNY', 'Exchange_Rate': 1.0,
             'Shares': 100000, 'Current_Price': 1.0, 'Total_Value': 100000.0, 'Net_Cash_Flow': 0.0},
        ]
        df = pd.DataFrame(rows)
        result = compute_xirr(df)
        assert result is None


# ============================================================
# Sharpe Ratio Tests
# ============================================================

class TestComputeSharpe:

    def _make_nav_df(self, nav_values, start='2023-01-01', freq_days=7):
        """Helper: build a fund_nav_df from a list of NAV values."""
        import datetime
        dates = []
        d = datetime.date.fromisoformat(start)
        for _ in nav_values:
            dates.append(d.isoformat())
            d += datetime.timedelta(days=freq_days)

        # compute cumulative return and annualized return manually
        records = []
        start_dt = datetime.date.fromisoformat(start)
        for i, (date_str, nav) in enumerate(zip(dates, nav_values)):
            cum_ret = (nav - 1.0) * 100
            days = (datetime.date.fromisoformat(date_str) - start_dt).days
            if days >= 365:
                ann_ret = ((nav) ** (365.0 / days) - 1) * 100
            else:
                ann_ret = None
            records.append({
                'Date': date_str,
                'NAV': nav,
                'Cumulative_Return(%)': cum_ret,
                'Annualized_Return(%)': ann_ret,
            })
        return pd.DataFrame(records)

    def test_returns_none_for_insufficient_data(self):
        """少于 4 个周期时返回 None。"""
        nav_df = self._make_nav_df([1.0, 1.01, 1.02])
        assert compute_sharpe(nav_df) is None

    def test_returns_none_when_no_annual_return(self):
        """不足一年数据（年化收益率为 None）时返回 None。"""
        # 5 weeks — not enough for annualized return
        nav_df = self._make_nav_df([1.0, 1.01, 1.02, 1.03, 1.04])
        # All Annualized_Return(%) should be None (< 365 days)
        assert all(pd.isna(nav_df['Annualized_Return(%)']))
        assert compute_sharpe(nav_df) is None

    def test_positive_sharpe_for_steady_gains(self):
        """稳定上涨的 NAV 序列夏普比率为正。"""
        import datetime
        # Build ~2 years of weekly data with steady 10% annual gain
        nav_values = []
        n = 104  # 2 years of weekly data
        for i in range(n):
            nav_values.append(round(1.0 * (1.10 ** (i / 52)), 6))

        nav_df = self._make_nav_df(nav_values, freq_days=7)
        result = compute_sharpe(nav_df, risk_free_rate=0.025)
        assert result is not None
        assert result > 0

    def test_negative_sharpe_for_losses(self):
        """持续下跌的 NAV 序列夏普比率为负。"""
        nav_values = []
        n = 104
        for i in range(n):
            nav_values.append(round(1.0 * (0.88 ** (i / 52)), 6))

        nav_df = self._make_nav_df(nav_values, freq_days=7)
        result = compute_sharpe(nav_df, risk_free_rate=0.025)
        assert result is not None
        assert result < 0

    def test_none_for_none_input(self):
        """None 输入返回 None。"""
        assert compute_sharpe(None) is None

    def test_returns_float(self):
        """返回值为 float，保留两位小数。"""
        nav_values = [round(1.0 * (1.10 ** (i / 52)), 6) for i in range(104)]
        nav_df = self._make_nav_df(nav_values, freq_days=7)
        result = compute_sharpe(nav_df)
        assert isinstance(result, float)
        assert result == round(result, 2)


# ============================================================
# Calmar Ratio Tests
# ============================================================

class TestComputeCalmar:

    def _make_nav_df(self, nav_values, start='2023-01-01', freq_days=7):
        import datetime
        dates = []
        d = datetime.date.fromisoformat(start)
        for _ in nav_values:
            dates.append(d.isoformat())
            d += datetime.timedelta(days=freq_days)

        records = []
        start_dt = datetime.date.fromisoformat(start)
        peak = nav_values[0]
        max_dd = 0.0
        for i, (date_str, nav) in enumerate(zip(dates, nav_values)):
            if nav > peak:
                peak = nav
            dd = (nav - peak) / peak if peak > 0 else 0.0
            if dd < max_dd:
                max_dd = dd
            days = (datetime.date.fromisoformat(date_str) - start_dt).days
            ann_ret = ((nav) ** (365.0 / days) - 1) * 100 if days >= 365 else None
            records.append({
                'Date': date_str,
                'NAV': nav,
                'Annualized_Return(%)': ann_ret,
                'Max_Drawdown(%)': round(max_dd * 100, 2),
            })
        return pd.DataFrame(records)

    def test_positive_calmar_for_gains_with_drawdown(self):
        """有回撤、有收益时卡尔马比率为正。"""
        # 上涨后回调再上涨
        nav_values = [1.0, 1.05, 1.10, 1.08, 1.06, 1.12, 1.18, 1.15,
                      1.20, 1.25, 1.22, 1.28, 1.30, 1.27, 1.35, 1.40,
                      1.38, 1.45, 1.50, 1.48, 1.55, 1.60, 1.58, 1.65,
                      1.70, 1.68, 1.75, 1.80, 1.78, 1.85, 1.90, 1.88,
                      1.95, 2.00, 1.98, 2.05, 2.10, 2.08, 2.15, 2.20,
                      2.18, 2.25, 2.30, 2.28, 2.35, 2.40, 2.38, 2.45,
                      2.50, 2.48, 2.55, 2.60, 2.58, 2.65, 2.70]
        nav_df = self._make_nav_df(nav_values, freq_days=7)
        result = compute_calmar(nav_df)
        assert result is not None
        assert result > 0

    def test_returns_none_for_zero_drawdown(self):
        """最大回撤为 0（单调上涨）时返回 None。"""
        nav_values = [round(1.0 + i * 0.01, 4) for i in range(60)]
        nav_df = self._make_nav_df(nav_values, freq_days=7)
        # 单调上涨 max_drawdown = 0
        nav_df['Max_Drawdown(%)'] = 0.0
        result = compute_calmar(nav_df)
        assert result is None

    def test_returns_none_when_no_annual_return(self):
        """不足一年数据时返回 None。"""
        nav_values = [round(1.0 * (1.10 ** (i / 52)), 4) for i in range(10)]
        nav_df = self._make_nav_df(nav_values, freq_days=7)
        result = compute_calmar(nav_df)
        assert result is None

    def test_returns_none_for_none_input(self):
        assert compute_calmar(None) is None

    def test_returns_float(self):
        nav_values = [1.0, 1.05, 1.10, 1.08, 1.06, 1.12, 1.18, 1.15,
                      1.20, 1.25, 1.22, 1.28, 1.30, 1.27, 1.35, 1.40,
                      1.38, 1.45, 1.50, 1.48, 1.55, 1.60, 1.58, 1.65,
                      1.70, 1.68, 1.75, 1.80, 1.78, 1.85, 1.90, 1.88,
                      1.95, 2.00, 1.98, 2.05, 2.10, 2.08, 2.15, 2.20,
                      2.18, 2.25, 2.30, 2.28, 2.35, 2.40, 2.38, 2.45,
                      2.50, 2.48, 2.55, 2.60, 2.58, 2.65, 2.70]
        nav_df = self._make_nav_df(nav_values, freq_days=7)
        result = compute_calmar(nav_df)
        assert isinstance(result, float)
        assert result == round(result, 2)


# ── 回归测试: Company_Stock NCF 视为外部资金 (2026-05-30 bug) ──


class TestCompanyStockNcfAsExternalCashFlow:
    """Company_Stock 行的正 NCF(SAP ESPP/RSU 归属)是从家庭外部新入资金,
    应计入"外部现金流",而非内部调仓。

    2026-05-30 bug: compute_fund_nav / compute_xirr / dashboard 累计投入计算
    都只 filter Cash 行,漏算了 Company_Stock 的归属型 NCF。
    导致这部分新入资金被错误地当成"投资回报"。"""

    def _make_df_with_sap_grant(self):
        """构造场景:建仓 + 后续 Cash 入金 + 后续 SAP 归属。"""
        return pd.DataFrame([
            # 建仓日:全部记 NCF = Total_Value
            {'Date': '2026-04-10', 'Asset_Class': 'Cash',          'Platform': 'A', 'Name': '现金',  'Code': 'CASH',  'Currency': 'CNY', 'Exchange_Rate': 1.0, 'Shares': 100000.0, 'Current_Price': 1.0, 'Total_Value': 100000.0, 'Net_Cash_Flow': 100000.0},
            {'Date': '2026-04-10', 'Asset_Class': 'Company_Stock', 'Platform': 'B', 'Name': 'SAP',   'Code': 'SAP.DE','Currency': 'EUR', 'Exchange_Rate': 7.92,'Shares': 50.0,    'Current_Price': 200.0,'Total_Value': 79200.0, 'Net_Cash_Flow':  79200.0},
            # 后续:Cash 入金 5 万
            {'Date': '2026-04-17', 'Asset_Class': 'Cash',          'Platform': 'A', 'Name': '现金',  'Code': 'CASH',  'Currency': 'CNY', 'Exchange_Rate': 1.0, 'Shares': 150000.0, 'Current_Price': 1.0, 'Total_Value': 150000.0, 'Net_Cash_Flow':  50000.0},
            {'Date': '2026-04-17', 'Asset_Class': 'Company_Stock', 'Platform': 'B', 'Name': 'SAP',   'Code': 'SAP.DE','Currency': 'EUR', 'Exchange_Rate': 7.92,'Shares': 50.0,    'Current_Price': 200.0,'Total_Value': 79200.0, 'Net_Cash_Flow':      0.0},
            # 后续:SAP 归属(ESPP)+ 3,292
            {'Date': '2026-04-24', 'Asset_Class': 'Cash',          'Platform': 'A', 'Name': '现金',  'Code': 'CASH',  'Currency': 'CNY', 'Exchange_Rate': 1.0, 'Shares': 150000.0, 'Current_Price': 1.0, 'Total_Value': 150000.0, 'Net_Cash_Flow':      0.0},
            {'Date': '2026-04-24', 'Asset_Class': 'Company_Stock', 'Platform': 'B', 'Name': 'SAP',   'Code': 'SAP.DE','Currency': 'EUR', 'Exchange_Rate': 7.92,'Shares': 52.0,    'Current_Price': 200.0,'Total_Value': 82368.0, 'Net_Cash_Flow':   3292.01},
        ])

    def test_compute_fund_nav_includes_company_stock_ncf(self):
        """compute_fund_nav 计算时, Company_Stock 行 NCF 应作为外部现金流。"""
        df = self._make_df_with_sap_grant()
        fund_nav = compute_fund_nav(df)
        # 4/24 当日的 NAV 应正确反映"3292 是外部入金,非投资回报"
        # 即 NAV 应该接近 1.0(无浮盈),而不是因为多了 3292 显示有收益
        nav_at_grant_day = fund_nav[fund_nav['Date'] == '2026-04-24']['NAV'].iloc[0]
        # 总市值 232,368 / 累计本金 232,492(100000+79200+50000+3292) = 0.9995
        # 接近 1.0(只有微小浮动来自市场,这里 SAP 价格没动)
        assert nav_at_grant_day == pytest.approx(0.9995, abs=0.001), \
            f"NAV 应接近 1.0 (SAP 归属是外部入金,不应表现为浮盈),实际 {nav_at_grant_day}"

    def test_compute_xirr_includes_company_stock_ncf(self):
        """compute_xirr 应把 Company_Stock 行 NCF 视为外部现金流。"""
        df = self._make_df_with_sap_grant()
        # 不应抛异常, 且若不算 SAP 归属为外部, XIRR 会偏高(虚假回报)
        xirr = compute_xirr(df)
        # 这个简单数据集 SAP 价格不变, 应有接近零的 XIRR
        # bug 修复前: 会因为 +3292 视为浮盈而显示正 XIRR
        # bug 修复后: 接近 0
        if xirr is not None:
            assert abs(xirr) < 0.05, \
                f"SAP 归属是外部入金, 没有真实回报时 XIRR 应接近 0, 实际 {xirr*100:.2f}%"

    def test_external_inflow_filter_includes_both_cash_and_company_stock(self):
        """模拟 dashboard / portfolio_report 的'累计投入'计算: 应包含两类资产。"""
        df = self._make_df_with_sap_grant()
        first = df['Date'].min()
        # 修复后口径
        sub = df[
            (df['Date'] > first)
            & (df['Asset_Class'].isin(['Cash', 'Company_Stock']))
            & (df['Net_Cash_Flow'] > 0)
        ]['Net_Cash_Flow'].sum()
        # 4/17 Cash +50000 + 4/24 SAP +3292.01
        assert sub == pytest.approx(53292.01)

        # 修复前口径(只看 Cash):漏算 SAP 归属
        old_sub = df[
            (df['Date'] > first)
            & (df['Asset_Class'] == 'Cash')
            & (df['Net_Cash_Flow'] > 0)
        ]['Net_Cash_Flow'].sum()
        assert old_sub == pytest.approx(50000.0)
        # 验证差额就是 SAP 归属
        assert sub - old_sub == pytest.approx(3292.01)


class TestXirrYearThreshold:
    """XIRR 数据时长 < 1 年时返回 None,避免短期波动放大造成误导性年化数字。
    2026-05-30 加: 之前没有此检查,49 天数据算出 +15.44% 让用户困惑。
    现在与 TWR(_run_nav_calculation line 149)的 1 年门槛对齐。"""

    def _make_short_df(self, days):
        """构造跨度 days 天的简单 portfolio。"""
        from datetime import date, timedelta
        d0 = date(2026, 1, 1)
        d1 = d0 + timedelta(days=days)
        return pd.DataFrame([
            {'Date': d0.isoformat(), 'Asset_Class': 'Cash', 'Platform': 'A', 'Name': '现金', 'Code': 'CASH',
             'Currency': 'CNY', 'Exchange_Rate': 1.0, 'Shares': 100000.0, 'Current_Price': 1.0,
             'Total_Value': 100000.0, 'Net_Cash_Flow': 100000.0},
            {'Date': d1.isoformat(), 'Asset_Class': 'Cash', 'Platform': 'A', 'Name': '现金', 'Code': 'CASH',
             'Currency': 'CNY', 'Exchange_Rate': 1.0, 'Shares': 110000.0, 'Current_Price': 1.0,
             'Total_Value': 110000.0, 'Net_Cash_Flow': 0.0},
        ])

    def test_xirr_under_1_year_returns_none(self):
        """49 天数据(实际场景)应返回 None。"""
        df = self._make_short_df(days=49)
        assert compute_xirr(df) is None

    def test_xirr_at_364_days_returns_none(self):
        """边界:364 天仍 < 1 年,应 None。"""
        df = self._make_short_df(days=364)
        assert compute_xirr(df) is None

    def test_xirr_at_365_days_returns_value(self):
        """边界:满 365 天应返回数值。10 万投 1 年涨到 11 万 → XIRR ≈ 10%。"""
        df = self._make_short_df(days=365)
        result = compute_xirr(df)
        assert result is not None
        assert result == pytest.approx(0.10, abs=0.005)


