"""notifier.py — 企业微信群机器人推送

职责：
  1. 判断今天是否为 A 股交易日
  2. 将 market_monitor.get_market_data() 的结果格式化为 Markdown 消息
  3. POST 到企业微信群机器人 Webhook（带重试）

环境变量：
  WXWORK_WEBHOOK_URL  企业微信群机器人 Webhook 完整 URL（必填）
"""

import json
import logging
import os
import time
from datetime import date

import requests

from market_monitor import (
    TARGETS,
    compute_bias,
    compute_pe_signal,
    compute_qvix_signal,
    compute_vix_signal,
    compute_vxn_signal,
    lookup_a_share_multiplier,
    lookup_gold_multiplier,
    lookup_multiplier,
)

logger = logging.getLogger(__name__)

_WEBHOOK_URL = os.environ.get('WXWORK_WEBHOOK_URL', '')
_TIMEOUT     = 10   # HTTP 请求超时秒数
_MAX_RETRIES = 3
_RETRY_DELAY = 5    # 重试间隔秒数


# ══════════════════════════════════════════════════════════════
# 交易日判断
# ══════════════════════════════════════════════════════════════

def _is_trading_day(today: date | None = None) -> bool:
    """判断指定日期（默认今天）是否为 A 股交易日。

    使用 akshare.tool_trade_date_hist_sina() 获取完整交易日历。
    失败时保守返回 True（宁可多推送，不漏推送）。
    """
    if today is None:
        today = date.today()

    # 快速排除周末
    if today.weekday() >= 5:
        return False

    try:
        import akshare as ak
        df = ak.tool_trade_date_hist_sina()
        # 列名通常为 'trade_date'，值为 datetime.date 或字符串
        col = df.columns[0]
        dates = set(str(d)[:10] for d in df[col])
        return today.isoformat() in dates
    except Exception as e:
        logger.warning(f"交易日历获取失败，保守返回 True: {e}")
        return True


# ══════════════════════════════════════════════════════════════
# 消息格式化
# ══════════════════════════════════════════════════════════════

def _fmt_bias_cell(bias_val: float | None, signal: str, emoji: str) -> str:
    """格式化单个乖离率单元格，如 '⚪ 正常 (+2.1%)'。"""
    if bias_val is None:
        return '⚠️ 无数据'
    sign = '+' if bias_val >= 0 else ''
    return f'{emoji} {signal} ({sign}{bias_val:.1f}%)'


