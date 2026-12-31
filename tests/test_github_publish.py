"""Exercise real Git repositories and saved-data rendering without any network calls."""
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import github_publish as g


def git(repo, *args):
    return subprocess.check_output(['git', *args], cwd=repo).decode().strip()


def account(root, dates, son=False):
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, date in enumerate(dates):
        rows.extend([
            dict(Date=date, Asset_Class='Cash', Platform='account', Name='Cash', Code='CASH',
                 Currency='CNY', Exchange_Rate=1., Shares=1000., Current_Price=1.,
                 Total_Value=1000., Net_Cash_Flow=1000. if i == 0 else 0.),
            dict(Date=date, Asset_Class='US_Growth_Fund' if son else 'Individual_Stock',
                 Platform='account', Name='Fund' if son else 'Stock', Code='021000' if son else '600001.SS',
                 Currency='CNY', Exchange_Rate=1., Shares=100., Current_Price=2. + i * .1,
                 Total_Value=200. + i * 10, Net_Cash_Flow=200. if i == 0 else 0.)])
    pd.DataFrame(rows).to_csv(root / 'portfolio.csv', index=False)


@pytest.fixture
def setup(tmp_path):
    if not g.shutil.which('git'):
        pytest.skip('Git runtime not available')
    origin = tmp_path / 'origin.git'
    origin.mkdir()
    git(origin, 'init', '--bare', '-q')
    repo = tmp_path / 'vault'
    repo.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.name', 'Test')
    git(repo, 'config', 'user.email', 'test@example.invalid')
    (repo / 'README.md').write_text('knowledge base\n')
    git(repo, 'add', 'README.md')
    git(repo, 'commit', '-qm', 'Initial')
    git(repo, 'remote', 'add', 'origin', str(origin))
    git(repo, 'push', '-qu', 'origin', 'main')
    data = tmp_path / 'data'
    son = data / 'son'
    account(data, ['2026-12-18', '2026-12-25'])
    account(son, ['2026-12-14', '2026-12-21'], son=True)
    return data, son, repo, origin


def test_offline_preview_preserves_distinct_dates_notes_and_accounts(setup, monkeypatch):
    data, son, repo, _ = setup
    import requests
    monkeypatch.setattr(requests, 'get', lambda *a, **k: pytest.fail('Preview must not fetch quotes'))
    note = repo / 'familyfund/_decisions.md'
    note.parent.mkdir()
    note.write_text('old generated\n> 点击 holdings/ 下各标的文件查看完整决策与研报链接\n\n## Personal note\nkeep me\n')
    before = {p: p.read_bytes() for p in [data / 'portfolio.csv', son / 'portfolio.csv', note]}
    plan = g.build_publication(data, son, repo)
    assert plan.funds['main']['date'] == '2026-12-25'
    assert plan.funds['son']['date'] == '2026-12-21'
    assert 'familyfund/son_fund/snapshots/2026-12-21.md' in plan.files
    assert 'familyfund/son_fund/snapshots/2026-12-25.md' not in plan.files
    assert b'keep me' in plan.files['familyfund/_decisions.md']
    assert '| Cash |' not in plan.files['familyfund/son_fund/_dashboard.md'].decode()
    main_dashboard = plan.files['familyfund/_dashboard.md'].decode()
    son_dashboard = plan.files['familyfund/son_fund/_dashboard.md'].decode()
    assert 'Stock（600001.SS） | 2.1 | CNY | 2026-12-25' in main_dashboard
    assert 'Fund（021000） | 2.1 | CNY | 2026-12-21' in son_dashboard
    assert '来自已保存快照 2026-12-21' in son_dashboard
    for dashboard in [main_dashboard, son_dashboard]:
        assert '## 📊 大类收益统计' in dashboard
        assert '| 大类 | 起始日期 | 占比 | 净值 | 累计收益率(TWR) | 年化折算(TWR) | 本期收益率(TWR) | 市值 | 累计盈亏 |' in dashboard
        assert '| 17.4% | 1.0500 | +5.00% | — | +5.00% | ¥210 | ¥+10 |' in dashboard
        assert '| 现金 | — | 82.6% | — | — | — | — | ¥1,000 | — |' in dashboard
    assert '截至快照 2026-12-25' in main_dashboard
    assert '截至快照 2026-12-21' in son_dashboard
    assert all(p.read_bytes() == content for p, content in before.items())
    assert not (data / 'weekly_reports').exists()


