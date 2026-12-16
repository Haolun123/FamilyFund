import json
import os
from pathlib import Path
import subprocess
import sys

LAUNCHER = Path(__file__).resolve().parents[1] / 'scripts' / 'run_daily_push.sh'

def prepare_runtime(tmp_path, code, with_env=True):
    runtime = tmp_path / 'runtime with spaces'
    repo = runtime / 'familyfund'
    (repo / 'scripts').mkdir(parents=True)
    (runtime / 'logs').mkdir()
    (runtime / 'familyfund-venv' / 'bin').mkdir(parents=True)
    (runtime / 'familyfund-venv' / 'bin' / 'python').symlink_to(sys.executable)
    (repo / 'scripts' / 'daily_push.py').write_text(code)
    if with_env:
        # Deliberately omit export: the launcher must export sourced values.
        (runtime / 'familyfund.env').write_text(
            "FAMILYFUND_DATA='/test/data with spaces'\nMARKET_LAUNCH_TEST='dummy-value'\n"
        )
    binaries = tmp_path / 'bin'
    binaries.mkdir()
    timeout = binaries / 'timeout'
    timeout.write_text('#!/bin/sh\nshift\nexec "$@"\n')
    timeout.chmod(0o755)
    env = {**os.environ, 'FAMILYFUND_RUNTIME_HOME': str(runtime),
           'PATH': str(binaries) + os.pathsep + os.environ.get('PATH', '')}
    return runtime, repo, env

def test_cron_shell_loads_environment_and_preserves_paths(tmp_path):
    code = """import json, os, sys
print(json.dumps({'cwd': os.getcwd(), 'data': os.environ['FAMILYFUND_DATA'],
                  'value': os.environ['MARKET_LAUNCH_TEST'], 'args': sys.argv[1:]}))
"""
    runtime, repo, env = prepare_runtime(tmp_path, code)
    result = subprocess.run(['/bin/sh', str(LAUNCHER)], env=env, capture_output=True, text=True)
    assert result.returncode == 0
    assert result.stdout == result.stderr == ''
    logged = json.loads((runtime / 'logs' / 'push.log').read_text())
    assert logged == {'cwd': str(repo), 'data': '/test/data with spaces',
                      'value': 'dummy-value', 'args': []}

def test_python_failure_is_logged_and_returned(tmp_path):
    code = "import sys\nprint('started', flush=True)\nprint('test failure', file=sys.stderr)\nsys.exit(17)\n"
    runtime, _, env = prepare_runtime(tmp_path, code)
    result = subprocess.run(['/bin/sh', str(LAUNCHER)], env=env, capture_output=True, text=True)
    assert result.returncode == 17
    log = (runtime / 'logs' / 'push.log').read_text()
    assert 'started' in log and 'test failure' in log

def test_missing_environment_is_visible_in_push_log(tmp_path):
    runtime, _, env = prepare_runtime(tmp_path, "raise AssertionError('must not start')\n", with_env=False)
    result = subprocess.run(['/bin/sh', str(LAUNCHER)], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert 'familyfund.env' in (runtime / 'logs' / 'push.log').read_text()
