"""price_fetcher.py — 一键刷新净值，按 Code 格式路由到各数据源。

支持：
- 指定场内ETF（513400/513390/513650）→ yfinance交易所收盘价，包含场内溢价
- 其他6位纯数字 → 天天基金 API（国内公募基金）
- *.SS / *.SZ → yfinance（A股个股）
- HK* → yfinance（港股，转换为 XXXX.HK 格式）
- GOLD / GOLD.P → yfinance GC=F + USD/CNY 换算（元/克）
- SAP.DE → yfinance SAP.DE（法兰克福，EUR）用于价格刷新；基本面另走 yf_symbols.json 中的 SAP ADR
- CASH → 固定 1.0
- 其他 → 无法自动，返回 manual 状态

返回结构：
    {
        code: {
            'price':  float | None,
            'date':   str | None,   # YYYY-MM-DD
            'status': 'ok' | 'manual' | 'error',
            'msg':    str,          # 状态说明
        }
    }
"""

import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, Future, wait, FIRST_COMPLETED
from datetime import date


REFRESH_BUDGET_SECONDS = 20.0
REQUEST_TIMEOUT_SECONDS = 5.0
MAX_WORKERS = 4
MAX_SOURCE_WORKERS = 2
SOURCE_INTERVAL_SECONDS = 0.25
RATE_LIMIT_COOLDOWN_SECONDS = 60.0

# One bounded pool per process. No executor context manager: its exit would
# wait for running I/O and defeat the UI deadline. Workers never touch drafts.
_EXECUTOR = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix='fund-quotes')
_REFRESH_LOCK = threading.Lock()
_CONTROL_LOCK = threading.Lock()
_BACKGROUND = set()
_COOLDOWNS = {}
_NEXT_REQUEST = {}
_LOCAL = threading.local()


class _BudgetExpired(Exception):
    pass


class _RateLimited(Exception):
    def __init__(self, source):
        self.source = source


def _error(msg, **extra):
    return dict(price=None, date=None, status='error', msg=msg, **extra)


def _cooling(source):
    with _CONTROL_LOCK:
        return _COOLDOWNS.get(source, 0) > time.monotonic()


def _mark_limited(source):
    with _CONTROL_LOCK:
        _COOLDOWNS[source] = time.monotonic() + RATE_LIMIT_COOLDOWN_SECONDS


def _is_rate_limit(exc):
    text = str(exc).lower()
    return '429' in text or 'too many requests' in text or 'ratelimit' in type(exc).__name__.lower()


class _Batch:
    def __init__(self, deadline):
        self.deadline = deadline
        self.cancelled = threading.Event()
        self.cache = {}
        self.lock = threading.Lock()

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if self.cancelled.is_set() or remaining <= 0:
            raise _BudgetExpired()
        return remaining

    def cached(self, key, fetch):
        # Single flight, including failures, for shared stock quotes and FX.
        with self.lock:
            owner = key not in self.cache
            future = self.cache.setdefault(key, Future())
        if owner:
            try:
                future.set_result(fetch())
            except Exception as exc:
                future.set_exception(exc)
        return future.result(timeout=self.remaining())


def _before_request(source):
    batch = getattr(_LOCAL, 'batch', None)
    remaining = batch.remaining() if batch else REQUEST_TIMEOUT_SECONDS
    with _CONTROL_LOCK:
        now = time.monotonic()
        if _COOLDOWNS.get(source, 0) > now:
            raise _RateLimited(source)
        delay = max(0.0, _NEXT_REQUEST.get(source, 0) - now)
        if delay >= remaining:
            raise _BudgetExpired()
        _NEXT_REQUEST[source] = now + delay + SOURCE_INTERVAL_SECONDS
    if delay:
        if batch:
            if batch.cancelled.wait(delay):
                raise _BudgetExpired()
        else:
            time.sleep(delay)
    if _cooling(source):
        raise _RateLimited(source)
    return min(REQUEST_TIMEOUT_SECONDS, batch.remaining()) if batch else REQUEST_TIMEOUT_SECONDS