def _format_message(market_data: dict, stale_cache: bool = False, extra_sections: str = '') -> str:
    """将 market_data 渲染为企业微信 Markdown 字符串。"""
    today = date.today().isoformat()
    header = f'📊 **市场温度计** {today}'
    if stale_cache:
        header += '\n> ⚠️ 数据拉取超时，以下为缓存数据，仅供参考'
    lines = [header, '']

    # ── 乖离率 ──
    lines.append('**乖离率**')
    for key, cfg in TARGETS.items():
        entry = market_data.get(key)
        if entry is None:
            lines.append(f'> {cfg["name"]}　⚠️ 数据不可用')
            continue

        bias   = compute_bias(entry)
        p_ma   = cfg['primary_ma']
        signal = bias[f'signal{p_ma}']
        emoji  = bias[f'emoji{p_ma}']
        b_val  = bias[f'bias{p_ma}']
        price  = entry.get('price', 0)

        cell = _fmt_bias_cell(b_val, signal, emoji)
        lines.append(f'> {cfg["name"]}　{price:,.0f}　MA{p_ma} {cell}')

    lines.append('')

    # ── 恐慌指数 ──
    lines.append('**恐慌指数**')
    vix_entry  = market_data.get('vix')
    vxn_entry  = market_data.get('vxn')
    qvix_entry = market_data.get('qvix')
    vix_val    = vix_entry.get('price')  if vix_entry  else None
    vxn_val    = vxn_entry.get('price')  if vxn_entry  else None
    qvix_val   = qvix_entry.get('price') if qvix_entry else None

    vix_label,  vix_emoji  = compute_vix_signal(vix_val)
    vxn_label,  vxn_emoji  = compute_vxn_signal(vxn_val)
    qvix_label, qvix_emoji = compute_qvix_signal(qvix_val)

    vix_str  = f'{vix_val:.1f} {vix_emoji} {vix_label}'   if vix_val  else '⚠️ 无数据'
    vxn_str  = f'{vxn_val:.1f} {vxn_emoji} {vxn_label}'   if vxn_val  else '⚠️ 无数据'
    qvix_str = f'{qvix_val:.1f} {qvix_emoji} {qvix_label}' if qvix_val else '⚠️ 无数据'
    lines.append(f'> VIX {vix_str}　｜　VXN {vxn_str}　｜　QVIX {qvix_str}')

    treasury_entry = market_data.get('treasury_10y')
    treasury_val   = treasury_entry.get('price') if treasury_entry else None
    if treasury_val:
        if treasury_val >= 4.5:
            t_emoji = '🔴'
        elif treasury_val >= 3.5:
            t_emoji = '🟡'
        else:
            t_emoji = '🟢'
        lines.append(f'> 美债10Y {treasury_val:.2f}% {t_emoji}（参考）')
    lines.append('')

    # ── 定投倍数 ──
    lines.append('**定投倍数建议**')

    # 美股
    pe_sp  = _get_pe(market_data, 'pe_sp500')
    pe_ndx = _get_pe(market_data, 'pe_ndx100')
    mult_sp  = lookup_multiplier(pe_sp,  vix_val, 'sp500')
    mult_ndx = lookup_multiplier(pe_ndx, vxn_val, 'ndx100')

    sp_str  = f'PE {pe_sp:.1f} × VIX {vix_val:.1f} → **{mult_sp}**'   if pe_sp and vix_val else '⚠️ 数据不完整'
    ndx_str = f'PE {pe_ndx:.1f} × VXN {vxn_val:.1f} → **{mult_ndx}**' if pe_ndx and vxn_val else '⚠️ 数据不完整'
    lines.append(f'> 标普500　{sp_str}')
    lines.append(f'> 纳指100　{ndx_str}')

    # A股
    pe_csi300   = _get_pe(market_data, 'pe_csi300')
    pe_csi_a500 = _get_pe(market_data, 'pe_csi_a500')
    mult_csi300   = lookup_a_share_multiplier(pe_csi300,   qvix_val, 'csi300')
    mult_csi_a500 = lookup_a_share_multiplier(pe_csi_a500, qvix_val, 'csi_a500')

    c300_str  = f'PE {pe_csi300:.1f} × QVIX {qvix_val:.1f} → **{mult_csi300}**'   if pe_csi300  and qvix_val else '⚠️ 数据不完整'
    a500_str  = f'PE {pe_csi_a500:.1f} × QVIX {qvix_val:.1f} → **{mult_csi_a500}**' if pe_csi_a500 and qvix_val else '⚠️ 数据不完整'
    lines.append(f'> CSI300　　{c300_str}')
    lines.append(f'> 中证A500　{a500_str} _(PE代理:中证500)_')

    # 黄金（矩阵策略经回测验证失效，建议固定定投，此处仅展示乖离率供参考）
    gold_entry  = market_data.get('gold')
    gold_bias200 = None
    if gold_entry:
        gold_bias = compute_bias(gold_entry)
        gold_bias200 = gold_bias.get('bias200')
    mult_gold = lookup_gold_multiplier(gold_bias200, vix_val)
    if gold_bias200 is not None and vix_val:
        gold_str = f'乖离(MA200) {gold_bias200:+.1f}% × VIX {vix_val:.1f} → {mult_gold} ⚠️固定定投更优'
    else:
        gold_str = '⚠️ 数据不完整'
    lines.append(f'> 黄金　　　{gold_str}')

    lines.append('')
    if extra_sections:
        lines.extend([extra_sections, ''])
    lines.append('> 各市场/栏目日期可能不同，以标注日期为准；仅供复核，不构成自动交易指令。')

    return '\n'.join(lines)


