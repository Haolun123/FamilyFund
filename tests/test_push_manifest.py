import csv
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
import push_manifest as pm

def setup_account(tmp_path, monkeypatch):
    data=tmp_path/'data';data.mkdir();repo=tmp_path/'vault';repo.mkdir()
    rows=[['2026-12-18','Individual_Stock','农夫山泉','HK9633','HKD','600','24000'],
          ['2026-12-18','Company_Stock','SAP','SAP.DE','EUR','100','100000'],
          ['2026-12-18','Individual_Stock','已清仓','HK9992','HKD','0','0'],
          ['2026-12-11','Individual_Stock','旧快照','600309','CNY','100','6000']]
    with (data/'portfolio.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['Date','Asset_Class','Name','Code','Currency','Shares','Total_Value']);w.writerows(rows)
    monkeypatch.setattr(pm,'get_reports_dir',lambda _:str(data/'Finance Reports'))
    monkeypatch.setattr(pm,'load_ticker_map',lambda _:{'持仓':{'农夫山泉（09633.HK）':{'portfolio_codes':['09633.HK'],'yf_symbol':'09633.HK'}}})
    monkeypatch.setattr(pm,'load_decisions',lambda _:{'农夫山泉（09633.HK）':{'current':{'action':'持有','date':'2026-12-24','add_trigger':'38-40 HKD加仓至3-4万','trim_trigger':'基本面复核'}}})
    return data,repo

def test_latest_holdings_aliases_privacy_and_frankfurt(tmp_path,monkeypatch):
    data,repo=setup_account(tmp_path,monkeypatch);m=pm.build_manifest(data,repo)
    assert [i['quote_symbol'] for i in m['items']]==['9633.HK','SAP.DE']
    assert m['items'][0]['action']=='持有'
    assert m['items'][0]['price_conditions'][0]['high']==40
    assert not any(k in i for i in m['items'] for k in ['Shares','shares','Total_Value','cost'])

def test_export_does_not_refresh_date_for_unchanged_content(tmp_path,monkeypatch):
    data,repo=setup_account(tmp_path,monkeypatch)
    assert pm.export_manifest(data,repo)['changed']
    before=(repo/pm.MANIFEST_REL).read_bytes()
    assert not pm.export_manifest(data,repo)['changed']
    assert (repo/pm.MANIFEST_REL).read_bytes()==before

@pytest.mark.parametrize('mutation',[lambda m:m['items'][0].update(shares=600),lambda m:m['items'].append(m['items'][0]),lambda m:m['items'][0].update(currency='JPY')])
def test_invalid_manifest_is_rejected(tmp_path,monkeypatch,mutation):
    data,repo=setup_account(tmp_path,monkeypatch);m=pm.build_manifest(data,repo);mutation(m)
    with pytest.raises(ValueError):pm.validate_manifest(m)

def test_sync_keeps_last_valid_manifest_when_git_fails(tmp_path,monkeypatch):
    data,repo=setup_account(tmp_path,monkeypatch);m=pm.build_manifest(data,repo)
    pm.atomic_json(data/'config/daily_monitor.json',m)
    pm.atomic_json(data/'cache/knowledge_sync.json',{'manifest_commit':'previous','synchronized_at':'old-success'})
    monkeypatch.setattr(pm,'_git',lambda *a:(_ for _ in ()).throw(RuntimeError('offline')))
    loaded,status=pm.sync_manifest(repo,data)
    assert loaded==m and status['status']=='cached'
    assert status['manifest_commit']=='previous' and status['synchronized_at']=='old-success'
    assert json.loads((data/'config/daily_monitor.json').read_text())==m

def test_file_commit_is_used_not_unrelated_repository_head(tmp_path,monkeypatch):
    data,repo=setup_account(tmp_path,monkeypatch);m=pm.build_manifest(data,repo);pm.atomic_json(repo/pm.MANIFEST_REL,m)
    def git(repo,*a):
        if a[0]=='status':return ''
        if a[0]=='log':return 'file-commit\n2026-12-24T16:00:00+08:00'
        if a[0]=='show':return json.dumps(m)
        if a[0]=='rev-parse':return 'unrelated-head'
        return ''
    monkeypatch.setattr(pm,'_git',git)
    _,status=pm.sync_manifest(repo,data)
    assert status['manifest_commit']=='file-commit' and status['repository_commit']=='unrelated-head'

def test_price_amount_is_not_misread_as_share_price():
    assert pm._price_conditions({'add_trigger':'加仓至3-4万'},'HKD')==[]
    assert pm._price_conditions({'add_trigger':'原第三批PB<1.8（按三季报约66.88元）；方案待共识'},'CNY')[0]['high']==66.88

def test_first_sync_failure_reports_original_cause_not_schema_error(tmp_path,monkeypatch):
    data,repo=setup_account(tmp_path,monkeypatch)
    monkeypatch.setattr(pm,'_git',lambda *a:(_ for _ in ()).throw(RuntimeError('offline')))
    with pytest.raises(RuntimeError,match='无有效副本：offline'):
        pm.sync_manifest(repo,data)
    assert json.loads((data/'cache/knowledge_sync.json').read_text())['error']=='offline'

def test_atomic_update_preserves_existing_private_file_permissions(tmp_path):
    p=tmp_path/'manifest.json';p.write_text('{}');p.chmod(0o640)
    pm.atomic_json(p,{'schema_version':1})
    assert p.stat().st_mode & 0o777 == 0o640
    assert json.loads(p.read_text())=={'schema_version':1}