def _failure(exc, source):
    if isinstance(exc, _RateLimited) or _is_rate_limit(exc):
        source = exc.source if isinstance(exc, _RateLimited) else source
        _mark_limited(source)
        return _error('数据源限流，已暂停查询；请稍后刷新或手动填写。',
                      rate_limited=True, rate_limit_source=source)
    if isinstance(exc, (_BudgetExpired, TimeoutError)):
        return _error('本轮等待已结束，请手动填写。', timed_out=True)
    return _error('报价查询失败，请手动填写。')


def _quote_series(symbol):
    def fetch():
        import pandas as pd
        import yfinance as yf
        try:
            timeout = _before_request('yahoo')
            # A per-ticker history call avoids download's shared result state
            # and nested worker pools. No 30/60-second retry in this UI path.
            frame = yf.Ticker(symbol).history(period='5d', auto_adjust=True,
                actions=False, timeout=timeout, raise_errors=True)
        except Exception as exc:
            if _is_rate_limit(exc):
                _mark_limited('yahoo')
                raise _RateLimited('yahoo') from exc
            raise
        if frame is None or frame.empty:
            return None
        series = pd.to_numeric(frame['Close'], errors='coerce')
        series = series[series.map(lambda v: math.isfinite(float(v)) and float(v) > 0)]
        return series if not series.empty else None
    batch = getattr(_LOCAL, 'batch', None)
    return batch.cached(('quote', symbol), fetch) if batch else fetch()


def _get_fx(currency):
    def fetch():
        import requests
        from fx_service import FX_API_URL
        response = requests.get(FX_API_URL + '/latest',
            params={'from': currency, 'to': 'CNY'}, timeout=_before_request('fx'))
        if response.status_code == 429:
            _mark_limited('fx')
            raise _RateLimited('fx')
        response.raise_for_status()
        value = response.json()
        rate = float(value['rates']['CNY'])
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError('invalid FX')
        return rate, str(value.get('date') or '')[:10]
    batch = getattr(_LOCAL, 'batch', None)
    return batch.cached(('fx', currency), fetch) if batch else fetch()


EXCHANGE_TRADED_ETFS = {
    '513400': '513400.SS',  # 道指ETF
    '513390': '513390.SS',  # 纳指100ETF博时
    '513650': '513650.SS',  # 标普500ETF南方
}


def stamp_quote_dates(frame, results):
    """Record provider dates bound to the draft's matching price and FX values."""
    frame = frame.copy()
    for col in ['Price_Date', 'Price_Date_Value', 'FX_Date', 'FX_Date_Value']:
        if col not in frame:
            frame[col] = ''
        # CSV inference makes numeric bindings and all-empty dates float64.
        # Permit text updates without changing existing values or missingness.
        frame[col] = frame[col].astype(object)
    for i, row in frame.iterrows():
        result = results.get(str(row['Code']), {})
        if result.get('status') != 'ok':
            continue
        if result.get('price') is not None and math.isclose(float(row['Current_Price']), float(result['price']), rel_tol=1e-10):
            frame.at[i, 'Price_Date'] = str(result.get('date') or '')[:10]
            frame.at[i, 'Price_Date_Value'] = str(row['Current_Price'])
        if result.get('fx_date') and result.get('fx_rate') and math.isclose(float(row['Exchange_Rate']), float(result['fx_rate']), rel_tol=1e-10):
            frame.at[i, 'FX_Date'] = str(result['fx_date'])[:10]
            frame.at[i, 'FX_Date_Value'] = str(row['Exchange_Rate'])
    return frame


# ── 天天基金 ──────────────────────────────────────────────

def lookup_fund_name(code: str) -> str | None:
    """通过天天基金搜索接口查询基金名称（用于新建仓验证）。

    Returns:
        基金名称字符串，或 None（查询失败 / 无精确匹配）
    """
    try:
        import requests
        url = (
            f'https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx'
            f'?callback=&m=1&key={code}'
        )
        r = requests.get(
            url,
            headers={'Referer': 'https://fund.eastmoney.com/'},
            timeout=5,
        )
        datas = r.json().get('Datas', [])
        for d in datas:
            if d.get('CODE') == code:
                return d.get('NAME')
        return None
    except Exception:
        return None


