import importlib.util
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
spec=importlib.util.spec_from_file_location('daily_push',Path(__file__).resolve().parents[1]/'scripts/daily_push.py')
dp=importlib.util.module_from_spec(spec);spec.loader.exec_module(dp)

def test_market_timeout_and_missing_manifest_do_not_suppress_both_reports(tmp_path,monkeypatch):
    monkeypatch.setattr(dp,'_bounded',lambda seconds,op:op())
    monkeypatch.setattr(dp,'sync_manifest',lambda *a,**k:(_ for _ in ()).throw(ValueError('no valid config')))
    monkeypatch.setattr(dp,'get_market_data',lambda **k:(_ for _ in ()).throw(dp._Timeout()))
    monkeypatch.setattr(dp,'_load_cache',lambda:{})
    monkeypatch.setattr(dp,'get_dividend_monitor_data',lambda *a,**k:{'status':'error'})
    market,positions,_=dp.assemble_reports(tmp_path,tmp_path)
    assert '缓存' in market and '估值暂不可用' in market and '尚无有效已发布清单' in positions

def test_dry_run_never_sends_messages(tmp_path,monkeypatch):
    monkeypatch.setenv('FAMILYFUND_DATA',str(tmp_path))
    monkeypatch.setattr(sys,'argv',['daily_push.py','--force','--dry-run'])
    monkeypatch.setattr(dp,'assemble_reports',lambda *a,**k:('市场','个股',{'status':'ok'}))
    monkeypatch.setattr(dp,'send_markdown_messages',lambda *a:(_ for _ in ()).throw(AssertionError('must not send')))
    assert dp.main()==0
    saved=json.loads((tmp_path/'cache/daily_push_preview.json').read_text());assert saved['positions']=='个股'
