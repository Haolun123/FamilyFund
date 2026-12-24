"""Daily valuations with explicit dates, genuine percentiles and research conditions."""
from __future__ import annotations
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from push_manifest import atomic_json

BJT = ZoneInfo('Asia/Shanghai')

def _number(value, positive=False):
    try:
        value = float(value)
        return value if math.isfinite(value) and (not positive or value > 0) else None
    except (TypeError, ValueError):
        return None

def load_token(data_dir):
    import os
    token = os.environ.get('LIXINGER_TOKEN', '').strip()
    if token:
        return token
    try:
        return json.loads((Path(data_dir)/'config/lixinger_config.json').read_text()).get('token', '').strip()
    except (OSError, ValueError):
        return ''

def _lixinger(item, token, as_of):
    import requests
    symbol = item['quote_symbol']
    if symbol.endswith('.HK'):
        market, code = 'hk', symbol[:-3].zfill(5)
    elif symbol.endswith(('.SS', '.SZ')) and '银行' not in item['name']:
        market, code = 'cn', symbol[:-3]
    else:
        return None
    if not token:
        return None
    fields = ['sp', 'pe_ttm', 'pb', 'ps_ttm', 'dyr'] + [k+'.y5.cvpos' for k in ('pe_ttm','pb','ps_ttm')]
    payload = {'token':token, 'stockCodes':[code], 'startDate':(as_of-timedelta(days=21)).isoformat(),
               'endDate':as_of.isoformat(), 'limit':1, 'metricsList':fields}
    response = requests.post('https://open.lixinger.com/api/'+market+'/company/fundamental/non_financial', json=payload, timeout=15)
    response.raise_for_status()
    body=response.json()
    if body.get('code') != 1:
        return None
    rows=[r for r in body.get('data',[]) if str(r.get('date',''))[:10] <= as_of.isoformat()]
    if not rows:
        return None
    row=max(rows,key=lambda r:r['date'])
    if _number(row.get('sp'),True) is None:
        return None
    result={'price':_number(row['sp'],True), 'quote_date':row['date'][:10], 'currency':item['currency'],
            'source':'理杏仁', 'valuation_basis':'数据商TTM/账面权益口径', 'dividend_yield':_number(row.get('dyr')),
            'roe':None, 'percentile_basis':'理杏仁真实5年估值分位'}
    for key,field in [('pe','pe_ttm'),('pb','pb'),('ps','ps_ttm')]:
        result[key]=_number(row.get(field),True)
        pct=_number(row.get(field+'.y5.cvpos'))
        result[key+'_pct']=pct*100 if result[key] and pct is not None and 0<=pct<=1 else None
    return result

def _eastmoney(item, as_of):
    if not item['quote_symbol'].endswith(('.SS','.SZ')):
        return None
    import akshare as ak
    import pandas as pd
    frame=ak.stock_value_em(symbol=item['quote_symbol'][:-3])
    if frame is None or frame.empty:
        return None
    frame['数据日期']=pd.to_datetime(frame['数据日期'])
    frame=frame[frame['数据日期']<=pd.Timestamp(as_of)].sort_values('数据日期')
    if frame.empty:
        return None
    latest=frame.iloc[-1]
    window=frame[frame['数据日期']>=pd.Timestamp(as_of)-pd.Timedelta(days=365*5)]
    if window.empty:
        return None
    result={'price':_number(latest.get('当日收盘价'),True), 'quote_date':latest['数据日期'].strftime('%Y-%m-%d'),
            'currency':'CNY','source':'东方财富/akshare','valuation_basis':'数据商TTM/账面权益口径',
            'dividend_yield':None,'roe':None,'percentile_basis':'估值历史窗口 '+window['数据日期'].iloc[0].strftime('%Y-%m-%d')+'起'}
    for key,candidates in [('pe',['PE(TTM)']),('pb',['市净率']),('ps',['PS(TTM)','市销率'])]:
        column=next((c for c in candidates if c in frame),None)
        result[key]=_number(latest.get(column),True) if column else None
        values=[_number(v,True) for v in window[column]] if column else []
        values=[v for v in values if v is not None]
        result[key+'_pct']=sum(v<=result[key] for v in values)/len(values)*100 if result[key] and len(values)>=30 else None
    return result if result['price'] else None

