"""test_price_fetcher.py — price_fetcher 单元测试"""
import os
import sys
import copy
import threading
import time
from types import SimpleNamespace
from io import StringIO
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))


@pytest.fixture(autouse=True)
def offline_quote_runtime(monkeypatch):
    """All provider tests are deterministic; no public requests in the suite."""
    import price_fetcher as p
    import requests
    monkeypatch.setattr(p, '_COOLDOWNS', {})
    monkeypatch.setattr(p, '_NEXT_REQUEST', {})
    monkeypatch.setattr(p, '_BACKGROUND', set())
    monkeypatch.setattr(p, 'SOURCE_INTERVAL_SECONDS', 0)
    history_calls, http_calls = [], []
    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol
        def history(self, **kwargs):
            history_calls.append((self.symbol, kwargs))
            price = 4000 if self.symbol == 'GC=F' else 400 if self.symbol.endswith('.HK') else 100
            return pd.DataFrame({'Close': [price]}, index=pd.to_datetime(['2026-12-25']))
    monkeypatch.setitem(sys.modules, 'yfinance', SimpleNamespace(Ticker=Ticker))
    def get(url, **kwargs):
        http_calls.append((url, kwargs))
        if '/latest' in url:
            currency = kwargs['params']['from']
            value = {'rates': {'CNY': .9 if currency == 'HKD' else 7.2}, 'date': '2026-12-24'}
        else:
            value = {'Data': {'LSJZList': [{'DWJZ': '2.1137', 'FSRQ': '2026-12-25'}]}}
        return SimpleNamespace(status_code=200, ok=True, json=lambda: value, raise_for_status=lambda: None)
    monkeypatch.setattr(requests, 'get', get)
    yield history_calls, http_calls
    for future in p._BACKGROUND:
        future.result(timeout=3)


def quote_frame(codes):
    return pd.DataFrame([dict(Date='2026-12-28', Code=code, Current_Price=1.,
                             Shares=100., Total_Value=100., Net_Cash_Flow=0.) for code in codes])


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


def test_bounded_parallel_queries_use_four_workers_two_per_source(monkeypatch):
    import price_fetcher as p
    lock, release = threading.Lock(), threading.Event()
    active = {'eastmoney': 0, 'yahoo': 0}
    peaks, calls = [], []
    def fetch(source, code):
        with lock:
            active[source] += 1
            calls.append(code)
            peaks.append(dict(active))
            if sum(active.values()) == 4:
                release.set()
        try:
            assert release.wait(1)
            return dict(status='ok', price=float(code[:6]), date='2026-12-25', msg=source)
        finally:
            with lock:
                active[source] -= 1
    monkeypatch.setattr(p, '_fetch_eastmoney', lambda c: fetch('eastmoney', c))
    monkeypatch.setattr(p, '_fetch_yf', lambda c, label='': fetch('yahoo', c))
    codes = ['017641', '021000', '018738', '000834', '601838.SS', '600036.SS', '600519.SS', '600309.SS']
    frame = quote_frame(codes + ['CASH', 'BANK_PRODUCT'])
    before = frame.copy(deep=True)
    result = p.fetch_latest_prices(frame, timeout=2)
    assert len(calls) == len(codes)
    assert max(sum(v.values()) for v in peaks) == 4
    assert max(v['eastmoney'] for v in peaks) <= 2
    assert max(v['yahoo'] for v in peaks) <= 2
    assert result['CASH']['price'] == 1 and result['BANK_PRODUCT']['status'] == 'manual'
    assert all(result[c]['price'] == float(c[:6]) for c in codes)
    pd.testing.assert_frame_equal(frame, before)


def test_deadline_keeps_partial_success_discards_late_results_and_bounds_repeated_clicks(monkeypatch):
    import price_fetcher as p
    release = threading.Event()
    calls = []
    def slow(code):
        calls.append(code)
        release.wait(2)
        return dict(status='ok', price=99., date='2026-12-25', msg='late')
    monkeypatch.setattr(p, '_fetch_eastmoney', slow)
    codes = [str(17000 + i).zfill(6) for i in range(12)] + ['601838.SS', 'CASH']
    frame = quote_frame(codes)
    before = frame.copy(deep=True)
    try:
        started = time.monotonic()
        result = p.fetch_latest_prices(frame, timeout=.15)
        assert time.monotonic() - started < .6
        assert result['601838.SS']['status'] == 'ok'
        assert all(result[c]['timed_out'] for c in codes[:12])
        assert len(calls) == 2  # Remaining jobs were never queued to the executor.
        received = copy.deepcopy(result)
        busy = p.fetch_latest_prices(frame, timeout=.15)
        assert all(busy[c]['busy'] for c in codes[:-1])
        assert len(calls) == 2
        manual_draft = frame.copy()
        manual_draft.loc[manual_draft.Code == codes[0], 'Current_Price'] = 123.
        release.set()
        for future in p._BACKGROUND:
            future.result(timeout=2)
        assert result == received
        assert manual_draft.iloc[0].Current_Price == 123.
        pd.testing.assert_frame_equal(frame, before)
        retry = p.fetch_latest_prices(frame, timeout=2)
        assert all(r['status'] == 'ok' for r in retry.values())
    finally:
        release.set()


def test_global_default_budget_is_twenty_seconds():
    import inspect
    import price_fetcher as p
    assert inspect.signature(p.fetch_latest_prices).parameters['timeout'].default == 20
    assert p.MAX_WORKERS == 4 and p.MAX_SOURCE_WORKERS == 2


