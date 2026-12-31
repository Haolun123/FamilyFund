#!/usr/bin/env python3
"""One-time host setup for Docker Desktop SSH-agent Git publication. No private-key copies."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def accepted_identity(debug):
    """Select only the existing identity actually accepted by GitHub, never enumerate its contents."""
    for line in debug.splitlines():
        if 'Server accepts key: ' in line:
            record = line.split('Server accepts key: ', 1)[1]
            match = re.match(r'(.+?)\s+(?:RSA|ED25519|ECDSA|DSA|ED25519-SK|ECDSA-SK)\s+', record)
            if match and Path(match[1]).expanduser().is_file():
                return Path(match[1]).expanduser()
    return None


def write_trusted_hosts(directory, hosts):
    """Keep an existing bind-mounted file's inode when refreshing trusted keys."""
    directory = Path(directory)
    directory.mkdir(exist_ok=True)
    destination = directory / 'github_known_hosts'
    if destination.is_symlink():
        raise RuntimeError('可信主机文件不能是软链接；没有修改配置。')
    fd, temporary = tempfile.mkstemp(dir=directory, prefix='.github_hosts_')
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(hosts)
            stream.flush()
            os.fsync(stream.fileno())
        if destination.exists():
            # Atomic replacement can invalidate Docker Desktop's file bind mount.
            # Preserve owner/mode and inode; a concurrent reader may briefly fail
            # verification, but strict host verification remains enabled.
            with open(temporary, 'rb') as source, destination.open('wb') as target:
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
        else:
            os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    repo = Path(os.environ.get('FAMILYFUND_KNOWLEDGE_REPO',
                '~/Library/Mobile Documents/iCloud~md~obsidian/Documents/vault')).expanduser()
    if not (repo / '.git').is_dir():
        raise RuntimeError('未找到本机知识库Git仓库，请检查本地配置。')
    def run(command, **kwargs):
        return subprocess.run(command, capture_output=True, text=True, timeout=20, **kwargs)
    auth = run(['ssh', '-v', '-oBatchMode=yes', '-oConnectTimeout=8', '-oStrictHostKeyChecking=yes', '-T', 'git@github.com'])
    if 'successfully authenticated' not in auth.stdout + auth.stderr:
        raise RuntimeError('宿主机GitHub SSH认证未通过；没有修改任何配置。')
    agent = run(['ssh-add', '-l'])
    trusted = run(['ssh-keygen', '-F', 'github.com', '-f', str(Path.home() / '.ssh/known_hosts')])
    hosts = '\n'.join(line for line in trusted.stdout.splitlines() if line and not line.startswith('#')) + '\n'
    if not hosts.strip():
        raise RuntimeError('未找到已验证的GitHub主机公钥；不会关闭主机验证。')
    identity = accepted_identity(auth.stderr) if agent.returncode != 0 else None
    if agent.returncode != 0 and identity is None:
        raise RuntimeError('SSH agent未加载GitHub身份，需先在宿主机解锁现有身份。')
    author = {field: run(['git', 'config', '--get', 'user.' + field], cwd=repo).stdout.strip()
              for field in ['name', 'email']}
    if not all(author.values()):
        raise RuntimeError('宿主机Git提交身份未配置。')
    if args.write:
        if identity is not None:
            added = run(['ssh-add', '--apple-use-keychain', str(identity)],
                        stdin=subprocess.DEVNULL, env={**os.environ, 'SSH_ASKPASS_REQUIRE': 'never'})
            if added.returncode:
                raise RuntimeError('现有密钥未能加入agent；请在宿主机解锁后重试。私钥没有被复制。')
        write_trusted_hosts(root / '.local', hosts)
        for field, value in author.items():
            result = run(['git', 'config', '--local', 'user.' + field, value], cwd=repo)
            if result.returncode:
                raise RuntimeError('知识库提交身份配置失败。')
    print(json.dumps({'host_github_authentication': True, 'agent_loaded': args.write or agent.returncode == 0,
                      'trusted_github_hosts_prepared': args.write, 'private_keys_copied': False,
                      'host_commit_identity_reused': args.write}, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else '本地配置或连接检查失败；请检查SSH agent和Git。')
        raise SystemExit(1)