def _yahoo(item, as_of):
    import yfinance as yf
    ticker=yf.Ticker(item['quote_symbol'])
    history=ticker.history(start=(as_of-timedelta(days=21)).isoformat(),end=(as_of+timedelta(days=1)).isoformat(),auto_adjust=False,timeout=15)
    if history is None or history.empty:
        return None
    history=history[history.index.date<=as_of]
    history=history[history['Close'].map(lambda v:_number(v,True) is not None)]
    if history.empty:
        return None
    info=ticker.info or {}
    if info.get('currency')!=item['currency']:
        return None
    price=float(history['Close'].iloc[-1])
    quote_price=_number(info.get('regularMarketPrice') or info.get('currentPrice'),True)
    scale=price/quote_price if quote_price else None
    result={'price':price,'quote_date':history.index[-1].date().isoformat(),'currency':item['currency'],
            'source':'Yahoo','valuation_basis':'Yahoo倍数按该收盘价等比例换算；非研报正常化盈利',
            'dividend_yield':_number(info.get('dividendYield')),'roe':_number(info.get('returnOnEquity')),
            'percentile_basis':'本系统累积估值样本；非5年分位'}
    if result['dividend_yield'] is not None:
        result['dividend_yield'] = result['dividend_yield']/100/scale if scale else None
    if info.get('mostRecentQuarter'):
        result['financial_as_of']=datetime.fromtimestamp(info['mostRecentQuarter'],timezone.utc).date().isoformat()
    for key,field in [('pe','trailingPE'),('pb','priceToBook'),('ps','priceToSalesTrailing12Months')]:
        value=_number(info.get(field),True)
        result[key]=value*scale if value is not None and scale is not None else None
        result[key+'_pct']=None
    return result

def _load_records(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError,ValueError):
        return {}

def collect_positions(manifest,data_dir,as_of=None):
    as_of=as_of or (datetime.now(BJT).date()-timedelta(days=1))
    data_dir=Path(data_dir);path=data_dir/'cache/daily_positions.json';snapshots=data_dir/'cache/daily_valuation_history.json'
    records,histories=_load_records(path),_load_records(snapshots);token=load_token(data_dir)
    for item in manifest['items']:
        result=None
        for provider in (_lixinger,_eastmoney,_yahoo):
            try:
                result=provider(item,token,as_of) if provider is _lixinger else provider(item,as_of)
            except Exception:
                result=None
            if result:
                break
        if not result:
            if item['quote_symbol'] in records:
                records[item['quote_symbol']]['using_cache']=True
                atomic_json(path,records)
            continue
        symbol=item['quote_symbol'];result['fetched_at']=datetime.now(timezone.utc).isoformat();result['using_cache']=False
        # Persist core prices before optional enrichment can reach the stage deadline.
        records[symbol]=result;atomic_json(path,records)
        if result['source']!='Yahoo':
            try:
                extra=_yahoo(item,as_of)
            except Exception:
                extra=None
            if extra:
                if result.get('roe') is None and extra.get('roe') is not None:
                    result.update(roe=extra['roe'],roe_source='Yahoo',financial_as_of=extra.get('financial_as_of'))
                if result.get('dividend_yield') is None and extra.get('quote_date')==result['quote_date']:
                    result.update(dividend_yield=extra.get('dividend_yield'),dividend_yield_source='Yahoo')
        prior=[r for r in histories.get(symbol,[]) if r.get('source')==result['source'] and r.get('quote_date')!=result['quote_date']]
        prior.append({k:result.get(k) for k in ('quote_date','source','pe','pb','ps')});prior.sort(key=lambda r:r['quote_date']);prior=prior[-2600:]
        if result['source']=='Yahoo':
            for key in ('pe','pb','ps'):
                values=[_number(r.get(key),True) for r in prior];values=[v for v in values if v is not None]
                if result.get(key) and len(values)>=30:
                    result[key+'_pct']=sum(v<=result[key] for v in values)/len(values)*100
            result['percentile_basis']=f"本系统{len(prior)}个交易日样本（{prior[0]['quote_date']}起）；非5年分位"
        records[symbol]=result;histories[symbol]=prior
        atomic_json(path,records);atomic_json(snapshots,histories)
    return positions_from_cache(manifest,data_dir,as_of)

def positions_from_cache(manifest,data_dir,as_of=None):
    as_of=as_of or (datetime.now(BJT).date()-timedelta(days=1));records=_load_records(Path(data_dir)/'cache/daily_positions.json');result=[]
    for item in manifest['items']:
        quote=records.get(item['quote_symbol'],{})
        if quote.get('currency')!=item['currency'] or str(quote.get('quote_date',''))>as_of.isoformat():
            quote={}
        if quote:
            try:
                if datetime.fromisoformat(quote['fetched_at']).astimezone(BJT).date()!=datetime.now(BJT).date():
                    quote={**quote,'using_cache':True}
            except (ValueError,KeyError):
                quote={**quote,'using_cache':True}
        result.append({'item':item,'quote':quote})
    return result

def _clean(text):
    return str(text or '').replace('\n',' ').replace(chr(96),'').replace('*','').replace('>','').strip()

def _fmt(value,suffix='',digits=2):
    value=_number(value)
    return '暂无' if value is None else f'{value:.{digits}f}'+suffix

def sync_footer(status):
    commit=str(status.get('manifest_commit') or '')[:8] or '未取得';committed=status.get('manifest_committed_at') or '未取得'
    synced=status.get('synchronized_at') or '未成功同步';prefix='⚠️ 同步失败，使用有效旧版；' if status.get('status')!='ok' else ''
    return f"> {prefix}清单提交：{committed} · {commit}\n> 持仓截至：{status.get('holdings_as_of','未知')}；同步成功：{synced}"

