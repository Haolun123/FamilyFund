import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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