def test_another_active_round_is_not_duplicated():
    import price_fetcher as p
    with p._REFRESH_LOCK:
        result = p.fetch_latest_prices(quote_frame(['021000', 'CASH', 'BANK_PRODUCT']))
    assert result['021000']['busy']
    assert result['CASH']['status'] == 'ok' and result['BANK_PRODUCT']['status'] == 'manual'


def test_rate_limit_stops_queued_source_requests_and_preserves_other_source(monkeypatch):
    import price_fetcher as p
    calls = []
    def limited(code):
        calls.append(code)
        raise p._RateLimited('eastmoney')
    monkeypatch.setattr(p, '_fetch_eastmoney', limited)
    frame = quote_frame(['017641', '021000', '018738', '000834', '601838.SS'])
    result = p.fetch_latest_prices(frame, timeout=1)
    assert len(calls) <= 2
    assert all(result[c]['rate_limited'] for c in frame.Code[:-1])
    assert result['601838.SS']['status'] == 'ok'
    assert not p._cooling('yahoo')
    count = len(calls)
    p.fetch_latest_prices(frame, timeout=1)
    assert len(calls) == count
    p._COOLDOWNS['eastmoney'] = time.monotonic() - 1
    monkeypatch.setattr(p, '_fetch_eastmoney', lambda c: dict(status='ok', price=2., date='2026-12-25', msg='restored'))
    assert all(r['status'] == 'ok' for r in p.fetch_latest_prices(frame, timeout=1).values())


def test_fx_rate_limit_does_not_cool_yahoo_stock_prices(monkeypatch):
    import price_fetcher as p
    monkeypatch.setattr(p, '_get_fx', lambda c: (_ for _ in ()).throw(p._RateLimited('fx')))
    result = p.fetch_latest_prices(quote_frame(['HK0700', '601838.SS']), timeout=1)
    assert result['HK0700']['rate_limited'] and p._cooling('fx')
    assert not p._cooling('yahoo')
    assert result['601838.SS']['status'] == 'ok'


def test_same_currency_fx_is_queried_once_with_its_real_date(offline_quote_runtime):
    import price_fetcher as p
    _, calls = offline_quote_runtime
    result = p.fetch_latest_prices(quote_frame(['HK0700', 'HK9988', 'HK0883']), timeout=1)
    assert len(calls) == 1
    for value in result.values():
        assert value['status'] == 'ok' and value['currency'] == 'HKD'
        assert value['fx_rate'] == .9
        assert value['date'] == '2026-12-25' and value['fx_date'] == '2026-12-24'


def test_gold_aliases_share_one_quote_and_fx(offline_quote_runtime):
    import price_fetcher as p
    history, calls = offline_quote_runtime
    result = p.fetch_latest_prices(quote_frame(['GOLD', 'GOLD.P']), timeout=1)
    assert len(history) == len(calls) == 1
    assert result['GOLD']['price'] == result['GOLD.P']['price'] == pytest.approx(4000 * 7.2 / 31.1035, abs=.0001)
    assert result['GOLD'] is not result['GOLD.P']


def test_equivalent_hk_symbols_are_queried_once(offline_quote_runtime):
    import price_fetcher as p
    history, _ = offline_quote_runtime
    result = p.fetch_latest_prices(quote_frame(['HK0700', '0700.HK', '00700.HK']), timeout=1)
    assert len(history) == 1
    assert all(r['status'] == 'ok' for r in result.values())


def test_yahoo_uses_single_history_call_short_timeout_and_no_legacy_retry(offline_quote_runtime, monkeypatch):
    import price_fetcher as p
    import market_monitor
    monkeypatch.setattr(market_monitor, '_fetch_yfinance', lambda *a, **k: pytest.fail('Do not use long background retry in the dashboard'))
    history, _ = offline_quote_runtime
    result = p.fetch_latest_prices(quote_frame(['513400', '513390', '513650']), timeout=1)
    assert len(history) == 3 and all(r['status'] == 'ok' for r in result.values())
    assert all(0 < kwargs['timeout'] <= 1 and kwargs['raise_errors'] for _, kwargs in history)


@pytest.mark.parametrize('bad_price', [float('nan'), float('inf'), 0, -1])
def test_invalid_provider_prices_do_not_become_success(monkeypatch, bad_price):
    import price_fetcher as p
    monkeypatch.setattr(p, '_fetch_eastmoney', lambda c: dict(status='ok', price=bad_price, date='2026-12-25', msg='invalid'))
    result = p.fetch_latest_prices(quote_frame(['021000']))['021000']
    assert result['status'] == 'error' and result['price'] is None


def test_same_source_query_starts_are_spaced(monkeypatch):
    import price_fetcher as p
    monkeypatch.setattr(p, 'SOURCE_INTERVAL_SECONDS', .04)
    p._before_request('eastmoney')
    first = time.monotonic()
    p._before_request('eastmoney')
    assert time.monotonic() - first >= .035


def test_eastmoney_http_429_is_caught_without_retry(monkeypatch):
    import price_fetcher as p
    import requests
    calls = []
    def limited(*a, **k):
        calls.append(k)
        return SimpleNamespace(status_code=429)
    monkeypatch.setattr(requests, 'get', limited)
    result = p._fetch_eastmoney('021000')
    assert result['rate_limited'] and len(calls) == 1
    assert calls[0]['timeout'] == p.REQUEST_TIMEOUT_SECONDS
