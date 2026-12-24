#!/usr/bin/env python3
"""Generate the private knowledge-base notification manifest before committing."""
import argparse
import json
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from push_manifest import export_manifest

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', default=os.environ.get('FAMILYFUND_DATA'))
    parser.add_argument('--repo', default=None)
    args = parser.parse_args()
    if not args.data_dir:
        parser.error('FAMILYFUND_DATA或--data-dir必填')
    print(json.dumps(export_manifest(args.data_dir, args.repo), ensure_ascii=False))
