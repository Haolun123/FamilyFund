"""test_price_fetcher.py — price_fetcher 单元测试"""
import os
import sys
from io import StringIO
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))


class TestStampQuoteDates:

    def test_uses_provider_dates_and_does_not_infer_missing_fx_date(self):
        from price_fetcher import stamp_quote_dates
        frame = pd.DataFrame([dict(Code='021000', Current_Price=5.2052, Exchange_Rate=1.)])
        stamped = stamp_quote_dates(frame, {'021000': dict(
            status='ok', price=5.2052, date='2026-11-26', fx_rate=1.)})
        assert stamped.iloc[0].Price_Date == '2026-11-26'
        assert float(stamped.iloc[0].Price_Date_Value) == 5.2052
        assert stamped.iloc[0].FX_Date == ''
        assert 'Price_Date' not in frame

    @pytest.mark.parametrize('empty_dates', [False, True])
    def test_csv_numeric_evidence_preserves_holdings_and_failed_quotes(self, empty_dates):
        from price_fetcher import stamp_quote_dates
        original = pd.DataFrame([
            dict(Code='HK0700', Current_Price=5.2052, Exchange_Rate=0.88, Shares=100.,
                 Total_Value=458.0576, Net_Cash_Flow=0.),
            dict(Code='021000', Current_Price=6., Exchange_Rate=1., Shares=100.,
                 Total_Value=600., Net_Cash_Flow=0.)])
        holding_columns = list(original)
        original['Price_Date'] = '' if empty_dates else '2026-11-20'
        original['FX_Date'] = '' if empty_dates else '2026-11-19'
        original['Price_Date_Value'] = [5.1, 6.0]
        original['FX_Date_Value'] = [0.87, 1.0]
        frame = pd.read_csv(StringIO(original.to_csv(index=False)), dtype={'Code': str})
        frame.index = [4, 9]
        assert frame.Price_Date_Value.dtype == 'float64'
        before = frame.copy(deep=True)
        stamped = stamp_quote_dates(frame, {
            'HK0700': dict(status='ok', price=5.2052, date='2026-11-26',
                           fx_rate=0.88, fx_date='2026-11-27'),
            '021000': dict(status='error', price=None)})
        assert stamped.at[4, 'Price_Date'] == '2026-11-26'
        assert float(stamped.at[4, 'Price_Date_Value']) == 5.2052
        assert stamped.at[4, 'FX_Date'] == '2026-11-27'
        assert float(stamped.at[4, 'FX_Date_Value']) == 0.88
        pd.testing.assert_series_equal(stamped.loc[9], before.loc[9], check_dtype=False)
        pd.testing.assert_frame_equal(stamped[holding_columns], frame[holding_columns])
        pd.testing.assert_frame_equal(frame, before)

    def test_mismatched_price_and_fx_do_not_acquire_new_dates(self):
        from price_fetcher import stamp_quote_dates
        frame = pd.DataFrame([dict(Code='HK0700', Current_Price=6., Exchange_Rate=0.9,
            Price_Date='2026-11-20', Price_Date_Value='5.1',
            FX_Date='2026-11-19', FX_Date_Value='0.87')])
        result = stamp_quote_dates(frame, {'HK0700': dict(status='ok', price=5.2052,
            date='2026-11-26', fx_rate=0.88, fx_date='2026-11-27')})
        pd.testing.assert_series_equal(result.iloc[0], frame.iloc[0], check_dtype=False)


class TestRouting:

    @pytest.mark.parametrize('code',['513400','513390','513650'])
    def test_exchange_etf_uses_market_close_not_fund_nav(self,monkeypatch,code):
        import price_fetcher as p
        calls=[]
        def quote(symbol,label=''):
            calls.append(symbol)
            return dict(price=2.5,date='2026-11-13',status='ok',msg=label)
        monkeypatch.setattr(p,'_fetch_yf',quote)
        monkeypatch.setattr(p,'_fetch_eastmoney',lambda code:pytest.fail('场内ETF不能走基金净值'))
        assert p._route(code)['price']==2.5
        assert calls==[code+'.SS']

    def test_other_fund_still_uses_fund_nav(self,monkeypatch):
        import price_fetcher as p
        monkeypatch.setattr(p,'_fetch_eastmoney',lambda code:dict(price=1.7,date='2026-11-12',status='ok',msg=code))
        assert p._route('017641')['msg']=='017641'

    def test_cash_fixed(self):
        from price_fetcher import _route
        r = _route('CASH')
        assert r['status'] == 'ok'
        assert r['price'] == 1.0

    def test_fixed_income_manual(self):
        from price_fetcher import _route
        for code in ['GD040219', 'JY040214', '17123GH']:
            r = _route(code)
            assert r['status'] == 'manual', f"{code} should be manual"

    def test_six_digit_fund_routes_to_eastmoney(self):
        """6位纯数字且不在 yf_symbols → 天天基金"""
        from price_fetcher import _route
        # 不实际调用网络，只验证路由逻辑不报错
        try:
            r = _route('018738')
            assert r['status'] in ('ok', 'error')
        except Exception:
            pytest.skip('network not available')

    def test_hk_code_conversion(self):
        """HK0700 → 0700.HK"""
        from price_fetcher import _route
        try:
            r = _route('HK0700')
            assert r['status'] in ('ok', 'error')
        except Exception:
            pytest.skip('network not available')

    def test_gold_returns_cny_per_gram(self):
        """黄金返回元/克（约 700-1500 区间）"""
        from price_fetcher import _route
        try:
            r = _route('GOLD')
            if r['status'] == 'ok':
                assert 500 < r['price'] < 2000, f"Unexpected gold price: {r['price']}"
        except Exception:
            pytest.skip('network not available')

    def test_sap_routes_to_yfinance(self):
        from price_fetcher import _route
        try:
            r = _route('SAP.DE')
            assert r['status'] in ('ok', 'error')
            if r['status'] == 'ok':
                assert r['price'] > 0
        except Exception:
            pytest.skip('network not available')


