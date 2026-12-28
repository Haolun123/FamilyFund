"""Offline weekly publication plans and explicit GitHub publication from the dashboard."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone

from push_manifest import atomic_json, build_manifest, MANIFEST_REL


class PublishError(RuntimeError):
    """A user-readable error that never contains Git stderr or authentication details."""


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _read(path):
    path = Path(path)
    return path.read_bytes() if path.is_file() else None


def _sources(data_dir, son_dir, repo):
    sources = {}
    for label, root in [('main', Path(data_dir)), ('son', Path(son_dir))]:
        for name in ['portfolio.csv', 'transaction.csv', 'own_sap.csv', 'move_sap.csv',
                     'dca_prepaid.json', 'config/fund_config.json', 'cache/market_cache.json']:
            sources[label + '/' + name] = root / name
    from research_library import get_reports_dir
    research = Path(get_reports_dir(str(data_dir)))
    for name in ['decisions.json', 'ticker_map.json']:
        sources['research/' + name] = research / '_meta' / name
    for name in ['research_catalog.json', 'push/price_references.json', 'push/daily_monitor.json', '_decisions.md']:
        sources['vault/' + name] = Path(repo) / 'familyfund' / name
    for directory in ['familyfund/holdings', 'familyfund/son_fund/holdings']:
        for path in sorted((Path(repo) / directory).glob('*.md')):
            sources['vault/' + path.relative_to(repo).as_posix()] = path
    return sources


def input_version(data_dir, son_dir, repo):
    """Content key for a cached preview; no network calls or account writes."""
    return _hash(json.dumps({label: _hash(data) if (data := _read(path)) is not None else None
                            for label, path in _sources(data_dir, son_dir, repo).items()},
                           sort_keys=True).encode())


@dataclass
class PublicationPlan:
    files: dict[str, bytes]
    local_reports: dict[Path, bytes]
    funds: dict[str, dict]
    source_hashes: dict[Path, str | None]


def _snapshot_evidence(text, digest):
    lines = text.splitlines()
    lines.insert(2, 'source_sha256: ' + digest)
    return '\n'.join(lines) + '\n'


def build_publication(data_dir, son_dir, repo):
    """Rebuild only weekly outputs from each account's own latest saved snapshot."""
    from nav_engine import (load_portfolio, compute_fund_nav, compute_cost_basis,
                            compute_class_nav, compute_allocation, compute_xirr,
                            compute_sharpe, compute_calmar)
    from obsidian_sync import (_build_main_dashboard, _build_decisions_file,
                               _build_snapshot_frontmatter, _build_holding_file,
                               _parse_target_num, _safe_filename, _load_decisions,
                               _read_preserved_content, preserve_decision_notes,
                               _build_son_dashboard, _build_son_snapshot_frontmatter,
                               _build_son_holding_file)
    from weekly_report import render_weekly_report

    repo, data_dir, son_dir = Path(repo), Path(data_dir), Path(son_dir)
    before = {path: _hash(value) if (value := _read(path)) is not None else None
              for path in _sources(data_dir, son_dir, repo).values()}
    files, reports, funds = {}, {}, {}
    for label, root in [('main', data_dir), ('son', son_dir)]:
        if not (root / 'portfolio.csv').is_file():
            if label == 'main':
                raise PublishError('主基金已保存的portfolio.csv不存在，不能发布示例数据。')
            funds[label] = {'date': None, 'paths': [], 'total': None}
            continue
        try:
            df = load_portfolio(str(root / 'portfolio.csv'))
            if df is None or df.empty:
                raise ValueError('empty')
            for column in ['Total_Value', 'Shares', 'Current_Price', 'Exchange_Rate', 'Net_Cash_Flow']:
                if not all(math.isfinite(float(v)) for v in df[column]):
                    raise ValueError('non-finite')
            latest = str(df.Date.max())
            datetime.strptime(latest, '%Y-%m-%d')
            nav = compute_fund_nav(df)
            kwargs = {}
            if label == 'main':
                kwargs = {key: str(root / name) if (root / name).is_file() else None
                          for key, name in [('own_sap_csv', 'own_sap.csv'), ('move_sap_csv', 'move_sap.csv')]}
            cost = compute_cost_basis(df, **kwargs)
            xirr = compute_xirr(df)
            total = float(nav.iloc[-1]['Total_Value'])
            cash = float(cost.loc[cost.Asset_Class == 'Cash', 'Market_Value'].sum())
            digest = _hash(json.dumps({key: before[path]
                                      for key, path in _sources(data_dir, son_dir, repo).items()
                                      if key.startswith(label + '/')},
                                     sort_keys=True).encode())
            prefix = 'familyfund/' if label == 'main' else 'familyfund/son_fund/'
            selected = []

            def add(name, text):
                path = prefix + name
                if not allowed_file(path):
                    raise PublishError('发布文件路径不在允许范围。')
                # A manual holding note created after the initial source scan must
                # also invalidate the plan, rather than being overwritten.
                if '/holdings/' in path:
                    before.setdefault(repo / path, None)
                files[path] = text.encode('utf-8')
                selected.append(path)

            if label == 'main':
                classes = compute_class_nav(df)
                allocation = compute_allocation(df)
                sharpe = compute_sharpe(nav, data_dir=str(root))
                calmar = compute_calmar(nav)
                first = df.Date.min()
                invested = float(df.loc[df.Date == first, 'Total_Value'].sum()) + float(df.loc[
                    (df.Date > first) & df.Asset_Class.isin(['Cash', 'Company_Stock'])
                    & (df.Net_Cash_Flow > 0), 'Net_Cash_Flow'].sum())
                add('_dashboard.md', _build_main_dashboard(latest, nav, classes, allocation,
                    cost, df, xirr, sharpe, calmar, invested))
                decisions = _load_decisions(str(root))
                old = (_read(repo / prefix / '_decisions.md') or b'').decode('utf-8')
                add('_decisions.md', preserve_decision_notes(_build_decisions_file(decisions, cost, latest), old))
                add('snapshots/' + latest + '.md', _snapshot_evidence(
                    _build_snapshot_frontmatter(latest, nav, allocation, xirr,
                        # The engine column is percent; the legacy renderer
                        # takes a fraction, as does Weekly Update's sync path.
                        float(nav.iloc[-1]['Max_Drawdown(%)']) / 100.0, cash, None), digest))
                individual = cost[cost.Asset_Class.isin(['Individual_Stock', 'Company_Stock', 'Smart_Beta'])
                                  & (cost.Market_Value > 0)]
                for _, row in individual.iterrows():
                    name, code = str(row.Name), str(row.Code)
                    decision = next((v for k, v in decisions.items() if code and code in k), None)
                    if decision is None:
                        decision = next((v for k, v in decisions.items() if name in k), {})
                    value, basis = float(row.Market_Value), float(row.Cost_Basis)
                    content = _build_holding_file(name, code, row.Asset_Class, basis, value,
                        value - basis, (value - basis) / basis * 100 if basis else 0,
                        decision, latest, _parse_target_num(decision.get('target_position', '')))
                    path = 'holdings/' + _safe_filename(name) + '.md'
                    add(path, content.rstrip() + '\n\n' + _read_preserved_content(str(repo / prefix / path)).rstrip() + '\n')
            else:
                add('_dashboard.md', _build_son_dashboard(latest, nav, cost, xirr, df))
                add('snapshots/' + latest + '.md', _snapshot_evidence(
                    _build_son_snapshot_frontmatter(latest, nav, xirr, cash), digest))
                pl = cost[(cost.Asset_Class != 'Cash') & (cost.Market_Value > 0)]
                for cls, rows in pl.groupby('Asset_Class'):
                    basis, value = float(rows.Cost_Basis.sum()), float(rows.Market_Value.sum())
                    path = 'holdings/' + _safe_filename(str(cls)) + '.md'
                    text = _build_son_holding_file(cls, basis, value, value - basis,
                                                 (value - basis) / basis * 100 if basis else 0, latest)
                    add(path, text.rstrip() + '\n\n' + _read_preserved_content(str(repo / prefix / path)).rstrip() + '\n')
            weekly = render_weekly_report(str(root), latest)
            add('weekly_reports/' + latest + '.md', weekly)
            reports[root / 'weekly_reports' / (latest + '.md')] = weekly.encode('utf-8')
            funds[label] = {'date': latest, 'total': total, 'paths': selected}
        except PublishError:
            raise
        except Exception as exc:
            raise PublishError(('主基金' if label == 'main' else '儿子基金') + '已保存数据无法生成发布文件，请检查账本。') from exc
    manifest = build_manifest(data_dir, repo)
    existing = _read(repo / MANIFEST_REL)
    if existing:
        old = json.loads(existing)
        if {k: v for k, v in old.items() if k != 'generated_at'} == {k: v for k, v in manifest.items() if k != 'generated_at'}:
            manifest = old
    files[MANIFEST_REL] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
    funds['main']['paths'].append(MANIFEST_REL)
    plan = PublicationPlan(files, reports, funds, before)
    _verify_sources(plan, repo)
    return plan


