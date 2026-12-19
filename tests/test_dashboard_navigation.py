from datetime import date
import json
from pathlib import Path
import sys

import pandas as pd
import pytest

pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest
from streamlit.proto.WidgetStates_pb2 import WidgetState, WidgetStates

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'src'))
from dashboard_navigation import TAB_STATE_KEY


def small_app():
    source = f'''import sys
sys.path.insert(0, {str(PROJECT/'src')!r})
import streamlit as st
import pandas as pd
from dashboard_navigation import TAB_STATE_KEY, begin_tab_render, finish_tab_render
son, ledger = st.tabs(['Son Fund', 'Ledger'], key=TAB_STATE_KEY, on_change='rerun')
initial = begin_tab_render()
if son.open:
    with son:
        st.text_area('Draft text', key='son_notes')
        st.checkbox('Confirmed', key='son_confirmed')
        if st.button('Stage trade', key='stage_trade'):
            st.session_state['trade_count'] = st.session_state.get('trade_count', 0) + 1
        edited = st.data_editor(pd.DataFrame([{{'amount': 100}}]), key='son_editor')
        st.session_state['edited_amount'] = int(edited.iloc[0].amount)
if ledger.open:
    with ledger:
        st.text_input('Ledger text', key='ledger_notes')
finish_tab_render(st.session_state[TAB_STATE_KEY], initial)
'''
    return AppTest.from_string(source, default_timeout=10).run()


def run_ui(app, label=None, editor_value=None):
    # AppTest recreates PagesManager and performs page-transition cleanup on
    # every run. Include stored server widget values, then actual browser edits.
    # Without retention, inactive values are absent here and these tests fail.
    values = {w.id: w for w in app.session_state.get_widget_states()}
    values.update({w.id: w for w in app._tree.get_widget_states().widgets})
    state = app.session_state._state
    tab_id = state._key_id_mapper.get_id_from_key(TAB_STATE_KEY)
    values[tab_id] = WidgetState(id=tab_id, string_value=label or app.session_state[TAB_STATE_KEY])
    for frame in app.dataframe:
        widget_id = frame.proto.id
        if widget_id:
            value = editor_value if editor_value is not None else app.session_state[widget_id]
            values[widget_id] = WidgetState(id=widget_id, string_value=json.dumps(value))
    app._run(widget_state=WidgetStates(widgets=list(values.values())))
    return app


def select_tab(app, label):
    run_ui(app, label=label)
    assert not app.exception


def test_switching_tabs_preserves_inputs_and_does_not_replay_buttons():
    app = small_app()
    assert not app.exception
    app.text_area[0].set_value('200,88.47,2.2607'); run_ui(app)
    app.checkbox[0].check(); run_ui(app)
    app.button[0].click(); run_ui(app)
    select_tab(app, 'Ledger')
    assert not app.text_area
    app.text_input[0].set_value('unsaved ledger draft'); run_ui(app)
    select_tab(app, 'Son Fund')
    assert app.text_area[0].value == '200,88.47,2.2607'
    assert app.checkbox[0].value is True
    assert app.session_state['trade_count'] == 1
    select_tab(app, 'Ledger')
    assert app.text_input[0].value == 'unsaved ledger draft'


def test_switching_tabs_preserves_data_editor_changes():
    app = small_app()
    assert not app.exception
    run_ui(app, editor_value={'edited_rows': {0: {'amount': 150}}, 'added_rows': [], 'deleted_rows': []})
    assert not app.exception and app.session_state['edited_amount'] == 150
    select_tab(app, 'Ledger')
    select_tab(app, 'Son Fund')
    assert app.session_state['edited_amount'] == 150


def test_replaced_active_widgets_do_not_accumulate():
    source = f'''import sys
sys.path.insert(0, {str(PROJECT/'src')!r})
import streamlit as st
from dashboard_navigation import TAB_STATE_KEY, begin_tab_render, finish_tab_render
first, second = st.tabs(['First', 'Second'], key=TAB_STATE_KEY, on_change='rerun')
initial = begin_tab_render()
if first.open:
    with first:
        st.text_input('Versioned input', key='version_' + str(st.session_state.get('version', 0)))
finish_tab_render(st.session_state[TAB_STATE_KEY], initial)
'''
    app = AppTest.from_string(source).run()
    app.text_input[0].set_value('old'); run_ui(app)
    app.session_state['version'] = 1
    run_ui(app)
    assert not app.exception
    assert 'version_0' not in app.session_state


def test_full_dashboard_son_tab_skips_other_tabs_network_calls(tmp_path, monkeypatch):
    import streamlit as st
    import market_monitor
    import fundamentals
    import position_percentile
    import fx_service
    import son_bookkeeping
    st.cache_data.clear()
    main = tmp_path / 'data'
    son = tmp_path / 'son'
    main.mkdir(); son.mkdir()
    frame = pd.DataFrame([
        dict(Date='2026-10-30', Asset_Class='US_Growth_Fund', Platform='场外基金',
             Name='南方纳指100 I类', Code='021000', Currency='CNY', Exchange_Rate=1.,
             Shares=100., Current_Price=2., Total_Value=200., Net_Cash_Flow=200.),
        dict(Date='2026-10-30', Asset_Class='Cash', Platform='专属账户', Name='现金',
             Code='CASH', Currency='CNY', Exchange_Rate=1., Shares=1000.,
             Current_Price=1., Total_Value=1000., Net_Cash_Flow=1000.)])
    for directory in [main, son]:
        frame.to_csv(directory/'portfolio.csv', index=False)
    before = (son/'portfolio.csv').read_bytes()
    monkeypatch.setenv('FAMILYFUND_DATA', str(main))
    monkeypatch.setenv('FAMILYFUND_SON_DATA', str(son))
    monkeypatch.setattr(son_bookkeeping, 'today_beijing', lambda: date(2026, 11, 14))
    def hidden_fetch(*args, **kwargs):
        raise AssertionError('A hidden tab attempted a network fetch')
    monkeypatch.setattr(market_monitor, 'get_market_data', hidden_fetch)
    monkeypatch.setattr(fundamentals, 'get_all_fundamentals', hidden_fetch)
    monkeypatch.setattr(position_percentile, 'get_position_data', hidden_fetch)
    monkeypatch.setattr(fx_service, 'get_exchange_rate', hidden_fetch)
    monkeypatch.setattr(fx_service, 'load_sap_price_cache', lambda: None)
    source = (PROJECT/'dashboard/app.py').read_text().replace(
        'BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))',
        f'BASE_DIR = {str(tmp_path)!r}', 1)
    source = f'''import sys
sys.path.insert(0, {str(PROJECT/'src')!r})
''' + source
    app = AppTest.from_string(source, default_timeout=15)
    app.session_state[TAB_STATE_KEY] = 'Son Fund'
    app.run()
    assert not app.exception
    assert any('Son Fund' in header.value for header in app.header)
    assert any(button.label == '💾 保存子基金快照' for button in app.button)
    assert app.session_state['son_update_template'].iloc[-1].Total_Value == 1000
    assert (son/'portfolio.csv').read_bytes() == before
