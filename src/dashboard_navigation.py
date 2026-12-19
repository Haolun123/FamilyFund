"""Track lazy dashboard tabs without discarding inactive input widgets."""
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

TAB_STATE_KEY = 'familyfund_active_tab'
_WIDGETS_KEY = '_familyfund_tab_widget_ids'


def begin_tab_render():
    """Remember global widgets registered before rendering a selected tab."""
    context = get_script_run_ctx()
    return set(context.widget_ids_this_run) if context is not None else set()


def finish_tab_render(active_tab, global_widget_ids):
    """Keep other tabs' values while allowing replaced active widgets to expire."""
    context = get_script_run_ctx()
    if context is None:
        return
    widgets_by_tab = dict(st.session_state.get(_WIDGETS_KEY, {}))
    widgets_by_tab[active_tab] = set(context.widget_ids_this_run) - global_widget_ids
    st.session_state[_WIDGETS_KEY] = widgets_by_tab
    # Streamlit normally removes widgets omitted from a run. Preserve only
    # inactive tabs after rendering, so registration and trigger reset stay normal.
    for tab, widget_ids in widgets_by_tab.items():
        if tab != active_tab:
            context.widget_ids_this_run.update(widget_ids)
