import ast
import json
from pathlib import Path
import sys

import pandas as pd
import pytest

pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest

PROJECT = Path(__file__).resolve().parents[1]


def test_web_table_and_chart_use_grouped_returns_and_cash_only_as_balance():
    tree = ast.parse((PROJECT / 'dashboard/app.py').read_text())
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'render_asset_groups')
    source = 'import sys, streamlit as st, pandas as pd, plotly.express as px\n'
    source += 'sys.path.insert(0,' + repr(str(PROJECT / 'src')) + ')\n'
    source += ast.unparse(function) + '\n'
    source += "frame=pd.DataFrame([('2026-11-25','US_Blend_Fund',100,100),('2026-11-25','Company_Stock',900,900),('2026-11-25','Cash',500,500),('2026-12-25','US_Blend_Fund',110,0),('2026-12-25','Company_Stock',900,0),('2026-12-25','Cash',400,0)],columns=['Date','Asset_Class','Total_Value','Net_Cash_Flow'])\n"
    source += "render_asset_groups(frame,'test')\n"
    app = AppTest.from_string(source).run()
    assert not app.exception
    table = app.dataframe[0].value.set_index('大类')
    assert table.loc['权益', '累计收益率(TWR)'] == '+1.00%'
    assert table.loc['权益', '年化折算(TWR)'] == '+12.87%'
    assert table.loc['现金', '市值'] == '¥400'
    assert table.loc['现金', '累计收益率(TWR)'] == '—'
    assert table.loc['现金', '年化折算(TWR)'] == '—'
    assert table.loc['黄金', '累计收益率(TWR)'] == '—'
    assert table.loc['黄金', '年化折算(TWR)'] == '—'
    assert any('未满30天' in item.value for item in app.caption)
    chart = json.loads(app.get('plotly_chart')[0].proto.spec)
    assert [trace['name'] for trace in chart['data']] == ['权益']
