import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import notifier

def test_utf8_pagination_preserves_all_content_and_byte_limit():
    text=('**农夫山泉**\n> 估值与条件'*300)+'\n结束'
    pages=notifier.split_markdown(text)
    assert ''.join(pages)==text and len(pages)>1
    assert all(len(p.encode('utf-8'))<=3700 for p in pages)

def test_partial_send_failure_does_not_prevent_remaining_pages(monkeypatch):
    calls=[]
    monkeypatch.setattr(notifier,'_send_webhook',lambda text:(calls.append(text) or len(calls)!=1))
    assert not notifier.send_markdown_messages('中文内容'*2000)
    assert len(calls)>1 and all(len(c.encode())<=4096 for c in calls)

def test_market_summary_keeps_dividend_and_actual_date_notes():
    text=notifier._format_message({},extra_sections='红利低波\n指数日期2026-12-23')
    assert '红利低波' in text and '2026-12-23' in text and '以标注日期为准' in text