def format_positions(rows,sync_status):
    blocks=['📋 **持仓个股每日估值**\n> 最新已完成交易日报价；分位不是收益概率，价格条件不是交易指令。']
    for row in rows:
        item,quote=row['item'],row['quote'];block=[f"**{_clean(item['name'])}（{_clean(item['code'])}）**"]
        block.append(f"> 收盘价 {_fmt(quote.get('price'))} {item['currency']} · 行情日期 {quote.get('quote_date') or '暂无'} · {_clean(quote.get('source') or '数据不可用')}")
        if quote.get('using_cache'):block.append('> ⚠️ 本次未取得新报价，使用缓存；采集 '+str(quote.get('fetched_at') or '日期未知'))
        metrics=[f"{label} {_fmt(quote.get(key),'倍')}（分位 {_fmt(quote.get(key+'_pct'),'%',1)}）" for key,label in [('pe','PE TTM'),('pb','PB'),('ps','PS TTM')]]
        block.append('> '+'；'.join(metrics));block.append('> 分位口径：'+_clean(quote.get('percentile_basis') or '无可靠历史数据，不使用价格分位代理'))
        block.append('> 盈利口径：'+_clean(quote.get('valuation_basis') or '暂无'))
        dyr=_number(quote.get('dividend_yield'));roe=_number(quote.get('roe'))
        block.append(f"> 股息率 {_fmt(dyr*100 if dyr is not None else None,'%')}（{quote.get('dividend_yield_source') or quote.get('source') or '暂无'}）；ROE {_fmt(roe*100 if roe is not None else None,'%')}（{quote.get('roe_source') or quote.get('source') or '暂无'}，报表截至 {quote.get('financial_as_of') or '未提供'}）")
        block.append(f"> 决策：{_clean(item.get('action'))}；执行：{_clean(item.get('execution')) or '未设安排'}")
        block.append('> 买入/加仓：'+(_clean(item.get('add_rule')) or '未设固定价格'))
        block.append('> 减持/退出复核：'+(_clean(item.get('exit_rule')) or '未设固定价格'))
        for condition in item.get('price_conditions',[]):
            low,high,price=condition.get('low'),condition.get('high'),quote.get('price')
            reach=price is not None and (low is None or price>=low) and (high is None or price<=high)
            distance=(price/high-1)*100 if price is not None and high else None
            state='价格条件达到，仍待完整复核' if reach else '价格条件未达到/无法判断'
            block.append(f"> {_clean(condition['label'])}：{state}；距上沿 {_fmt(distance,'%')}（当前价/上沿−1）")
        for ref in item.get('price_references',[]):
            block.append('> 研究参考（非交易条件）：'+_clean(ref.get('text'))+' · '+_clean(ref.get('date')))
        if item.get('valuation_note'):block.append('> '+_clean(item['valuation_note']))
        block.append(f"> 研报更新 {item.get('research_date') or '未登记'}；研报财务截至 {item.get('research_financial_as_of') or '未登记'}")
        blocks.append('\n'.join(block))
    blocks.append('> 各市场休市沿用最近交易日；旧报价不标为今日实时价格。\n'+sync_footer(sync_status))
    return '\n\n'.join(blocks)

def format_dividend(data):
    if not data or data.get('status')!='ok':return '**红利低波ETF（512890）**\n> 估值暂不可用，其他栏目继续推送。'
    index=data.get('index',{});lines=['**红利低波ETF（512890）· 中证红利低波动指数（H30269）**',f"> 指数日期 {index.get('date','暂无')}；理杏仁5年分位；指数估值非ETF溢价。"]
    for key,label,pct in [('dyr','股息率','dyr_pct5'),('pb','PB','pb_pct5'),('spread','股息率−中国10Y国债利差','spread_pct5')]:
        value=_number(index.get(key));percentile=_number(index.get(pct))
        if key!='pb' and value is not None:value*=100
        lines.append(f"> {label} {_fmt(value,'倍' if key=='pb' else '%')}；5年分位 {_fmt(percentile*100 if percentile is not None else None,'%',1)}")
    rfr=_number(index.get('risk_free_rate'));vol=_number(index.get('vol3y'));drawdown=_number(index.get('max_dd'))
    lines.append(f"> 中国10Y国债 {_fmt(rfr*100 if rfr is not None else None,'%')}，日期 {index.get('bond_date') or '未提供'}；日期不一致时仅交叉参考。")
    lines.append(f"> 3年年化波动 {_fmt(vol*100 if vol is not None else None,'%',1)}；历史最大回撤 {_fmt(drawdown*100 if drawdown is not None else None,'%',1)}")
    lines.append('> 股息率/利差分位高通常补偿较多；PB分位高通常较贵，不合成为交易指令。')
    lines.append('> 南方标普红利低波50（515450／008163）：指数估值暂缺，不借用H30269。')
    if data.get('using_cache'):lines.append('> ⚠️ 使用缓存；采集 '+str(data.get('updated') or '未知'))
    return '\n'.join(lines)