def allowed_file(path):
    return bool(re.fullmatch(
        r'familyfund/(?:push/daily_monitor\.json|(?:son_fund/)?(?:_dashboard\.md|_decisions\.md|'
        r'(?:snapshots|weekly_reports)/\d{4}-\d{2}-\d{2}\.md|holdings/[^/]+\.md))', path))


def _git(repo, *args, timeout=30, optional=False):
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0',
           'GIT_SSH_COMMAND': 'ssh -oBatchMode=yes -oConnectTimeout=8 -oStrictHostKeyChecking=yes'}
    try:
        result = subprocess.run(['git', '-c', 'safe.directory=' + str(repo), '-c', 'core.hooksPath=/dev/null',
                                 '-c', 'commit.gpgsign=false', *args], cwd=repo, env=env,
                                capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PublishError('Git不可用或操作超时；已保存的数据不会丢失。') from exc
    if result.returncode:
        if optional:
            return None
        raise PublishError('Git操作失败，请检查认证、网络或仓库状态；本地数据已保留。')
    return result.stdout


def _tracking(repo):
    branch = (_git(repo, 'branch', '--show-current') or b'').decode().strip()
    upstream = _git(repo, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}', optional=True)
    if not branch or upstream is None or upstream.decode().strip() != 'origin/' + branch:
        raise PublishError('知识库需要使用有origin跟踪分支的正常分支。')
    return branch, 'refs/remotes/origin/' + branch


def publication_status(plan, repo):
    """Compare complete planned content to the last locally known remote commit."""
    repo = Path(repo)
    try:
        _, ref = _tracking(repo)
        commit = _git(repo, 'rev-parse', '--verify', ref, optional=True)
        if commit is None:
            raise PublishError('尚无GitHub远端记录；点击发布时会核验。')
        changes = [name for name, data in plan.files.items()
                   if _git(repo, 'show', ref + ':' + name, optional=True) != data]
        state = {}
        for key, fund in plan.funds.items():
            prefix = 'familyfund/snapshots/' if key == 'main' else 'familyfund/son_fund/snapshots/'
            names = _git(repo, 'ls-tree', '-r', '--name-only', ref, '--', prefix).decode().splitlines()
            dates = [Path(p).stem for p in names if re.fullmatch(r'\d{4}-\d{2}-\d{2}\.md', Path(p).name)]
            pending = sum(p in changes for p in fund['paths'])
            state[key] = {**fund, 'published_date': max(dates, default=None), 'pending_files': pending,
                          'status': 'no_data' if fund['date'] is None else 'pending' if pending else 'published'}
        return {'funds': state, 'pending': changes, 'known_remote_commit': commit.decode().strip(), 'error': None}
    except PublishError as exc:
        return {'funds': {k: {**v, 'published_date': None,
                              'status': 'no_data' if v['date'] is None else 'unknown', 'pending_files': None}
                          for k, v in plan.funds.items()}, 'pending': list(plan.files), 'error': str(exc)}


def _verify_sources(plan, repo, written=False):
    for path, expected in plan.source_hashes.items():
        if written and path.is_relative_to(repo) and path.relative_to(repo).as_posix() in plan.files:
            expected = _hash(plan.files[path.relative_to(repo).as_posix()])
        value = _read(path)
        if (_hash(value) if value is not None else None) != expected:
            raise PublishError('数据或人工笔记在发布期间发生变化，请刷新预览后重试。')


def _write_document(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.github_publish_', dir=path.parent)
    try:
        existing = path.exists()
        metadata = path.stat() if existing else path.parent.stat()
        os.chmod(name, metadata.st_mode & 0o777 if existing else 0o644)
        try:
            os.chown(name, metadata.st_uid, metadata.st_gid)
        except PermissionError:
            pass
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextlib.contextmanager
def _lock(data_dir):
    path = Path(data_dir) / 'cache/github_publish.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PublishError('已有发布任务正在运行，请稍后重试。') from exc
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def publish(plan, repo, data_dir):
    """Fetch, verify, stage an explicit allowlist, commit and push. Never reset account data."""
    repo, data_dir = Path(repo).resolve(), Path(data_dir)
    receipt = data_dir / 'cache/github_publish.json'
    with _lock(data_dir):
        committed = False
        owned = []
        try:
            if any(not allowed_file(p) for p in plan.files):
                raise PublishError('发布文件不在周更允许范围。')
            if Path(_git(repo, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != repo:
                raise PublishError('发布路径必须是知识库仓库根目录。')
            if _git(repo, 'diff', '--cached', '--name-only').strip():
                raise PublishError('仓库已有其他暂存改动，请先处理；本次没有提交任何文件。')
            branch, upstream = _tracking(repo)
            _git(repo, 'fetch', 'origin', 'refs/heads/' + branch + ':' + upstream)
            head = _git(repo, 'rev-parse', 'HEAD').strip()
            remote = _git(repo, 'rev-parse', upstream).strip()
            if head != remote:
                if _git(repo, 'merge-base', '--is-ancestor', upstream, 'HEAD', optional=True) is not None:
                    for sha in _git(repo, 'rev-list', upstream + '..HEAD').decode().splitlines():
                        paths = _git(repo, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-m', '--root', sha).decode().splitlines()
                        if any(not allowed_file(p) for p in paths):
                            raise PublishError('本地有非周更内容的待推送提交，请先处理。')
                elif _git(repo, 'merge-base', '--is-ancestor', 'HEAD', upstream, optional=True) is not None:
                    _git(repo, 'merge', '--ff-only', upstream)
                else:
                    raise PublishError('本地与GitHub分支分叉，请先处理冲突；没有强推或覆盖数据。')
            _verify_sources(plan, repo)
            changed = {p: data for p, data in plan.files.items() if _read(repo / p) != data}
            all_outputs = {repo / p: data for p, data in changed.items()}
            all_outputs.update({p: data for p, data in plan.local_reports.items() if _read(p) != data})
            backup = data_dir / 'backups/github_publish' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            for i, (path, data) in enumerate(all_outputs.items()):
                if path.is_symlink() or (path.is_relative_to(repo) and not path.resolve().is_relative_to(repo)):
                    raise PublishError('发布目标包含外部软链接，已停止。')
                if path.exists():
                    backup.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, backup / (str(i) + '.bak'))
                if path in plan.source_hashes:
                    value = _read(path)
                    if (_hash(value) if value is not None else None) != plan.source_hashes[path]:
                        raise PublishError('人工内容在发布期间改变，请刷新后重试。')
                _write_document(path, data)
            _verify_sources(plan, repo, written=True)
            owned = list(plan.files)
            # No globs, git add ., deletions, research files or other directories.
            if any(not allowed_file(p) for p in owned):
                raise PublishError('发布文件不在周更允许范围。')
            _git(repo, 'add', '--', *owned)
            staged = _git(repo, 'diff', '--cached', '--name-only', '-z').split(b'\0')
            if any(p.decode() not in owned for p in staged if p):
                raise PublishError('发现其他任务的暂存文件，已停止提交。')
            for name, data in plan.files.items():
                if _git(repo, 'show', ':' + name) != data:
                    raise PublishError('暂存内容与预览不一致，请刷新后重试。')
            _verify_sources(plan, repo, written=True)
            if _git(repo, 'diff', '--cached', '--name-only').strip():
                dates = ', '.join(('主基金' if k == 'main' else '儿子基金') + ' ' + v['date']
                                  for k, v in plan.funds.items() if v['date'])
                _git(repo, 'commit', '-m', 'Publish weekly data: ' + dates, '--only', '--', *owned)
                committed = True
            sha = _git(repo, 'rev-parse', 'HEAD').decode().strip()
            for name, data in plan.files.items():
                if _git(repo, 'show', 'HEAD:' + name) != data:
                    raise PublishError('提交内容与发布预览不一致，尚未推送，请检查并重试。')
            try:
                _git(repo, 'push', 'origin', 'HEAD:refs/heads/' + branch)
            except PublishError as exc:
                raise PublishError('GitHub推送失败；本地提交已保留，可再次点击发布重试。') from exc
            result = {'status': 'published', 'commit': sha, 'pushed_at': datetime.now(timezone.utc).isoformat(),
                      'fund_dates': {k: v['date'] for k, v in plan.funds.items()}, 'error': None}
            atomic_json(receipt, result)
            return result
        except Exception as exc:
            if not isinstance(exc, PublishError):
                exc = PublishError('发布文件或Git操作失败；本地数据已保留，请检查后重试。')
            if owned and not committed:
                _git(repo, 'reset', '-q', '--', *owned, optional=True)
            result = {'status': 'failed', 'attempted_at': datetime.now(timezone.utc).isoformat(),
                      'fund_dates': {k: v['date'] for k, v in plan.funds.items()}, 'error': str(exc)}
            atomic_json(receipt, result)
            raise exc


def read_receipt(data_dir):
    try:
        return json.loads((Path(data_dir) / 'cache/github_publish.json').read_text())
    except (OSError, ValueError):
        return {}
