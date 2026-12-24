#!/usr/bin/env python3
"""Weekday market/dividend and holding notifications, with a Git-backed manifest."""
import argparse
import json
import logging
import os
import signal
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from market_monitor import get_market_data, _load_cache, append_vol_snapshot
from fundamentals import append_fundamentals_snapshot
from notifier import _format_message, send_markdown_messages, split_markdown
from dividend_monitor import get_dividend_monitor_data
from daily_positions import collect_positions, positions_from_cache, format_positions, format_dividend, sync_footer
from push_manifest import sync_manifest, knowledge_repo

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
FETCH_TIMEOUT_SEC = 180


class _Timeout(BaseException):
    """Do not let a library's broad Exception handler swallow the stage deadline."""


def _timeout_handler(signum, frame):
    raise _Timeout()


def _bounded(seconds, operation):
    signal.signal(signal.SIGALRM, _timeout_handler)
    signal.alarm(seconds)
    try:
        return operation()
    finally:
        signal.alarm(0)


def assemble_reports(data_dir, repo, refresh_repo=True):
    data_dir = Path(data_dir)
    manifest, sync = None, {'status': 'cached', 'error': '尚无有效清单'}
    try:
        manifest, sync = _bounded(40, lambda: sync_manifest(repo, data_dir, refresh=refresh_repo))
        logging.info('知识库副本: %s', json.dumps(sync, ensure_ascii=False))
    except (Exception, _Timeout):
        logging.warning('知识库暂无有效副本；继续生成市场摘要')
    using_cache = False
    try:
        market = _bounded(FETCH_TIMEOUT_SEC, lambda: get_market_data(force_refresh=True))
    except (Exception, _Timeout):
        market, using_cache = _load_cache(), True
    market = market or {}
    if not using_cache:
        try:
            _bounded(45, lambda: append_fundamentals_snapshot(str(data_dir)))
        except (Exception, _Timeout):
            logging.warning('旧基本面采集未完成；其他栏目继续')
        try:
            append_vol_snapshot(str(data_dir), market)
        except Exception:
            logging.warning('波动率历史未更新')
    try:
        dividend = _bounded(60, lambda: get_dividend_monitor_data(str(data_dir), force_refresh=True))
    except (Exception, _Timeout):
        dividend = {'status': 'error'}
    if dividend.get('status') != 'ok':
        try:
            dividend = json.loads((data_dir/'cache/dividend_monitor_cache.json').read_text())
            dividend['using_cache'] = True
        except (OSError, ValueError):
            dividend = {'status': 'error'}
    extra = format_dividend(dividend) + '\n\n' + sync_footer(sync)
    market_text = _format_message(market, stale_cache=using_cache, extra_sections=extra)
    if manifest is None:
        position_text = '📋 **持仓个股每日估值**\n> 尚无有效已发布清单，未猜测持仓或交易目标。'
    else:
        try:
            rows = _bounded(120, lambda: collect_positions(manifest, data_dir))
        except (Exception, _Timeout):
            logging.warning('部分个股拉取未完成，按标的保留缓存/缺失状态')
            rows = positions_from_cache(manifest, data_dir)
        position_text = format_positions(rows, sync)
    return market_text, position_text, sync


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true', help='允许周末运行')
    parser.add_argument('--dry-run', action='store_true', help='生成真实数据预览，不发送消息')
    parser.add_argument('--no-sync', action='store_true', help='只验证已提交本地副本，不访问Git远程')
    args = parser.parse_args()
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    # A-share holidays must not suppress US/HK/Europe updates.
    if today.weekday() >= 5 and not args.force:
        return 0
    data_dir = os.environ.get('FAMILYFUND_DATA', os.path.expanduser('~/data'))
    reports = assemble_reports(data_dir, knowledge_repo(), refresh_repo=not args.no_sync)
    if args.dry_run:
        output = Path(data_dir)/'cache/daily_push_preview.json'
        from push_manifest import atomic_json
        atomic_json(output, {'generated_at': datetime.now().astimezone().isoformat(),
                             'market_dividend': reports[0], 'positions': reports[1],
                             'sync': reports[2], 'page_bytes': [[len(p.encode('utf-8')) for p in split_markdown(text)] for text in reports[:2]]})
        print(json.dumps({'dry_run': True, 'message_groups': 2,
                          'page_bytes': [[len(p.encode('utf-8')) for p in split_markdown(text)] for text in reports[:2]],
                          'preview_saved': True}, ensure_ascii=False))
        return 0
    success = [send_markdown_messages(text) for text in reports[:2]]
    return 0 if all(success) else 1


if __name__ == '__main__':
    sys.exit(main())
