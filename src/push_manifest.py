"""Publish a minimal holding/rule manifest to the private knowledge repository."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from research_library import _normalize_code, get_reports_dir, load_decisions, load_ticker_map

MANIFEST_REL = 'familyfund/push/daily_monitor.json'
MAX_ITEMS = 100


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.monitor_', dir=path.parent)
    try:
        # Preserve the host owner/mode on Docker bind mounts (the dashboard runs as root).
        metadata = path.stat() if path.exists() else path.parent.stat()
        if path.exists():
            os.chmod(name, stat.S_IMODE(metadata.st_mode))
        try:
            os.chown(name, metadata.st_uid, metadata.st_gid)
        except PermissionError:
            pass
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def knowledge_repo():
    configured = os.environ.get('FAMILYFUND_KNOWLEDGE_REPO') or os.environ.get('OBSIDIAN_VAULT_PATH')
    if configured:
        return Path(configured).expanduser()
    return Path.home() / 'Library/Mobile Documents/iCloud~md~obsidian/Documents/vault'


def _read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _quote_symbol(code, asset_class):
    if code == 'SAP.DE':
        return 'SAP.DE'
    if code.upper().startswith('HK') or code.upper().endswith('.HK'):
        return _normalize_code(code).zfill(4) + '.HK'
    if code.endswith(('.SS', '.SZ')):
        return code
    if re.fullmatch(r'\d{6}', code) and asset_class == 'Individual_Stock':
        return code + ('.SS' if code.startswith(('5', '6', '9')) else '.SZ')
    return code


def _price_conditions(decision, currency):
    """Only recognize explicit price conditions, never amounts or valuation scenarios."""
    text = decision.get('add_trigger', '')
    conditions = []
    if currency == 'HKD':
        match = re.search(r'(\d+(?:\.\d+)?)\s*[-—~至]\s*(\d+(?:\.\d+)?)\s*HKD', text, re.I)
        if match:
            conditions.append({'low': float(match[1]), 'high': float(match[2]),
                               'currency': currency, 'status': 'confirmed',
                               'label': '原加仓价格区间；仍须复核完整条件'})
    if '原第三批PB<1.8' in text:
        match = re.search(r'约(\d+(?:\.\d+)?)元', text)
        if match:
            conditions.append({'high': float(match[1]), 'currency': 'CNY',
                               'status': 'confirmed',
                               'label': '原第三批PB<1.8的财报参考价；方案待共识，非自动指令'})
    return conditions


def _minimal_text(value):
    return re.sub(r'\d+(?:\.\d+)?\s*股', '（数量省略）', str(value or ''))


def build_manifest(data_dir, repo=None):
    data_dir = Path(data_dir)
    repo = Path(repo) if repo else knowledge_repo()
    with (data_dir / 'portfolio.csv').open(encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError('持仓文件为空，不能发布空清单')
    latest = max(row['Date'] for row in rows)
    reports = get_reports_dir(str(data_dir))
    ticker_map = load_ticker_map(reports)
    decisions = load_decisions(reports)
    catalog = _read_json(repo / 'familyfund/research_catalog.json', {}).get('companies', [])
    references = _read_json(repo / 'familyfund/push/price_references.json', {})
    mapped = []
    for group in ('持仓', '观察'):
        for folder, meta in ticker_map.get(group, {}).items():
            codes = meta.get('portfolio_codes', []) + [meta.get('yf_symbol', '')]
            mapped.append((folder, {_normalize_code(c) for c in codes if c}, meta))
    items = []
    seen = set()
    for row in rows:
        if row['Date'] != latest or row.get('Asset_Class') not in ('Individual_Stock', 'Company_Stock'):
            continue
        if float(row.get('Shares') or 0) <= 0 or float(row.get('Total_Value') or 0) <= 0:
            continue
        code = str(row['Code']).strip()
        normalized = _normalize_code(code)
        if normalized in seen:
            continue
        seen.add(normalized)
        matches = [(f, meta) for f, codes, meta in mapped if normalized in codes]
        if len(matches) > 1:
            raise ValueError('标的映射不唯一：' + code)
        folder, meta = matches[0] if matches else ('', {})
        current = decisions.get(folder, {}).get('current') or {}
        company = next((c for c in catalog if Path(c['primary_report']['path']).parent.name == folder), {})
        financial_date = company.get('primary_report', {}).get('financial_as_of')
        currency = row.get('Currency') or ('HKD' if code.startswith('HK') else 'CNY')
        symbol = _quote_symbol(code, row['Asset_Class'])
        item = {'name': row['Name'], 'code': code, 'quote_symbol': symbol, 'currency': currency,
                'asset_class': row['Asset_Class'], 'report_folder': folder,
                'research_date': current.get('date'), 'research_financial_as_of': financial_date,
                'action': current.get('action', '未评估'), 'summary': _minimal_text(current.get('summary', '')),
                'add_rule': _minimal_text(current.get('add_trigger', '')), 'exit_rule': _minimal_text(current.get('trim_trigger', '')),
                'execution': _minimal_text(current.get('pace', '')), 'price_conditions': _price_conditions(current, currency),
                'price_references': references.get(folder, [])}
        if '银行' in item['name']:
            item['valuation_note'] = '银行PB及信用/普通股资本优先；数据商PE/PS非投资结论'
        if symbol == 'SAP.DE':
            item['valuation_note'] = '法兰克福普通股/EUR；既有ESPP/RSU安排，价格情景非主动买入条件'
        items.append(item)
    result = {'schema_version': 1, 'holdings_as_of': latest,
              'generated_at': datetime.now(timezone.utc).isoformat(), 'items': items,
              'dividend': {'index': 'H30269', 'etf': '512890', 'years': 5,
                           'unsupported': ['南方标普红利低波50（515450／008163）：指数估值暂无可靠来源']}}
    validate_manifest(result)
    return result


def validate_manifest(value):
    if not isinstance(value, dict) or value.get('schema_version') != 1:
        raise ValueError('清单版本不支持')
    datetime.fromisoformat(value['holdings_as_of'])
    items = value.get('items')
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError('清单标的数量非法')
    forbidden = {'shares', 'cost', 'total_value', 'amount', 'token', 'password', 'webhook'}
    seen = set()
    for item in items:
        if forbidden.intersection(k.lower() for k in item):
            raise ValueError('清单包含非必要私密字段')
        for key in ('name', 'code', 'quote_symbol', 'currency'):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError('清单字段缺失：' + key)
        if item['currency'] not in ('CNY', 'HKD', 'EUR', 'USD'):
            raise ValueError('不支持的报价币种')
        if not re.fullmatch(r'[A-Za-z0-9.^=\-]+', item['quote_symbol']):
            raise ValueError('非法行情代码')
        if item['quote_symbol'] in seen:
            raise ValueError('清单重复标的')
        seen.add(item['quote_symbol'])
        for condition in item.get('price_conditions', []):
            if condition.get('currency') != item['currency'] or condition.get('status') not in ('confirmed', 'proposed'):
                raise ValueError('价格条件币种或状态非法')
            for key in ('low', 'high'):
                if key in condition and not 0 < float(condition[key]) < float('inf'):
                    raise ValueError('价格条件非法')
            if condition.get('low', 0) > condition.get('high', float('inf')):
                raise ValueError('价格区间倒置')
    return value


def export_manifest(data_dir, repo=None):
    repo = Path(repo) if repo else knowledge_repo()
    value = build_manifest(data_dir, repo)
    path = repo / MANIFEST_REL
    old = _read_json(path, {})
    # Unrelated research commits must not create a new publication timestamp.
    if {k: v for k, v in old.items() if k != 'generated_at'} == {k: v for k, v in value.items() if k != 'generated_at'}:
        return {'path': str(path), 'changed': False, 'holdings_as_of': value['holdings_as_of']}
    atomic_json(path, value)
    return {'path': str(path), 'changed': True, 'holdings_as_of': value['holdings_as_of']}


def _git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                            timeout=35, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    if result.returncode:
        # Never expose remote URL, credentials or arbitrary git stderr in notifications.
        raise RuntimeError('知识库Git同步失败，请查服务器连接配置')
    return result.stdout.strip()


def sync_manifest(repo, data_dir, refresh=True):
    """Activate only a valid Git publication; retain the last valid replica on failure."""
    repo, data_dir = Path(repo), Path(data_dir)
    cached = data_dir / 'config/daily_monitor.json'
    status_path = data_dir / 'cache/knowledge_sync.json'
    previous = _read_json(status_path, {})
    status = {**previous, 'attempted_at': datetime.now(timezone.utc).isoformat(), 'status': 'ok'}
    try:
        if refresh:
            if _git(repo, 'status', '--porcelain'):
                raise RuntimeError('GCP知识库有本地改动，保留原副本')
            _git(repo, 'pull', '--ff-only')
        value = validate_manifest(_read_json(repo / MANIFEST_REL, {}))
        commit = _git(repo, 'log', '-1', '--format=%H%n%cI', '--', MANIFEST_REL).splitlines()
        if len(commit) != 2:
            raise ValueError('推送清单尚未提交Git')
        tracked = json.loads(_git(repo, 'show', 'HEAD:' + MANIFEST_REL))
        if tracked != value:
            raise ValueError('工作区清单与已提交版本不同')
        status.update(manifest_commit=commit[0], manifest_committed_at=commit[1],
                      repository_commit=_git(repo, 'rev-parse', 'HEAD'),
                      synchronized_at=datetime.now(timezone.utc).isoformat(),
                      generated_at=value.get('generated_at'), holdings_as_of=value['holdings_as_of'],
                      manifest_sha256=hashlib.sha256((repo / MANIFEST_REL).read_bytes()).hexdigest(),
                      error=None)
        atomic_json(cached, value)
    except Exception as exc:
        status.update(status='cached', error=str(exc) if isinstance(exc, (ValueError, RuntimeError)) else '知识库同步异常')
        previous_value = _read_json(cached, {})
        if not previous_value:
            atomic_json(status_path, status)
            raise RuntimeError('无有效副本：' + status['error']) from exc
        value = validate_manifest(previous_value)
    atomic_json(status_path, status)
    log = data_dir / 'logs/knowledge_base_sync.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(status, ensure_ascii=False) + '\n')
    return value, status
