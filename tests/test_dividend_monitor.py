import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import dividend_monitor as dm

def test_dated_historical_spread_is_not_overwritten_by_new_rate(tmp_path):
    metrics=dm._compute_metrics([{'date':'2026-12-22','dyr':.04,'pb':1,'cp':100},{'date':'2026-12-23','dyr':.05,'pb':1.1,'cp':101}],{'2026-12-22':.02,'2026-12-23':.025})
    (tmp_path/'cache').mkdir();(tmp_path/'cache/market_cache.json').write_text(json.dumps({'cn_treasury_10y':{'price':1.5,'price_date':'2026-12-24'}}))
    prior=metrics['spread_pct5'];dm._inject_risk_free({'index':metrics},str(tmp_path))
    assert metrics['risk_free_rate']==.025 and metrics['bond_date']=='2026-12-23'
    assert abs(metrics['spread']-.025)<1e-10 and metrics['spread_pct5']==prior

def test_manual_sharpe_default_is_not_presented_as_market_bond(tmp_path):
    (tmp_path/'config').mkdir();(tmp_path/'config/fund_config.json').write_text('{"risk_free_rate":0.015}')
    result={'index':{'dyr':.05,'risk_free_rate':None,'spread':None}}
    dm._inject_risk_free(result,str(tmp_path));assert result['index']['risk_free_rate'] is None

def test_fallback_bond_keeps_actual_date_and_has_no_fake_percentile(tmp_path):
    (tmp_path/'cache').mkdir();(tmp_path/'cache/market_cache.json').write_text(json.dumps({'cn_treasury_10y':{'price':1.5,'price_date':'2026-12-22'}}))
    result={'index':{'dyr':.05,'risk_free_rate':None,'spread_pct5':.9}}
    dm._inject_risk_free(result,str(tmp_path));assert result['index']['bond_date']=='2026-12-22'
    assert result['index']['spread_pct5'] is None