def test_real_publish_is_idempotent_and_excludes_unrelated_work(setup):
    data, son, repo, origin = setup
    (repo / 'work').mkdir()
    (repo / 'work/private.md').write_text('not a weekly file')
    (repo / 'README.md').write_text('unrelated edit')
    before = (data / 'portfolio.csv').read_bytes()
    plan = g.build_publication(data, son, repo)
    result = g.publish(plan, repo, data)
    assert result['status'] == 'published'
    assert git(origin, 'rev-parse', 'refs/heads/main') == result['commit']
    files = git(repo, 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD').splitlines()
    assert files and all(g.allowed_file(p) for p in files)
    assert 'README.md' not in files and 'work/private.md' not in files
    assert (repo / 'README.md').read_text() == 'unrelated edit'
    assert (data / 'portfolio.csv').read_bytes() == before
    assert g.publication_status(g.build_publication(data, son, repo), repo)['pending'] == []
    assert g.publish(g.build_publication(data, son, repo), repo, data)['commit'] == result['commit']
    assert g.read_receipt(data)['fund_dates'] == {'main': '2026-12-25', 'son': '2026-12-21'}


def test_same_day_tiny_change_is_detected_by_source_digest(setup):
    data, son, repo, _ = setup
    g.publish(g.build_publication(data, son, repo), repo, data)
    df = pd.read_csv(son / 'portfolio.csv', dtype={'Code': str})
    df.loc[(df.Date == '2026-12-21') & (df.Code == '021000'), 'Total_Value'] += 0.00001
    df.to_csv(son / 'portfolio.csv', index=False)
    plan = g.build_publication(data, son, repo)
    status = g.publication_status(plan, repo)
    assert status['funds']['son']['status'] == 'pending'
    assert status['funds']['main']['status'] == 'published'
    assert 'familyfund/son_fund/snapshots/2026-12-21.md' in status['pending']


def test_snapshot_drawdown_is_percent_without_double_scaling(setup):
    data, son, repo, _ = setup
    frame = pd.read_csv(data / 'portfolio.csv', dtype={'Code': str})
    last_stock = (frame.Date == '2026-12-25') & (frame.Code == '600001.SS')
    frame.loc[last_stock, 'Current_Price'] = 1.0
    frame.loc[last_stock, 'Total_Value'] = 100.0
    frame.to_csv(data / 'portfolio.csv', index=False)
    # Fund value falls from 1200 to 1100 with no external flow: -8.33%.
    plan = g.build_publication(data, son, repo)
    snapshot = plan.files['familyfund/snapshots/2026-12-25.md'].decode()
    assert 'max_drawdown: -8.33\n' in snapshot
    assert 'max_drawdown: -833' not in snapshot
    g.publish(plan, repo, data)
    assert 'max_drawdown: -8.33\n' in git(repo, 'show', 'HEAD:familyfund/snapshots/2026-12-25.md')
    assert not g.publication_status(g.build_publication(data, son, repo), repo)['pending']


def test_push_failure_retains_commit_and_retries_it(setup, monkeypatch):
    data, son, repo, origin = setup
    real = g._git
    def fail_push(repo, *args, **kwargs):
        if args[0] == 'push':
            raise g.PublishError('network failed')
        return real(repo, *args, **kwargs)
    monkeypatch.setattr(g, '_git', fail_push)
    with pytest.raises(g.PublishError, match='本地提交已保留'):
        g.publish(g.build_publication(data, son, repo), repo, data)
    committed = git(repo, 'rev-parse', 'HEAD')
    assert committed != git(origin, 'rev-parse', 'refs/heads/main')
    assert not git(repo, 'diff', '--cached', '--name-only')
    assert g.read_receipt(data)['status'] == 'failed'
    monkeypatch.setattr(g, '_git', real)
    assert g.publish(g.build_publication(data, son, repo), repo, data)['commit'] == committed
    assert git(origin, 'rev-parse', 'refs/heads/main') == committed


def test_existing_staged_changes_are_never_committed_or_unstaged(setup):
    data, son, repo, _ = setup
    (repo / 'README.md').write_text('staged other task')
    git(repo, 'add', 'README.md')
    head = git(repo, 'rev-parse', 'HEAD')
    with pytest.raises(g.PublishError, match='其他暂存'):
        g.publish(g.build_publication(data, son, repo), repo, data)
    assert git(repo, 'diff', '--cached', '--name-only') == 'README.md'
    assert git(repo, 'rev-parse', 'HEAD') == head


def test_concurrent_account_change_blocks_stale_publication(setup):
    data, son, repo, origin = setup
    plan = g.build_publication(data, son, repo)
    (son / 'portfolio.csv').write_bytes((son / 'portfolio.csv').read_bytes() + b'\n')
    with pytest.raises(g.PublishError, match='发布期间发生变化'):
        g.publish(plan, repo, data)
    assert git(repo, 'rev-parse', 'HEAD') == git(origin, 'rev-parse', 'refs/heads/main')
    assert not (repo / 'familyfund/snapshots').exists()


def test_commit_failure_cleans_only_own_index_and_keeps_generated_files(setup, monkeypatch):
    data, son, repo, _ = setup
    real = g._git
    def fail(repo, *args, **kwargs):
        if args[0] == 'commit':
            raise g.PublishError('commit failed')
        return real(repo, *args, **kwargs)
    monkeypatch.setattr(g, '_git', fail)
    with pytest.raises(g.PublishError):
        g.publish(g.build_publication(data, son, repo), repo, data)
    assert not git(repo, 'diff', '--cached', '--name-only')
    assert (repo / 'familyfund/snapshots/2026-12-25.md').exists()


def test_unpushed_unrelated_commit_is_not_uploaded(setup):
    data, son, repo, origin = setup
    (repo / 'README.md').write_text('other commit')
    git(repo, 'add', 'README.md')
    git(repo, 'commit', '-qm', 'Other task')
    remote = git(origin, 'rev-parse', 'refs/heads/main')
    with pytest.raises(g.PublishError, match='非周更'):
        g.publish(g.build_publication(data, son, repo), repo, data)
    assert git(origin, 'rev-parse', 'refs/heads/main') == remote


def test_diverged_branches_stop_without_force_push(setup):
    data, son, repo, origin = setup
    clone = repo.parent / 'other'
    subprocess.check_call(['git', 'clone', '-q', '-b', 'main', str(origin), str(clone)])
    git(clone, 'config', 'user.name', 'Test')
    git(clone, 'config', 'user.email', 'test@example.invalid')
    (clone / 'remote.md').write_text('remote')
    git(clone, 'add', 'remote.md'); git(clone, 'commit', '-qm', 'Remote'); git(clone, 'push', '-q')
    (repo / 'local.md').write_text('local')
    git(repo, 'add', 'local.md'); git(repo, 'commit', '-qm', 'Local')
    before = git(repo, 'rev-parse', 'HEAD')
    with pytest.raises(g.PublishError, match='分叉'):
        g.publish(g.build_publication(data, son, repo), repo, data)
    assert git(repo, 'rev-parse', 'HEAD') == before


def test_missing_son_is_explicit_and_does_not_block_main(setup):
    data, son, repo, _ = setup
    (son / 'portfolio.csv').unlink()
    plan = g.build_publication(data, son, repo)
    assert plan.funds['son']['date'] is None
    assert not any(p.startswith('familyfund/son_fund/') for p in plan.files)
    assert g.publish(plan, repo, data)['status'] == 'published'


@pytest.mark.parametrize('path', ['../secret', 'familyfund/research/x.md', 'Users/secret.md',
                                 'familyfund/holdings/../../secret.md', 'familyfund/portfolio.csv'])
def test_allowlist_rejects_non_weekly_files(path):
    assert not g.allowed_file(path)


def test_publish_lock_is_shared_across_calls(setup):
    data, son, repo, _ = setup
    with g._lock(data):
        with pytest.raises(g.PublishError, match='已有发布任务'):
            g.publish(g.build_publication(data, son, repo), repo, data)


def test_foreign_stage_during_publication_is_preserved(setup, monkeypatch):
    data, son, repo, origin = setup
    real = g._git
    def race(repo, *args, **kwargs):
        result = real(repo, *args, **kwargs)
        if args[0] == 'add':
            (repo / 'README.md').write_text('concurrently staged')
            git(repo, 'add', 'README.md')
        return result
    monkeypatch.setattr(g, '_git', race)
    with pytest.raises(g.PublishError, match='其他任务的暂存'):
        g.publish(g.build_publication(data, son, repo), repo, data)
    assert git(repo, 'diff', '--cached', '--name-only') == 'README.md'
    assert git(repo, 'rev-parse', 'HEAD') == git(origin, 'rev-parse', 'refs/heads/main')


def test_external_symlink_target_is_not_overwritten(setup):
    data, son, repo, origin = setup
    external = repo.parent / 'outside.md'
    external.write_text('outside note')
    directory = repo / 'familyfund'
    directory.mkdir()
    (directory / '_dashboard.md').symlink_to(external)
    with pytest.raises(g.PublishError, match='外部软链接'):
        g.publish(g.build_publication(data, son, repo), repo, data)
    assert external.read_text() == 'outside note'
    assert git(repo, 'rev-parse', 'HEAD') == git(origin, 'rev-parse', 'refs/heads/main')


def test_unexpected_plan_path_is_rejected_before_writes(setup):
    data, son, repo, _ = setup
    plan = g.build_publication(data, son, repo)
    plan.files['README.md'] = b'forbidden'
    with pytest.raises(g.PublishError, match='允许范围'):
        g.publish(plan, repo, data)
    assert (repo / 'README.md').read_text() == 'knowledge base\n'


def test_new_manual_holding_note_invalidates_existing_plan(setup):
    data, son, repo, _ = setup
    plan = g.build_publication(data, son, repo)
    note = repo / 'familyfund/holdings/Stock.md'
    note.parent.mkdir(parents=True)
    note.write_text('new manual holding note')
    with pytest.raises(g.PublishError, match='人工笔记在发布期间发生变化'):
        g.publish(plan, repo, data)
    assert note.read_text() == 'new manual holding note'


def test_atomic_documents_preserve_file_mode_without_inheriting_directory_execute_bit(tmp_path):
    directory = tmp_path / 'notes'
    directory.mkdir(mode=0o755)
    note = directory / 'snapshot.md'
    g._write_document(note, b'first')
    assert note.stat().st_mode & 0o777 == 0o644
    note.chmod(0o600)
    g._write_document(note, b'second')
    assert note.read_bytes() == b'second'
    assert note.stat().st_mode & 0o777 == 0o600
