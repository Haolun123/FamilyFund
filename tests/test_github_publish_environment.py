import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def setup_script():
    spec = importlib.util.spec_from_file_location('github_setup', ROOT / 'scripts/setup_github_publish.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_selects_only_the_existing_identity_accepted_by_github(tmp_path):
    spec = importlib.util.spec_from_file_location('github_setup', ROOT / 'scripts/setup_github_publish.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    key = tmp_path / 'identity with spaces'
    key.write_text('test placeholder; never opened by setup parser')
    debug = 'debug1: Server accepts key: ' + str(key) + ' ED25519 SHA256:placeholder explicit'
    assert module.accepted_identity(debug) == key
    assert module.accepted_identity('debug1: Offering public key: ' + str(key) + ' ED25519') is None
    assert module.accepted_identity('debug1: Server accepts key: /missing/path RSA SHA256:placeholder') is None


def test_refresh_trusted_hosts_preserves_existing_mount_inode_and_metadata(tmp_path):
    module = setup_script()
    destination = tmp_path / 'github_known_hosts'
    destination.write_text('old trusted entry\n')
    destination.chmod(0o640)
    before = destination.stat()
    # An open descriptor models the existing inode used by the Docker bind mount.
    with destination.open() as mounted:
        module.write_trusted_hosts(tmp_path, 'verified replacement entry\n')
        assert mounted.read() == 'verified replacement entry\n'
    after = destination.stat()
    assert (after.st_ino, after.st_uid, after.st_gid, after.st_mode) == (
        before.st_ino, before.st_uid, before.st_gid, before.st_mode)
    assert destination.read_text() == 'verified replacement entry\n'
    assert not list(tmp_path.glob('.github_hosts_*'))


def test_first_trusted_hosts_write_and_symlink_rejection(tmp_path):
    module = setup_script()
    directory = tmp_path / 'local'
    module.write_trusted_hosts(directory, 'verified initial entry\n')
    destination = directory / 'github_known_hosts'
    assert destination.read_text() == 'verified initial entry\n'
    assert not list(directory.glob('.github_hosts_*'))
    target = tmp_path / 'external'
    target.write_text('unchanged\n')
    destination.unlink()
    destination.symlink_to(target)
    with pytest.raises(RuntimeError, match='软链接'):
        module.write_trusted_hosts(directory, 'replacement\n')
    assert target.read_text() == 'unchanged\n'


def test_container_uses_agent_forwarding_and_trusted_host_keys_without_private_key_mounts():
    compose = (ROOT / 'docker-compose.yml').read_text()
    assert 'SSH_AUTH_SOCK=/run/host-services/ssh-auth.sock' in compose
    assert 'source: /run/host-services/ssh-auth.sock' in compose
    assert 'target: /etc/ssh/ssh_known_hosts' in compose
    assert '.ssh:/root/.ssh' not in compose and 'id_rsa' not in compose and 'id_ed25519' not in compose
    assert 'git openssh-client' in (ROOT / 'Dockerfile').read_text()
    requirements = (ROOT / 'requirements.txt').read_text()
    assert 'streamlit==1.57.0' in requirements
    assert 'mcp[cli]==1.27.1' in requirements