def _fetch_eastmoney(code: str) -> dict:
    """拉取天天基金最新净值。"""
    try:
        import requests
        url = (
            f'https://api.fund.eastmoney.com/f10/lsjz'
            f'?fundCode={code}&pageIndex=1&pageSize=1'
        )
        r = requests.get(
            url,
            headers={'Referer': 'https://fund.eastmoney.com/'},
            timeout=_before_request('eastmoney'),
        )
        if r.status_code == 429:
            _mark_limited('eastmoney')
            raise _RateLimited('eastmoney')
        if not r.ok:
            return {'price': None, 'date': None, 'status': 'error', 'msg': f'HTTP {r.status_code}'}
        lst = r.json().get('Data', {}).get('LSJZList', [])
        if not lst:
            return {'price': None, 'date': None, 'status': 'error', 'msg': '无净值数据'}
        item = lst[0]
        return {
            'price':  float(item['DWJZ']),
            'date':   item.get('FSRQ', ''),
            'status': 'ok',
            'msg':    '天天基金',
        }
    except Exception as e:
        return _failure(e, 'eastmoney')


# ── yfinance ──────────────────────────────────────────────

def _fetch_yf(symbol: str, label: str = '') -> dict:
    """拉取 yfinance 最新收盘价。"""
    try:
        series = _quote_series(symbol)
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': f'{symbol} 无数据'}
        price = float(series.iloc[-1])
        nav_date = str(series.index[-1])[:10]
        return {
            'price':  price,
            'date':   nav_date,
            'status': 'ok',
            'msg':    label or symbol,
        }
    except Exception as e:
        return _failure(e, 'yahoo')


def _fetch_gold_cny() -> dict:
    """黄金：GC=F（USD/troy oz）× USD/CNY / 31.1035 → 元/克"""
    try:
        series = _quote_series('GC=F')
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': 'GC=F 无数据'}
        price_usd_oz = float(series.iloc[-1])
        nav_date = str(series.index[-1])[:10]
        usd_cny, fx_date = _get_fx('USD')
        if not usd_cny:
            return {'price': None, 'date': None, 'status': 'error', 'msg': '汇率获取失败'}
        price_cny_g = round(price_usd_oz * usd_cny / 31.1035, 4)
        return {
            'price':  price_cny_g,
            'date':   nav_date,
            'status': 'ok',
            'fx_date': fx_date,
            'msg':    f'GC=F × USD/CNY / 31.1035',
        }
    except Exception as e:
        return _failure(e, 'yahoo')


def _fetch_hk_with_fx(symbol: str, label: str = '') -> dict:
    """港股：拉港币股价 + HKD/CNY 汇率，让 dashboard 写入 Currency=HKD 模式。

    返回:
        {
            'price':    float (HKD 原始股价),
            'currency': 'HKD',
            'fx_rate':  float (HKD/CNY),
            'date':     str,
            'status':   'ok' | 'error',
            'msg':      str,
        }
    """
    try:
        series = _quote_series(symbol)
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': f'{symbol} 无数据'}
        price_hkd = float(series.iloc[-1])
        nav_date = str(series.index[-1])[:10]
        try:
            hkd_cny, fx_date = _get_fx('HKD')
        except Exception as fx_err:
            return _failure(fx_err, 'fx')
        return {
            'price':    price_hkd,
            'currency': 'HKD',
            'fx_rate':  hkd_cny,
            'date':     nav_date,
            'fx_date':  fx_date,
            'status':   'ok',
            'msg':      f'{label or symbol} (HKD × {hkd_cny:.4f})',
        }
    except Exception as e:
        return _failure(e, 'yahoo')

