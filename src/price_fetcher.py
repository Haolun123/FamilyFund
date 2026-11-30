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
from datetime import date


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
            timeout=10,
        )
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
        return {'price': None, 'date': None, 'status': 'error', 'msg': str(e)}


# ── yfinance ──────────────────────────────────────────────

def _fetch_yf(symbol: str, label: str = '') -> dict:
    """拉取 yfinance 最新收盘价。"""
    try:
        import sys, os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
        from market_monitor import _fetch_yfinance
        series = _fetch_yfinance(symbol, period='5d')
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
        return {'price': None, 'date': None, 'status': 'error', 'msg': str(e)}


def _fetch_gold_cny() -> dict:
    """黄金：GC=F（USD/troy oz）× USD/CNY / 31.1035 → 元/克"""
    try:
        from market_monitor import _fetch_yfinance
        from fx_service import get_exchange_rate
        series = _fetch_yfinance('GC=F', period='5d')
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': 'GC=F 无数据'}
        price_usd_oz = float(series.iloc[-1])
        nav_date = str(series.index[-1])[:10]
        usd_cny = get_exchange_rate('USD', 'CNY')
        if not usd_cny:
            return {'price': None, 'date': None, 'status': 'error', 'msg': '汇率获取失败'}
        price_cny_g = round(price_usd_oz * usd_cny / 31.1035, 4)
        return {
            'price':  price_cny_g,
            'date':   nav_date,
            'status': 'ok',
            'msg':    f'GC=F × USD/CNY / 31.1035',
        }
    except Exception as e:
        return {'price': None, 'date': None, 'status': 'error', 'msg': str(e)}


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
        from market_monitor import _fetch_yfinance
        from fx_service import get_exchange_rate
        series = _fetch_yfinance(symbol, period='5d')
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': f'{symbol} 无数据'}
        price_hkd = float(series.iloc[-1])
        nav_date = str(series.index[-1])[:10]
        try:
            hkd_cny = float(get_exchange_rate('HKD', 'CNY'))
        except Exception as fx_err:
            return {
                'price': None, 'date': None, 'status': 'error',
                'msg': f'{symbol} 汇率获取失败: {fx_err}',
            }
        return {
            'price':    price_hkd,
            'currency': 'HKD',
            'fx_rate':  hkd_cny,
            'date':     nav_date,
            'status':   'ok',
            'msg':      f'{label or symbol} (HKD × {hkd_cny:.4f})',
        }
    except Exception as e:
        return {'price': None, 'date': None, 'status': 'error', 'msg': str(e)}

def _fetch_sap_with_fx() -> dict:
    """SAP.DE：法兰克福股价（EUR）+ EUR/CNY 实时汇率。"""
    try:
        from market_monitor import _fetch_yfinance
        from fx_service import get_exchange_rate
        series = _fetch_yfinance('SAP.DE', period='5d')
        if series is None or series.empty:
            return {'price': None, 'date': None, 'status': 'error', 'msg': 'SAP.DE 无数据'}
        price_eur = float(series.iloc[-1])
        nav_date  = str(series.index[-1])[:10]
        try:
            eur_cny = float(get_exchange_rate('EUR', 'CNY'))
        except Exception as fx_err:
            return {'price': None, 'date': None, 'status': 'error',
                    'msg': f'SAP EUR/CNY 汇率获取失败: {fx_err}'}
        return {
            'price':    price_eur,
            'currency': 'EUR',
            'fx_rate':  eur_cny,
            'date':     nav_date,
            'status':   'ok',
            'msg':      f'SAP.DE (EUR × {eur_cny:.4f})',
        }
    except Exception as e:
        return {'price': None, 'date': None, 'status': 'error', 'msg': str(e)}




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

def fetch_latest_prices(raw_df, data_dir: str = None) -> dict:
    """批量拉取持仓最新价格。

    Args:
        raw_df:   portfolio.csv 的 DataFrame
        data_dir: $FAMILYFUND_DATA 路径，用于读取 yf_symbols.json 区分基金/股票

    Returns:
        {code: {'price', 'date', 'status', 'msg'}, ...}
        status: 'ok' | 'manual' | 'error'
    """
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
    codes = holdings['Code'].unique().tolist()

    results = {}
    for code in codes:
        code = str(code)
        # 6位数字且在 yf_symbols 中 → A股个股，走 yfinance
        if code in EXCHANGE_TRADED_ETFS:
            results[code] = _route(code)
        elif re.match(r'^\d{6}$', code) and code in yf_map:
            results[code] = _fetch_yf(yf_map[code], f'A股 {code}')
        else:
            results[code] = _route(code)
    return results
