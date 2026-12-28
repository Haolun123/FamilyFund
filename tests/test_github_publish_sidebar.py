import ast
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))


def app(tmp_path, monkeypatch, fail=False, sample=False):
    import github_publish as g
    import push_manifest
    csv = tmp_path / ('portfolio_sample.csv' if sample else 'portfolio.csv')
    csv.write_text('saved account')
    calls, builds = [], []
    def build(*args):
        builds.append(csv.read_text())
        return SimpleNamespace(funds={}, files={})
    def publish(plan, repo, data_dir):
        calls.append(csv.read_text())
        if fail:
            raise g.PublishError('GitHub推送失败；本地提交已保留，可再次点击发布重试。')
        return {'commit': 'a' * 40, 'status': 'published'}
    monkeypatch.setattr(g, 'input_version', lambda *args: csv.read_text())
    monkeypatch.setattr(g, 'build_publication', build)
    monkeypatch.setattr(g, 'publish', publish)
    monkeypatch.setattr(g, 'read_receipt', lambda *args: {})
    monkeypatch.setattr(g, 'publication_status', lambda *args: {
        'funds': {'main': {'date': '2026-12-25', 'published_date': '2026-12-18', 'status': 'pending'},
                  'son': {'date': '2026-12-21', 'published_date': '2026-12-14', 'status': 'pending'}},
        'pending': ['familyfund/snapshots/2026-12-25.md'], 'error': None})
    monkeypatch.setattr(push_manifest, 'knowledge_repo', lambda: tmp_path / 'vault')
    project = Path(__file__).resolve().parents[1]
    tree = ast.parse((project / 'dashboard/app.py').read_text())
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in {
        '_github_publication_preview', '_github_publication_status', 'render_github_publish_sidebar'}]
    code = 'import streamlit as st\nimport pandas as pd\nimport os, sys\n'
    code += 'sys.path.insert(0,' + repr(str(project / 'src')) + ')\n'
    code += '\n'.join(ast.unparse(n) for n in nodes)
    code += '\nrender_github_publish_sidebar(' + repr(str(csv)) + ')\n'
    at = AppTest.from_string(code).run()
    assert not at.exception
    return at, csv, calls, builds


def test_sidebar_shows_both_real_dates_and_publishes_current_saved_data(tmp_path, monkeypatch):
    at, csv, calls, builds = app(tmp_path, monkeypatch)
    assert any('主基金' in x.value and '2026-12-25' in x.value for x in at.markdown)
    assert any('儿子基金' in x.value and '2026-12-21' in x.value for x in at.markdown)
    csv.write_text('new saved account')
    at.button(key='github_publish').click().run()
    assert not at.exception
    assert calls == ['new saved account']
    assert csv.read_text() == 'new saved account'


def test_failed_push_remains_visible_and_does_not_change_account(tmp_path, monkeypatch):
    at, csv, calls, _ = app(tmp_path, monkeypatch, fail=True)
    at.button(key='github_publish').click().run()
    assert not at.exception
    assert any('本地提交已保留' in x.value for x in at.error)
    assert calls == ['saved account'] and csv.read_text() == 'saved account'


def test_sample_data_has_no_publish_button(tmp_path, monkeypatch):
    at, _, calls, builds = app(tmp_path, monkeypatch, sample=True)
    assert not at.button and not calls and not builds