def _fetch_sap_with_fx() -> dict:
    """SAP.DE：法兰克福股价（EUR）+ EUR/CNY 实时汇率。"""
    try:
        series = _quote_series('SAP.DE')
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': 'SAP.DE 无数据'}
        price_eur = float(series.iloc[-1])
        nav_date  = str(series.index[-1])[:10]
        try:
            eur_cny, fx_date = _get_fx('EUR')
        except Exception as fx_err:
            return _failure(fx_err, 'fx')
        return {
            'price':    price_eur,
            'currency': 'EUR',
            'fx_rate':  eur_cny,
            'date':     nav_date,
            'fx_date':  fx_date,
            'status':   'ok',
            'msg':      f'SAP.DE (EUR × {eur_cny:.4f})',
        }
    except Exception as e:
        return _failure(e, 'yahoo')




def _route(code: str) -> dict:
    """单个 Code 路由到对应数据源。"""
    # 现金：固定 1.0
    if code == 'CASH':
        return {'price': 1.0, 'date': date.today().isoformat(), 'status': 'ok', 'msg': '固定'}

    # 黄金
    if code in ('GOLD', 'GOLD.P'):
        return _fetch_gold_cny()

    # 场内成交价格优先，不能用基金单位净值替代可交易市值。
    if code in EXCHANGE_TRADED_ETFS:
        return _fetch_yf(EXCHANGE_TRADED_ETFS[code], f'场内ETF {code}')

    # 6位纯数字 → 国内公募基金（天天基金）
    if re.match(r'^\d{6}$', code):
        return _fetch_eastmoney(code)

    # A股个股（6位数字.SS / .SZ）
    if re.match(r'^\d{6}\.(SS|SZ)$', code, re.IGNORECASE):
        return _fetch_yf(code, f'A股 {code}')

    # 港股（HK + 数字 → 0700.HK 格式）
    if re.match(r'^HK\d+$', code, re.IGNORECASE):
        hk_num = code[2:].lstrip('0') or '0'
        hk_sym = hk_num.zfill(4) + '.HK'
        return _fetch_hk_with_fx(hk_sym, f'港股 {hk_sym}')

    # 港股（XXXX.HK 格式直接传入，如 0700.HK / 00883.HK）
    if re.match(r'^\d+\.HK$', code, re.IGNORECASE):
        return _fetch_hk_with_fx(code, f'港股 {code}')

    # SAP：价格用法兰克福 SAP.DE（EUR）+ EUR/CNY 汇率
    if code == 'SAP.DE':
        return _fetch_sap_with_fx()

    # 无法自动拉取（固定收益等）
    return {
        'price':  None,
        'date':   None,
        'status': 'manual',
        'msg':    '需手动填写',
    }


# ── 公开 API ──────────────────────────────────────────────

def _job_key(code, yf_map):
    if code in ('GOLD', 'GOLD.P'):
        return 'yahoo', 'GC=F', 'gold'
    if code in EXCHANGE_TRADED_ETFS:
        return 'yahoo', EXCHANGE_TRADED_ETFS[code], 'stock'
    if re.fullmatch(r'\d{6}', code):
        return ('yahoo', yf_map[code], 'stock') if code in yf_map else ('eastmoney', code, 'fund')
    if re.fullmatch(r'\d{6}\.(SS|SZ)', code, re.IGNORECASE):
        return 'yahoo', code.upper(), 'stock'
    if re.fullmatch(r'HK\d+', code, re.IGNORECASE) or re.fullmatch(r'\d+\.HK', code, re.IGNORECASE):
        number = code[2:] if code.upper().startswith('HK') else code[:-3]
        return 'yahoo', (number.lstrip('0') or '0').zfill(4) + '.HK', 'HKD'
    if code == 'SAP.DE':
        return 'yahoo', code, 'EUR'
    return None


def _worker(batch, code, yf_map, source):
    _LOCAL.batch = batch
    try:
        batch.remaining()
        if re.fullmatch(r'\d{6}', code) and code not in EXCHANGE_TRADED_ETFS and code in yf_map:
            result = _fetch_yf(yf_map[code], f'A股 {code}')
        else:
            result = _route(code)
        if result.get('status') == 'ok':
            values = [result.get('price')]
            if result.get('currency'):
                values.append(result.get('fx_rate'))
            if any(v is None or not math.isfinite(float(v)) or float(v) <= 0 for v in values):
                result = _error('报价或汇率无效，请手动填写。')
        limited_source = result.get('rate_limit_source', source)
        if result.get('rate_limited') and not _cooling(limited_source):
            _mark_limited(limited_source)
    except Exception as exc:
        result = _failure(exc, source)
    finally:
        del _LOCAL.batch
    return time.monotonic(), result