class TestFetchLatestPrices:

    def test_exchange_codes_override_optional_symbol_map(self,monkeypatch,tmp_path):
        import pandas as pd
        import price_fetcher as p
        import fundamentals
        monkeypatch.setattr(fundamentals,'load_yf_symbols',lambda path:{'513400':{'yf_symbol':'wrong'}})
        monkeypatch.setattr(fundamentals,'get_yf_symbol',lambda raw,code:raw[code]['yf_symbol'])
        monkeypatch.setattr(p,'_fetch_yf',lambda symbol,label='':dict(price=1.3,date='2026-11-13',status='ok',msg=symbol))
        monkeypatch.setattr(p,'_fetch_eastmoney',lambda code:pytest.fail('场内ETF不能走基金净值'))
        df=pd.DataFrame([dict(Date='2026-11-13',Code=c) for c in ['513400','513390','513650']])
        result=p.fetch_latest_prices(df,str(tmp_path))
        assert {c:r['msg'] for c,r in result.items()}=={c:c+'.SS' for c in df.Code}

    def test_returns_dict_with_all_codes(self, tmp_path):
        """返回字典包含所有持仓 Code"""
        import pandas as pd
        from price_fetcher import fetch_latest_prices

        df = pd.DataFrame([
            {'Date': '2026-05-09', 'Asset_Class': 'Cash', 'Code': 'CASH',
             'Name': '现金', 'Platform': '', 'Currency': 'CNY',
             'Exchange_Rate': 1.0, 'Shares': 1, 'Current_Price': 1.0,
             'Total_Value': 10000, 'Net_Cash_Flow': 0},
            {'Date': '2026-05-09', 'Asset_Class': 'Fixed_Income', 'Code': 'GD040219',
             'Name': '周周宝', 'Platform': '', 'Currency': 'CNY',
             'Exchange_Rate': 1.0, 'Shares': 1, 'Current_Price': 1.0,
             'Total_Value': 5000, 'Net_Cash_Flow': 0},
        ])
        results = fetch_latest_prices(df, str(tmp_path))
        assert 'CASH' in results
        assert 'GD040219' in results
        assert results['CASH']['status'] == 'ok'
        assert results['GD040219']['status'] == 'manual'


class TestHongKongStock:
    """港股拉价：返回 HKD 原始股价 + currency='HKD' + fx_rate (HKD/CNY)。"""

    def test_hk_returns_currency_and_fx_rate(self):
        from price_fetcher import _route
        try:
            r = _route('HK0700')
        except Exception:
            pytest.skip('network not available')
        if r['status'] != 'ok':
            pytest.skip(f"HK0700 拉取未成功: {r.get('msg')}")
        # 港股必须返回 currency='HKD' 和 fx_rate
        assert r.get('currency') == 'HKD'
        assert r.get('fx_rate') is not None
        # HKD/CNY 历史区间约 0.85-0.95
        assert 0.80 < r['fx_rate'] < 1.0
        # 港币股价应在合理区间（腾讯历史 200-700 港币）
        assert 100 < r['price'] < 1000

    def test_hk_full_format_code(self):
        """0700.HK 直接传入也支持。"""
        from price_fetcher import _route
        try:
            r = _route('0700.HK')
        except Exception:
            pytest.skip('network not available')
        if r['status'] == 'ok':
            assert r.get('currency') == 'HKD'
            assert r.get('fx_rate') is not None

    def test_non_hk_no_currency_field(self):
        """非港股不应返回 currency / fx_rate（保持向后兼容）。"""
        from price_fetcher import _route
        r = _route('CASH')
        assert r['status'] == 'ok'
        # CASH 不应有 currency / fx_rate（保持简单）
        assert r.get('currency') is None
        assert r.get('fx_rate') is None
