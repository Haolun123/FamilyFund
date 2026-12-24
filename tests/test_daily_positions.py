import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import pandas as pd
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import daily_positions as dp

def item(symbol='9633.HK',currency='HKD'):
    return {'name':'农夫山泉','code':'HK9633','quote_symbol':symbol,'currency':currency,'price_conditions':[]}

def test_lixinger_percentiles_are_real_and_zero_is_preserved(monkeypatch):
    def post(url,json,timeout):
        assert json['endDate']=='2026-12-23' and json['stockCodes']==['09633']
        return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'code':1,'data':[{'date':'2026-12-23T00:00:00+08:00','sp':40,'pe_ttm':20,'pb':10,'ps_ttm':8,'pe_ttm.y5.cvpos':0,'pb.y5.cvpos':.5,'ps_ttm.y5.cvpos':.8,'dyr':.02}]})
    monkeypatch.setattr('requests.post',post)
    q=dp._lixinger(item(),'dummy',date(2026,12,23))
    assert q['pe_pct']==0 and q['pb_pct']==50 and q['ps_pct']==80
    assert q['dividend_yield']==.02

def test_negative_pe_is_not_a_cheap_percentile(monkeypatch):
    monkeypatch.setattr('requests.post',lambda *a,**k:SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'code':1,'data':[{'date':'2026-12-23','sp':40,'pe_ttm':-2,'pe_ttm.y5.cvpos':0}]}))
    q=dp._lixinger(item(),'dummy',date(2026,12,23));assert q['pe'] is q['pe_pct'] is None

def test_yahoo_uses_completed_close_and_correct_dividend_unit(monkeypatch):
    hist=pd.DataFrame({'Close':[80,999]},index=pd.to_datetime(['2026-12-23','2026-12-24']))
    ticker=SimpleNamespace(history=lambda **kw:hist,info={'currency':'EUR','regularMarketPrice':100,'trailingPE':10,'priceToBook':2,'priceToSalesTrailing12Months':5,'dividendYield':2.5})
    monkeypatch.setitem(sys.modules,'yfinance',SimpleNamespace(Ticker=lambda symbol:ticker))
    q=dp._yahoo(item('SAP.DE','EUR'),date(2026,12,23))
    assert q['price']==80 and q['quote_date']=='2026-12-23'
    assert q['pe']==8 and q['ps']==4 and q['dividend_yield']==.03125
    assert q['pe_pct'] is None

def test_adr_currency_mismatch_is_rejected(monkeypatch):
    ticker=SimpleNamespace(history=lambda **kw:pd.DataFrame({'Close':[100]},index=pd.to_datetime(['2026-12-23'])),info={'currency':'USD'})
    monkeypatch.setitem(sys.modules,'yfinance',SimpleNamespace(Ticker=lambda symbol:ticker))
    assert dp._yahoo(item('SAP.DE','EUR'),date(2026,12,23)) is None

def test_new_short_snapshot_series_is_not_five_year_percentile(tmp_path,monkeypatch):
    monkeypatch.setattr(dp,'load_token',lambda _: '')
    monkeypatch.setattr(dp,'_lixinger',lambda *a:None);monkeypatch.setattr(dp,'_eastmoney',lambda *a:None)
    monkeypatch.setattr(dp,'_yahoo',lambda *a:{'price':40,'currency':'HKD','quote_date':'2026-12-23','source':'Yahoo','pe':20,'pb':10,'ps':8,'pe_pct':None,'pb_pct':None,'ps_pct':None})
    rows=dp.collect_positions({'items':[item()]},tmp_path,date(2026,12,23))
    assert rows[0]['quote']['pe_pct'] is None
    assert '非5年' in rows[0]['quote']['percentile_basis']

def test_future_cache_or_unlisted_sold_holding_is_not_shown(tmp_path):
    dp.atomic_json(tmp_path/'cache/daily_positions.json',{'9633.HK':{'price':40,'currency':'HKD','quote_date':'2026-12-24'},'9992.HK':{'price':100,'currency':'HKD','quote_date':'2026-12-23'}})
    rows=dp.positions_from_cache({'items':[item()]},tmp_path,date(2026,12,23))
    assert len(rows)==1 and rows[0]['quote']=={}

def test_message_preserves_execution_and_distinguishes_reference():
    i=item();i.update(action='持有',execution='第二批已完成',add_rule='尚待共识',price_references=[{'text':'2倍PB情景100港元','date':'2026-12-24'}])
    text=dp.format_positions([{'item':i,'quote':{}}],{'status':'cached'})
    assert '第二批已完成' in text and '研究参考（非交易条件）' in text
    assert '使用有效旧版' in text and 'PE TTM 暂无' in text

def test_dividend_units_and_unsupported_index():
    text=dp.format_dividend({'status':'ok','index':{'date':'2026-12-23','dyr':.05,'dyr_pct5':.8,'pb':1,'pb_pct5':.2,'spread':.035,'spread_pct5':.7,'risk_free_rate':.015,'bond_date':'2026-12-22'}})
    assert '5.00%' in text and '80.0%' in text and '3.50%' in text
    assert '515450／008163' in text and '2026-12-22' in text

def test_optional_roe_does_not_replace_primary_valuation(tmp_path,monkeypatch):
    monkeypatch.setattr(dp,'load_token',lambda _: 'dummy')
    monkeypatch.setattr(dp,'_lixinger',lambda *a:{'price':40,'currency':'HKD','quote_date':'2026-12-23','source':'理杏仁','pe':12,'pe_pct':20,'roe':None,'dividend_yield':.02})
    monkeypatch.setattr(dp,'_yahoo',lambda *a:{'price':40,'currency':'HKD','quote_date':'2026-12-23','source':'Yahoo','pe':20,'roe':.25,'dividend_yield':.03,'financial_as_of':'2026-09-30'})
    q=dp.collect_positions({'items':[item()]},tmp_path,date(2026,12,23))[0]['quote']
    assert q['pe']==12 and q['pe_pct']==20 and q['roe']==.25 and q['dividend_yield']==.02
    assert q['roe_source']=='Yahoo'