def _get_pe(market_data: dict, key: str) -> float | None:
    """从 market_data 取 PE 值，优先 manual_override。"""
    entry = market_data.get(key)
    if entry is None:
        return None
    return entry.get('manual_override') or entry.get('value')


# ══════════════════════════════════════════════════════════════
# Webhook 发送
# ══════════════════════════════════════════════════════════════

def _send_webhook(text: str, url: str | None = None) -> bool:
    """POST Markdown 消息到企业微信 Webhook，失败时重试最多3次。"""
    webhook_url = url or _WEBHOOK_URL
    if not webhook_url:
        logger.error("WXWORK_WEBHOOK_URL 未设置")
        return False

    payload = {'msgtype': 'markdown', 'markdown': {'content': text}}

    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            resp = requests.post(
                webhook_url,
                json=payload,
                timeout=_TIMEOUT,
            )
            body = resp.json()
            if body.get('errcode') == 0:
                logger.info(f"推送成功 (attempt {attempt})")
                return True
            logger.warning('企业微信返回错误 (attempt %s): code=%s', attempt, body.get('errcode'))
        except Exception as e:
            logger.warning('推送失败 (attempt %s): %s', attempt, type(e).__name__)

        if attempt < _MAX_RETRIES:
            time.sleep(_RETRY_DELAY)

    return False


# ══════════════════════════════════════════════════════════════
# 公开入口
# ══════════════════════════════════════════════════════════════

def send_market_summary(market_data: dict, stale_cache: bool = False,
                        extra_sections: str = '', check_trading_day: bool = True) -> bool:
    """判断交易日，格式化并推送市场温度计摘要。

    非交易日直接返回 True（跳过，不算失败）。
    推送失败时发送一条简短错误通知。
    stale_cache=True 时在消息头加 ⚠️ 提示，告知数据来自缓存。
    """
    today = date.today()

    if check_trading_day and not _is_trading_day(today):
        logger.info(f"{today} 非交易日，跳过推送")
        print(f"{today} 非交易日，跳过推送")
        return True

    # 检查是否有任何数据
    has_data = any(
        market_data.get(k) is not None
        for k in list(TARGETS.keys()) + ['vix', 'qvix']
    )

    if not has_data:
        error_msg = f'⚠️ **市场温度计** {today.isoformat()}\n\n所有数据源均不可用，请检查 EC2 网络或数据接口。'
        logger.error("所有数据不可用，发送错误通知")
        return _send_webhook(error_msg)

    text = _format_message(market_data, stale_cache=stale_cache, extra_sections=extra_sections)
    print(text)  # 同时输出到日志
    return send_markdown_messages(text)


def split_markdown(text: str, max_bytes: int = 3700) -> list[str]:
    """Split at paragraph/line boundaries, respecting WeCom's UTF-8 byte limit."""
    if max_bytes < 100:
        raise ValueError('消息长度预算过小')
    pages, current = [], ''
    for paragraph in text.splitlines(keepends=True):
        for char in paragraph:
            if len((current + char).encode('utf-8')) > max_bytes:
                cut = current.rfind('\n\n')
                if cut < max(0, len(current) // 3):
                    cut = current.rfind('\n')
                if cut > 0:
                    cut += 1
                    pages.append(current[:cut])
                    current = current[cut:]
                else:
                    pages.append(current)
                    current = ''
            current += char
    if current:
        pages.append(current)
    return pages


def send_markdown_messages(text: str) -> bool:
    pages = split_markdown(text)
    successes = []
    for i, page in enumerate(pages, 1):
        prefix = f'📄 {i}/{len(pages)}\n' if len(pages) > 1 else ''
        successes.append(_send_webhook(prefix + page))
    return bool(successes) and all(successes)