def fetch_latest_prices(raw_df, data_dir: str = None, *, timeout: float = REFRESH_BUDGET_SECONDS) -> dict:
    """有界并发拉取持仓，整轮默认等待20秒；迟到结果只丢弃不回写。

    Args:
        raw_df:   portfolio.csv 的 DataFrame
        data_dir: $FAMILYFUND_DATA 路径，用于读取 yf_symbols.json 区分基金/股票
        timeout: 整轮等待预算，含排队时间；请求自身最多5秒，不自动重试

    Returns:
        {code: {'price', 'date', 'status', 'msg'}, ...}
        status: 'ok' | 'manual' | 'error'
    """
    global _BACKGROUND
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('timeout必须为有限正数')
    deadline = time.monotonic() + timeout
    if raw_df is None or raw_df.empty:
        return {}
    # 读取 yf_symbols 映射，有映射的 6位数字代码视为股票而非基金
    yf_map = {}
    if data_dir:
        try:
            from fundamentals import load_yf_symbols, get_yf_symbol
            raw = load_yf_symbols(data_dir)
            # 提取 code → yf_symbol 映射（排除内部 key）
            yf_map = {
                k: get_yf_symbol(raw, k)
                for k in raw
                if not k.startswith('_') and get_yf_symbol(raw, k)
            }
        except Exception:
            pass

    latest_date = raw_df['Date'].max()
    holdings = raw_df[raw_df['Date'] == latest_date]
    codes = list(dict.fromkeys(str(code) for code in holdings['Code']))

    results, jobs = {}, {}
    for code in codes:
        key = _job_key(code, yf_map)
        if key:
            jobs.setdefault(key, []).append(code)
        else:
            results[code] = _route(code)
    if not jobs:
        return results

    def finish(key, result):
        for code in jobs[key]:
            results[code] = dict(result)

    busy = _error('已有净值请求尚未结束，本次没有重复查询；请稍后刷新或手动填写。', busy=True)
    if not _REFRESH_LOCK.acquire(blocking=False):
        for key in jobs:
            finish(key, busy)
        return {code: results[code] for code in codes}
    batch = _Batch(deadline)
    active, todo = {}, list(jobs)
    try:
        _BACKGROUND = {future for future in _BACKGROUND if not future.done()}
        if _BACKGROUND:
            for key in jobs:
                finish(key, busy)
            return {code: results[code] for code in codes}
        while todo or active:
            if time.monotonic() >= deadline:
                break
            for key in list(todo):
                if _cooling(key[0]):
                    todo.remove(key)
                    finish(key, _error('数据源正在冷却，请稍后刷新或手动填写。', rate_limited=True))
                    continue
                if len(active) >= MAX_WORKERS:
                    break
                if sum(k[0] == key[0] for k in active.values()) >= MAX_SOURCE_WORKERS:
                    continue
                todo.remove(key)
                active[_EXECUTOR.submit(_worker, batch, jobs[key][0], yf_map, key[0])] = key
            if not active:
                break
            done, _ = wait(active, timeout=max(0, deadline - time.monotonic()), return_when=FIRST_COMPLETED)
            for future in done:
                key = active.pop(future)
                finished, result = future.result()
                if finished <= deadline:
                    finish(key, result)
        # Accept completions that met the deadline even if the collector itself
        # was briefly descheduled. Never wait for a late future here.
        for future, key in active.items():
            if future.done() and not future.cancelled():
                finished, result = future.result()
                if finished <= deadline:
                    finish(key, result)
        for key, aliases in jobs.items():
            if aliases[0] not in results:
                finish(key, _error(f'本轮{timeout:g}秒等待已结束，请手动填写。', timed_out=True))
        return {code: results[code] for code in codes}
    finally:
        batch.cancelled.set()
        for future in active:
            future.cancel()
        _BACKGROUND = {future for future in active if not future.done()}
        _REFRESH_LOCK.release()
