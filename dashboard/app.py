import streamlit as st
import plotly.express as px
import plotly.graph_objects as go
import pandas as pd
import os
import sys
import json
import contextlib
from datetime import date, timedelta

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from nav_engine import (
    load_portfolio, validate_portfolio, compute_fund_nav,
    compute_class_nav, compute_allocation, compute_cost_basis,
    compute_xirr, compute_sharpe, compute_calmar, compute_attribution,
    load_target_allocation, save_target_allocation,
    CLASS_DISPLAY_NAMES, VALID_ASSET_CLASSES,
    _atomic_write_csv, update_snapshot, delete_snapshot,
    _load_risk_free_rate,
)
from fx_service import get_exchange_rate, get_stock_price, load_sap_price_cache, save_sap_price_cache
from sap_stock import load_own_sap, load_move_sap, own_sap_summary, move_sap_summary
from portfolio_report import generate_report as generate_pdf_report
from benchmark import get_benchmarks, BENCHMARK_DISPLAY_NAMES, BENCHMARK_COLORS
from fundamentals import (
    load_yf_symbols, save_yf_symbols, get_all_fundamentals,
    add_yf_symbol, remove_yf_symbol, get_yf_symbol, get_show_fundamentals, update_show_fundamentals,
)
from market_monitor import (
    get_market_data, set_pe_override, set_vol_override,
    compute_bias, compute_vix_signal, compute_vxn_signal, compute_pe_signal, compute_qvix_signal,
    lookup_multiplier, lookup_a_share_multiplier, lookup_gold_multiplier,
    lookup_gold_hedge_multiplier,
    SP500_PE_BANDS, SP500_VIX_BANDS, SP500_MATRIX,
    NDX100_PE_BANDS, NDX100_VIX_BANDS, NDX100_MATRIX,
    CSI300_PE_BANDS, CSI300_QVIX_BANDS, CSI300_MATRIX,
    CSI_A500_PE_BANDS, CSI_A500_QVIX_BANDS, CSI_A500_MATRIX,
    GOLD_BIAS_BANDS, GOLD_VIX_BANDS, GOLD_MATRIX,
    TARGETS,
)
from backtest import run_backtest, run_all_targets, _TARGET_MIN_DATES
from research_library import (
    get_reports_dir, load_ticker_map, list_tickers,
    list_ticker_files, read_analysis_md, get_report_path,
    load_decisions, get_decision, get_decision_history, format_decision_badge,
    get_position_summary, get_pool_action_list, get_style_exposure,
)
from position_percentile import get_position_data
from dashboard_navigation import TAB_STATE_KEY, begin_tab_render, finish_tab_render

# ─── Page Config ───

st.set_page_config(
    page_title="FamilyFund Dashboard",
    page_icon="📊",
    layout="wide",
)

# ─── Data Loading (cached) ───

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CSV = os.path.join(BASE_DIR, 'data', 'portfolio.csv')
SAMPLE_CSV = os.path.join(BASE_DIR, 'data', 'portfolio_sample.csv')
OWN_SAP_CSV = os.path.join(BASE_DIR, 'data', 'own_sap.csv')
MOVE_SAP_CSV = os.path.join(BASE_DIR, 'data', 'move_sap.csv')


@st.cache_data(ttl=60)
def _rl_load_ticker_map(reports_dir):
    return load_ticker_map(reports_dir)

@st.cache_data(ttl=60)
def _rl_list_tickers(reports_dir):
    return list_tickers(reports_dir)

@st.cache_data(ttl=60)
def _rl_list_files(reports_dir, folder_name):
    return list_ticker_files(reports_dir, folder_name)

@st.cache_data(ttl=60)
def _rl_read_md(reports_dir, folder_name, filename):
    return read_analysis_md(reports_dir, folder_name, filename)

@st.cache_data(ttl=60)
def _rl_load_decisions(reports_dir):
    return load_decisions(reports_dir)


@st.cache_data
def load_data(csv_path):
    df = load_portfolio(csv_path)
    if df is None:
        return None, None, None, None, None, None
    errors, warnings = validate_portfolio(df)
    if errors:
        return None, None, None, None, None, None
    fund_nav = compute_fund_nav(df)
    class_nav = compute_class_nav(df)
    allocation = compute_allocation(df)
    cost_basis = compute_cost_basis(
        df,
        own_sap_csv=OWN_SAP_CSV if os.path.exists(OWN_SAP_CSV) else None,
        move_sap_csv=MOVE_SAP_CSV if os.path.exists(MOVE_SAP_CSV) else None,
    )
    xirr = compute_xirr(df)
    sharpe = compute_sharpe(fund_nav, data_dir=os.path.dirname(csv_path))
    calmar = compute_calmar(fund_nav)
    return df, fund_nav, class_nav, allocation, cost_basis, xirr, sharpe, calmar


# Pick the best available data file
csv_path = DEFAULT_CSV if os.path.exists(DEFAULT_CSV) else SAMPLE_CSV
raw_df, fund_nav_df, class_nav_dict, allocation_df, cost_basis_df, xirr_value, sharpe_value, calmar_value = load_data(csv_path)

if raw_df is None:
    st.error("无法加载数据文件。请确保 data/portfolio.csv 或 data/portfolio_sample.csv 存在。")
    st.stop()

# ─── Sidebar：系统状态（仅全局信息）───

st.sidebar.title("FamilyFund")
st.sidebar.caption("家庭基金管理系统")
st.sidebar.divider()

data_name = os.path.basename(csv_path)
dates = sorted(raw_df['Date'].unique())
_latest_snap = dates[-1] if dates else '—'
_fund_start  = dates[0]  if dates else '—'

st.sidebar.markdown(f"**最新快照** {_latest_snap}")
st.sidebar.markdown(f"**建仓日期** {_fund_start}")
st.sidebar.markdown(f"**快照期数** {len(dates)} 期")
st.sidebar.markdown(f"**数据文件** `{data_name}`")

@st.cache_data(ttl=20, show_spinner=False)
def _github_publication_preview(data_dir, son_dir, repo, source_version):
    from github_publish import build_publication
    return build_publication(data_dir, son_dir, repo)


@st.cache_data(ttl=20, show_spinner=False)
def _github_publication_status(repo, source_version, _plan):
    from github_publish import publication_status
    return publication_status(_plan, repo)


def render_github_publish_sidebar(csv_path):
    from github_publish import input_version, publish, read_receipt, PublishError
    from push_manifest import knowledge_repo
    with st.sidebar.expander('📤 GitHub发布', expanded=True):
        if os.path.basename(csv_path) != 'portfolio.csv':
            st.caption('示例数据不发布到GitHub。')
            return
        data_dir = os.path.dirname(csv_path)
        son_dir = os.environ.get('FAMILYFUND_SON_DATA', os.path.join(data_dir, 'son'))
        repo = str(knowledge_repo())
        try:
            version = input_version(data_dir, son_dir, repo)
            plan = _github_publication_preview(data_dir, son_dir, repo, version)
            status = _github_publication_status(repo, version, plan)
        except Exception as exc:
            st.error(str(exc) if isinstance(exc, PublishError) else '无法读取已保存数据或知识库，请检查配置。')
            return
        labels = {'main': '主基金', 'son': '儿子基金'}
        states = {'published': '已发布', 'pending': '待发布', 'unknown': '待核验', 'no_data': '无数据'}
        for key, fund in status['funds'].items():
            st.markdown('**' + labels[key] + '** ' + (fund['date'] or '—') + ' · ' + states[fund['status']])
            st.caption('GitHub上次已知快照：' + (fund['published_date'] or '—'))
        st.caption('日期来自已保存CSV；同日修改按内容识别。点击发布会核验GitHub版本，不重新拉取净值。')
        if status.get('error'):
            st.caption(status['error'])
        if status['pending']:
            with st.expander('查看待发布文件（' + str(len(status['pending'])) + '）'):
                for path in status['pending']:
                    st.text(path)
        receipt = read_receipt(data_dir)
        if receipt.get('status') == 'published':
            stamp = pd.Timestamp(receipt['pushed_at']).tz_convert('Asia/Shanghai').strftime('%m-%d %H:%M')
            st.caption('上次推送：' + stamp + ' · ' + receipt['commit'][:7])
        elif receipt.get('error'):
            st.warning(receipt['error'])
        if st.button('📤 发布到GitHub', key='github_publish', type='primary'):
            try:
                with st.spinner('核对已保存数据并发布到GitHub…'):
                    # Rebuild at click time; never publish a cached or unsaved draft.
                    from github_publish import build_publication
                    fresh = build_publication(data_dir, son_dir, repo)
                    result = publish(fresh, repo, data_dir)
                _github_publication_preview.clear()
                _github_publication_status.clear()
                st.success('已发布 · ' + result['commit'][:7])
                st.rerun()
            except Exception as exc:
                _github_publication_preview.clear()
                _github_publication_status.clear()
                st.error(str(exc) if isinstance(exc, PublishError) else '发布失败，已保存数据保留，请稍后重试。')


render_github_publish_sidebar(csv_path)


def render_asset_groups(frame, key, date_start=None, date_end=None):
    from asset_group_performance import compute_asset_group_performance, format_asset_group_summary, GROUP_LABELS
    performance = compute_asset_group_performance(frame)
    if performance.summary.empty:
        return
    st.subheader('大类收益统计')
    st.caption(f'截至快照 {performance.date}。合并大类市值和资金流后计算份额净值；现金只展示余额和占比。')
    st.dataframe(format_asset_group_summary(performance), use_container_width=True, hide_index=True)
    st.caption('年化折算按各大类起始日至最新快照的累计TWR换算，未满30天显示“—”，不代表未来收益；本期收益为最近两次快照之间的收益，累计盈亏含已实现部分。')
    if performance.navs:
        lines = []
        for group, nav in performance.navs.items():
            line = nav.copy()
            if date_start is not None:
                line = line[line.Date >= date_start]
            if date_end is not None:
                line = line[line.Date <= date_end]
            line['大类'] = GROUP_LABELS[group]
            lines.append(line)
        chart = pd.concat(lines, ignore_index=True)
        if not chart.empty:
            fig = px.line(chart, x='Date', y='NAV', color='大类', title='大类净值走势',
                          labels={'Date': '快照日期', 'NAV': '单位净值'})
            fig.add_hline(y=1.0, line_dash='dash', line_color='gray', opacity=.4)
            st.plotly_chart(fig, use_container_width=True, key='asset_group_nav_' + key)

# ─── Portfolio Tab 控件（在 Tab 内使用，此处预先计算所需变量）───

# 日期范围、类别筛选、基准对比 → 移至 Portfolio Tab 顶部
# 以下变量在 Tab1 内部定义，此处设默认值供其他 Tab 引用
date_start = dates[0]  if dates else ''
date_end   = dates[-1] if dates else ''
all_classes   = sorted(c for c in raw_df['Asset_Class'].unique() if c != 'Cash')
display_map   = {cls: CLASS_DISPLAY_NAMES.get(cls, cls) for cls in raw_df['Asset_Class'].unique()}
selected_classes  = all_classes
selected_benchmarks = []
benchmark_data    = {}
fund_start_date   = raw_df['Date'].min()

# Filter data（默认全量，Tab1 内部会用用户选择后的值覆盖本地变量）
filtered_raw  = raw_df
filtered_fund = fund_nav_df

# ─── Global session_state initialization ───
# Must run before any tab widgets to prevent widget value= overriding cache
if 'sap_price_initialized' not in st.session_state:
    _sap_cache = load_sap_price_cache()
    if _sap_cache:
        st.session_state['sap_current_price'] = _sap_cache['price_eur']
        st.session_state['sap_fx_rate'] = _sap_cache['fx_rate']
    st.session_state['sap_price_initialized'] = True

# ─── Tabs ───

tab_dashboard, tab_update, tab_son, tab_sap, tab_market, tab_planning, tab_research, tab_backtest, tab_quarterly = st.tabs(
    ["Portfolio", "Ledger", "Son Fund", "SAP", "Market", "Planning", "Research", "Backtest", "Quarterly"], key=TAB_STATE_KEY, on_change="rerun"
)
_global_widget_ids = begin_tab_render()

# ═══════════════════════════════════════════════════════════
# Tab 1: Dashboard
# ═══════════════════════════════════════════════════════════

if tab_dashboard.open:
    with tab_dashboard:

        # 加载目标配置比例（不缓存，用户可能刚修改过）
        target_alloc = load_target_allocation(os.path.dirname(csv_path))

        # ─── Portfolio 筛选控件 ───
        with st.expander("🔧 图表显示与导出", expanded=False):
            st.caption("⚠️ 日期范围仅作用于本页折线图（基金净值、分类净值、基准对比）。"
                       "KPI 指标、饼图、表格、HTML 报告始终基于完整组合数据。")
            _fc1, _fc2, _fc3 = st.columns([2, 2, 1])
            with _fc1:
                st.markdown("**日期范围**（折线图）")
                if len(dates) > 1:
                    _start_idx, _end_idx = st.select_slider(
                        "日期范围",
                        options=list(range(len(dates))),
                        value=(0, len(dates) - 1),
                        format_func=lambda i: dates[i],
                        label_visibility="collapsed",
                        key="port_date_range",
                    )
                    date_start = dates[_start_idx]
                    date_end   = dates[_end_idx]
                else:
                    date_start = date_end = dates[0]

            with _fc2:
                st.markdown("**资产类别**（分类 NAV 折线图）")
                _select_all = st.checkbox("全选", value=True, key="port_select_all")
                if _select_all:
                    selected_classes = all_classes
                else:
                    selected_classes = st.multiselect(
                        "选择类别", options=all_classes, default=all_classes,
                        format_func=lambda c: display_map[c],
                        label_visibility="collapsed", key="port_classes",
                    )

            with _fc3:
                st.markdown("**导出**")
                _html_bytes = generate_pdf_report(raw_df, fund_nav_df, class_nav_dict, allocation_df, cost_basis_df)
                _latest_date = fund_nav_df.iloc[-1]['Date']
                st.download_button(
                    label="📄 HTML 报告",
                    data=_html_bytes,
                    file_name=f"FamilyFund_{_latest_date}.html",
                    mime="text/html",
                    use_container_width=True,
                )

            st.markdown("**基准对比**")
            _bm_cols = st.columns(len(BENCHMARK_DISPLAY_NAMES))
            for _i, (bkey, bname) in enumerate(BENCHMARK_DISPLAY_NAMES.items()):
                with _bm_cols[_i]:
                    if st.checkbox(bname, value=False, key=f"bm_{bkey}"):
                        selected_benchmarks.append(bkey)

            benchmark_data = get_benchmarks(fund_start_date) if selected_benchmarks else {}

        # 根据筛选更新 filtered 变量
        filtered_raw  = raw_df[(raw_df['Date'] >= date_start) & (raw_df['Date'] <= date_end)]
        filtered_fund = fund_nav_df[(fund_nav_df['Date'] >= date_start) & (fund_nav_df['Date'] <= date_end)]

        # ─── Section 1: Fund Overview ───

        st.header("基金总览")

        # KPI metrics
        latest_fund = fund_nav_df.iloc[-1]
        latest_date = latest_fund['Date']
        latest_holdings = raw_df[raw_df['Date'] == latest_date]
        net_cash = latest_holdings.loc[latest_holdings['Asset_Class'] == 'Cash', 'Total_Value'].sum()

        # 累计投入 = 建仓日总市值（初始本金）+ 后续历次外部入金
        # 外部入金来源(2026-05-30 修):Cash 行(银行入金)+ Company_Stock 行(SAP ESPP/RSU 归属)
        # 这两类都是"从家庭外部新流入家庭基金的资金",不是投资回报
        first_date = raw_df['Date'].min()
        initial_investment = raw_df[raw_df['Date'] == first_date]['Total_Value'].sum()
        subsequent_inflows = raw_df[
            (raw_df['Date'] > first_date) &
            (raw_df['Asset_Class'].isin(['Cash', 'Company_Stock'])) &
            (raw_df['Net_Cash_Flow'] > 0)
        ]['Net_Cash_Flow'].sum()
        total_invested = initial_investment + subsequent_inflows
        simple_profit = latest_fund['Total_Value'] - total_invested
        simple_return = (simple_profit / total_invested * 100) if total_invested else 0.0

        col1, col_cash, col2, col3, col4, col5 = st.columns(6)
        with col1:
            st.metric("总资产", f"¥{latest_fund['Total_Value']:,.0f}")
        with col_cash:
            st.metric("净现金", f"¥{net_cash:,.0f}",
                      help=f"截至 {latest_date}，主基金 Cash 行的 Total_Value 合计，反映已保存的现金余额。")
        with col2:
            st.metric("单位净值", f"{latest_fund['NAV']:.4f}")
        with col3:
            st.metric("累计收益", f"¥{simple_profit:+,.0f}", delta=f"{simple_return:+.2f}%",
                      help=f"当前总资产 - 累计投入（¥{total_invested:,.0f}）。累计投入 = 建仓本金 + 历次外部入金。\n\n"
                           f"**与下方「盈亏分析」总盈亏的差异**:此口径含 Cash 流转效应(调仓时手续费、汇率取整等微小不平衡),"
                           f"差额通常在百-千元量级,占总资产 < 0.5%。盈亏分析口径只看资产侧浮盈/浮亏,更纯粹反映投资回报。"
                           f"两者都正确,只是不同视角。")
        with col4:
            ann = latest_fund.get('Annualized_Return(%)')
            if ann is not None and not pd.isna(ann):
                _ann_help = "时间加权年化收益率，剔除资金进出影响"
                _ann_label = f"{ann:+.2f}%"
                if fund_nav_df is not None and len(fund_nav_df) >= 2:
                    _days = (pd.to_datetime(fund_nav_df['Date'].iloc[-1]) - pd.to_datetime(fund_nav_df['Date'].iloc[0])).days
                    if _days < 365:
                        _ann_help += "（⚠️ 不足一年，年化折算仅供参考）"
                st.metric("年化收益率(TWR)", _ann_label, help=_ann_help)
            else:
                st.metric("年化收益率(TWR)", "—")
        with col5:
            if xirr_value is not None:
                _xirr_help = "资金加权年化收益率，反映实际资金投入时机的真实回报"
                if fund_nav_df is not None and len(fund_nav_df) >= 2:
                    _days = (pd.to_datetime(fund_nav_df['Date'].iloc[-1]) - pd.to_datetime(fund_nav_df['Date'].iloc[0])).days
                    if _days < 365:
                        _xirr_help += "（⚠️ 不足一年，年化折算仅供参考）"
                st.metric("XIRR(MWR)", f"{xirr_value*100:+.2f}%", help=_xirr_help)
            else:
                st.metric("XIRR(MWR)", "—")

        col6, col7, col8, col9 = st.columns(4)
        with col6:
            if sharpe_value is not None:
                _sharpe_help = "年化夏普比率，无风险利率 2.5%。>1 优秀，>0 可接受，<0 不如无风险收益"
                if fund_nav_df is not None and len(fund_nav_df) >= 2:
                    _days = (pd.to_datetime(fund_nav_df['Date'].iloc[-1]) - pd.to_datetime(fund_nav_df['Date'].iloc[0])).days
                    if _days < 365:
                        _sharpe_help += "（⚠️ 不足一年，仅供参考）"
                st.metric("夏普比率", f"{sharpe_value:.2f}", help=_sharpe_help)
            else:
                st.metric("夏普比率", "—")
        with col7:
            if calmar_value is not None:
                _calmar_help = "年化收益率 / 最大回撤。>1 优秀，越高说明相对回撤获取的收益越高"
                if fund_nav_df is not None and len(fund_nav_df) >= 2:
                    _days = (pd.to_datetime(fund_nav_df['Date'].iloc[-1]) - pd.to_datetime(fund_nav_df['Date'].iloc[0])).days
                    if _days < 365:
                        _calmar_help += "（⚠️ 不足一年，仅供参考）"
                st.metric("卡尔马比率", f"{calmar_value:.2f}", help=_calmar_help)
            else:
                st.metric("卡尔马比率", "—")
        with col8:
            mdd = latest_fund.get('Max_Drawdown(%)')
            if mdd is not None and not pd.isna(mdd):
                st.metric("最大回撤", f"{mdd:.2f}%")
            else:
                st.metric("最大回撤", "—")
        with col9:
            st.metric("持仓数", f"{len(latest_holdings)}")

        # Fund NAV chart
        fig_fund = px.line(
            filtered_fund, x='Date', y='NAV',
            title='基金净值走势',
            labels={'Date': '日期', 'NAV': '单位净值'},
        )
        fig_fund.add_hline(y=1.0, line_dash="dash", line_color="red", opacity=0.5,
                           annotation_text="基准线 1.0")
        fig_fund.update_traces(line_color='#1f77b4', line_width=2.5, name='基金净值')

        # Overlay benchmark lines
        meta = benchmark_data.get('meta', {})
        for bkey in selected_benchmarks:
            bdata = benchmark_data.get(bkey)
            if not bdata:
                st.sidebar.warning(f"{BENCHMARK_DISPLAY_NAMES[bkey]}: 无数据")
                continue
            bdf = pd.DataFrame(bdata)
            bdf = bdf[(bdf['date'] >= date_start) & (bdf['date'] <= date_end)]
            if bdf.empty:
                continue
            until = meta.get(f'{bkey}_data_until', '未知')
            label = f"{BENCHMARK_DISPLAY_NAMES[bkey]}（截至{until}）"
            fig_fund.add_scatter(
                x=bdf['date'], y=bdf['value'],
                mode='lines',
                name=label,
                line=dict(color=BENCHMARK_COLORS[bkey], width=1.5, dash='dot'),
            )

        fig_fund.update_layout(hovermode='x unified', height=400,
                               legend=dict(orientation='h', yanchor='bottom', y=-0.3,
                                           xanchor='center', x=0.5))
        st.plotly_chart(fig_fund, use_container_width=True)
        render_asset_groups(raw_df, 'main', date_start, date_end)

        # ─── 基准指标对比表 ───
        if selected_benchmarks and benchmark_data:
            import statistics as _stats
            _rfr = _load_risk_free_rate(os.path.dirname(csv_path))

            def _calc_benchmark_metrics(bdata: list[dict], rfr: float) -> dict:
                """计算基准的累计收益、年化、最大回撤、夏普、卡尔马。"""
                if not bdata or len(bdata) < 4:
                    return {}
                df_b = pd.DataFrame(bdata).sort_values('date').reset_index(drop=True)
                values = df_b['value'].astype(float).tolist()
                dates  = pd.to_datetime(df_b['date']).tolist()

                # 累计收益
                cum_ret = (values[-1] / values[0]) - 1

                # 年化收益（不足一年也算，加标注）
                days = (dates[-1] - dates[0]).days
                if days >= 30 and values[0] > 0:
                    try:
                        ann_ret = ((values[-1] / values[0]) ** (365.0 / days) - 1)
                        if isinstance(ann_ret, complex):
                            ann_ret = None
                    except Exception:
                        ann_ret = None
                else:
                    ann_ret = None

                # 最大回撤
                peak = values[0]
                mdd = 0.0
                for v in values:
                    if v > peak:
                        peak = v
                    dd = (v - peak) / peak
                    if dd < mdd:
                        mdd = dd

                # 年化波动率（周期收益率std × √周期数/年）
                period_rets = [(values[i] / values[i-1]) - 1 for i in range(1, len(values))]
                if len(period_rets) < 3:
                    return {'cum_ret': cum_ret, 'ann_ret': ann_ret, 'mdd': mdd}
                total_days = (dates[-1] - dates[0]).days
                avg_days = total_days / len(period_rets)
                periods_per_year = 365.0 / avg_days if avg_days > 0 else 52.0
                vol = _stats.stdev(period_rets) * (periods_per_year ** 0.5)

                sharpe = ((ann_ret - rfr) / vol) if (ann_ret is not None and vol > 0) else None
                calmar = (ann_ret / abs(mdd)) if (ann_ret is not None and mdd < 0) else None

                return {
                    'cum_ret': cum_ret,
                    'ann_ret': ann_ret,
                    'mdd':     mdd,
                    'vol':     vol,
                    'sharpe':  sharpe,
                    'calmar':  calmar,
                }

            # 组合自身指标
            _fund_days = (pd.to_datetime(fund_nav_df['Date'].iloc[-1]) - pd.to_datetime(fund_nav_df['Date'].iloc[0])).days
            _insufficient = _fund_days < 365
            _s = "＊" if _insufficient else ""

            _bm_rows = [{
                '标的':       '📊 本基金',
                '累计收益':   f"{fund_nav_df['Cumulative_Return(%)'].iloc[-1]:+.2f}%",
                '年化收益':   f"{fund_nav_df['Annualized_Return(%)'].iloc[-1]:+.2f}%{_s}" if fund_nav_df['Annualized_Return(%)'].iloc[-1] is not None and not pd.isna(fund_nav_df['Annualized_Return(%)'].iloc[-1]) else '—',
                '年化波动率':  f"{sharpe_value:.2f}" if sharpe_value is not None else '—',  # placeholder, recompute below
                '最大回撤':   f"{fund_nav_df['Max_Drawdown(%)'].iloc[-1]:.2f}%",
                '夏普率':     f"{sharpe_value:.2f}{_s}" if sharpe_value is not None else '—',
                '卡尔马率':   f"{calmar_value:.2f}{_s}" if calmar_value is not None else '—',
                '无风险利率': f"{_rfr*100:.1f}% (CNY)",
            }]

            # 重新计算波动率填入本基金行
            _fund_rets = [(fund_nav_df['NAV'].astype(float).iloc[i] / fund_nav_df['NAV'].astype(float).iloc[i-1]) - 1
                          for i in range(1, len(fund_nav_df))]
            if len(_fund_rets) >= 3:
                _fd = (pd.to_datetime(fund_nav_df['Date'].iloc[-1]) - pd.to_datetime(fund_nav_df['Date'].iloc[0])).days
                _ppyr = 365.0 / (_fd / len(_fund_rets)) if _fd > 0 else 52.0
                _fund_vol = _stats.stdev(_fund_rets) * (_ppyr ** 0.5)
                _bm_rows[0]['年化波动率'] = f"{_fund_vol*100:.2f}%{_s}"

            # 各基准指标
            for bkey in selected_benchmarks:
                bdata = benchmark_data.get(bkey)
                if not bdata:
                    continue
                m = _calc_benchmark_metrics(bdata, _rfr)
                if not m:
                    continue
                _bi = _fund_days < 365
                _bs = "＊" if _bi else ""
                _bm_rows.append({
                    '标的':       BENCHMARK_DISPLAY_NAMES[bkey],
                    '累计收益':   f"{m['cum_ret']*100:+.2f}%",
                    '年化收益':   f"{m['ann_ret']*100:+.2f}%{_bs}" if m.get('ann_ret') is not None else '—',
                    '年化波动率': f"{m['vol']*100:.2f}%{_bs}" if m.get('vol') is not None else '—',
                    '最大回撤':   f"{m['mdd']*100:.2f}%",
                    '夏普率':     f"{m['sharpe']:.2f}{_bs}" if m.get('sharpe') is not None else '—',
                    '卡尔马率':   f"{m['calmar']:.2f}{_bs}" if m.get('calmar') is not None else '—',
                    '无风险利率': f"{_rfr*100:.1f}% (CNY)",
                })

            if len(_bm_rows) > 1:
                st.subheader("基准指标对比")
                st.dataframe(pd.DataFrame(_bm_rows), use_container_width=True, hide_index=True)
                _note = f"统一口径：人民币计价，无风险利率 {_rfr*100:.1f}%（来自 fund_config.json）。S&P500/纳指100已含 USD/CNY 汇率换算。"
                if _insufficient:
                    _note += " ＊ 不足一年，年化折算仅供参考。"
                st.caption(_note)

        # ─── AI 周度评估 ───
        from ai_weekly import build_weekly_context, generate_weekly_summary
        _ai_data_dir = os.path.dirname(csv_path)
        _ai_config_exists = os.path.exists(os.path.join(_ai_data_dir, 'config', 'tenth_man_config.json'))

        with st.expander("✨ AI 周度评估", expanded=False):
            if not _ai_config_exists:
                st.warning("未找到 tenth_man_config.json，请先配置 API key。")
            else:
                if st.button("生成本周 AI 点评", key="gen_ai_weekly"):
                    with st.spinner("GLM 生成中..."):
                        _rb_mkt = get_market_data()
                        _ctx = build_weekly_context(
                            fund_nav_df, raw_df, allocation_df,
                            class_nav_dict, _rb_mkt,
                            xirr_value, sharpe_value,
                            data_dir=_ai_data_dir,
                        )
                        _summary = generate_weekly_summary(_ctx, _ai_data_dir)
                        st.session_state['ai_weekly_summary'] = _summary
                        st.session_state['ai_weekly_date'] = latest_date

                if 'ai_weekly_summary' in st.session_state:
                    st.markdown(st.session_state['ai_weekly_summary'])
                    _ai_cfg = json.load(open(os.path.join(_ai_data_dir, 'config', 'tenth_man_config.json'))) if _ai_config_exists else {}
                    st.caption(f"生成于 {st.session_state.get('ai_weekly_date', '')} · {_ai_cfg.get('model', 'GLM')}")

        # ─── Section 2: Asset Class Comparison ───

        st.header("资产类别对比")

        # 固定颜色映射：保证折线图和饼图颜色一致
        CLASS_COLORS = {
            'US_Blend_Fund':    '#2196F3',  # 蓝
            'US_Growth_Fund':   '#9C27B0',  # 紫
            'CN_Index_Fund':    '#FF9800',  # 橙
            'Smart_Beta':       '#4CAF50',  # 绿
            'Individual_Stock': '#8BC34A',  # 浅绿
            'Fixed_Income':     '#00BCD4',  # 青
            'Gold':             '#FFC107',  # 金
            'Company_Stock':    '#F44336',  # 红
            'Cash':             '#9E9E9E',  # 灰（通常不显示）
            'ETF_Stock':        '#4CAF50',  # 历史兼容
        }

        col_chart, col_pie = st.columns([3, 2])

        # Multi-line NAV chart
        with col_chart:
            class_lines = []
            for cls in selected_classes:
                if cls in class_nav_dict:
                    nav_df = class_nav_dict[cls].copy()
                    nav_df = nav_df[(nav_df['Date'] >= date_start) & (nav_df['Date'] <= date_end)]
                    nav_df['Display_Name'] = display_map[cls]
                    nav_df['_cls'] = cls
                    class_lines.append(nav_df)

            if class_lines:
                combined = pd.concat(class_lines, ignore_index=True)
                # 按 Asset_Class 建立颜色映射（Display_Name → color）
                color_map = {display_map[cls]: CLASS_COLORS.get(cls, '#888888')
                             for cls in selected_classes}
                fig_class = px.line(
                    combined, x='Date', y='NAV', color='Display_Name',
                    title='分类净值对比',
                    labels={'Date': '日期', 'NAV': '净值', 'Display_Name': '资产类别'},
                    color_discrete_map=color_map,
                )
                fig_class.add_hline(y=1.0, line_dash="dash", line_color="red", opacity=0.3)
                fig_class.update_layout(hovermode='x unified', height=420, legend=dict(
                    orientation="h", yanchor="bottom", y=-0.3, xanchor="center", x=0.5,
                ))
                st.plotly_chart(fig_class, use_container_width=True)
            else:
                st.info("请在侧边栏选择至少一个资产类别")

        # Donut pie chart
        with col_pie:
            pie_data = allocation_df[allocation_df['Asset_Class'].isin(selected_classes)].copy()
            if len(pie_data) > 0:
                pie_data['Display_Name'] = pie_data['Asset_Class'].map(display_map)
                # 使用与折线图一致的颜色映射
                pie_color_map = {display_map[cls]: CLASS_COLORS.get(cls, '#888888')
                                 for cls in pie_data['Asset_Class']}
                fig_pie = px.pie(
                    pie_data, values='Total_Value', names='Display_Name',
                    title='资产配置',
                    hole=0.45,
                    color='Display_Name',
                    color_discrete_map=pie_color_map,
                )
                fig_pie.update_traces(
                    textinfo='percent+label',
                    textposition='outside',
                    hovertemplate='%{label}<br>¥%{value:,.0f}<br>%{percent}',
                )
                fig_pie.update_layout(
                    height=420,
                    showlegend=False,
                    annotations=[dict(
                        text=f"¥{pie_data['Total_Value'].sum():,.0f}",
                        x=0.5, y=0.5, font_size=14, showarrow=False,
                    )],
                )
                st.plotly_chart(fig_pie, use_container_width=True)
            else:
                st.info("无数据")

        # Class performance table
        st.subheader("分类业绩一览")
        perf_rows = []

        # 按类别计算「历史总盈亏（含已实现）」：
        # total_pnl = 当前TV + 历史累计赎回金额 - 历史累计买入金额
        #           = current_TV + |负NCF合计| - 正NCF合计
        # 这个数字不管赎回多少，都能正确追踪已实现+未实现的合计盈亏。
        _cls_total_pnl = {}
        _cls_float_pnl = {}  # 仅浮盈（当前持仓）
        for _cls in raw_df['Asset_Class'].unique():
            if _cls == 'Cash':
                continue
            _cdf = raw_df[raw_df['Asset_Class'] == _cls]
            # 按日期聚合：取最新日期 TV 和全历史 NCF
            _latest_tv = float(_cdf[_cdf['Date'] == _cdf['Date'].max()]['Total_Value'].sum())
            _ncf_all   = _cdf['Net_Cash_Flow'].fillna(0)
            _buy_total  = float(_ncf_all[_ncf_all > 0].sum())
            _sell_total = float(_ncf_all[_ncf_all < 0].abs().sum())
            _cls_total_pnl[_cls] = _latest_tv + _sell_total - _buy_total

        # 浮盈（仅当前持仓，原来的口径）
        if cost_basis_df is not None and len(cost_basis_df) > 0:
            _cb = cost_basis_df[cost_basis_df['Market_Value'] > 0].groupby('Asset_Class').agg(
                cost=('Cost_Basis', 'sum'), mktval=('Market_Value', 'sum')
            )
            for _ac, _row in _cb.iterrows():
                _cls_float_pnl[_ac] = _row['mktval'] - _row['cost']

        for cls in selected_classes:
            if cls in class_nav_dict:
                nav_df = class_nav_dict[cls]
                filtered_cls = nav_df[(nav_df['Date'] >= date_start) & (nav_df['Date'] <= date_end)]
                if len(filtered_cls) > 0:
                    latest = filtered_cls.iloc[-1]
                    alloc_row = allocation_df[allocation_df['Asset_Class'] == cls]
                    alloc_pct = alloc_row['Allocation_Percent'].values[0] * 100 if len(alloc_row) > 0 else 0

                    float_pl   = _cls_float_pnl.get(cls)
                    total_pl   = _cls_total_pnl.get(cls)
                    realized_pl = (total_pl - float_pl) if (total_pl is not None and float_pl is not None) else None

                    float_str    = f"¥{float_pl:+,.0f}"   if float_pl   is not None else '—'
                    total_str    = f"¥{total_pl:+,.0f}"   if total_pl   is not None else '—'
                    realized_str = f"¥{realized_pl:+,.0f}" if realized_pl is not None and abs(realized_pl) > 1 else '—'

                    # 夏普/卡尔马用完整历史（非日期筛选），更有统计意义
                    # Fixed_Income / Cash 波动极低，这两个指标无意义，显示"—"
                    _skip_risk_metrics = cls in ('Fixed_Income', 'Cash')
                    _cls_sharpe = None if _skip_risk_metrics else compute_sharpe(nav_df, data_dir=os.path.dirname(csv_path))
                    _cls_calmar = None if _skip_risk_metrics else compute_calmar(nav_df)
                    _cls_days = (pd.to_datetime(nav_df['Date'].iloc[-1]) - pd.to_datetime(nav_df['Date'].iloc[0])).days
                    _insufficient = _cls_days < 365
                    _suffix = "＊" if (_insufficient and not _skip_risk_metrics) else ""

                    perf_rows.append({
                        '资产类别':          display_map[cls],
                        '净值':              f"{latest['NAV']:.4f}",
                        '年化收益(TWR)':     f"{latest['Annualized_Return(%)']:+.2f}%{_suffix}" if latest['Annualized_Return(%)'] is not None and not pd.isna(latest['Annualized_Return(%)']) else '—',
                        '累计收益率':        f"{latest['Cumulative_Return(%)']:+.2f}%",
                        '夏普比率':          f"{_cls_sharpe:.2f}{_suffix}" if _cls_sharpe is not None else '—',
                        '卡尔马比率':        f"{_cls_calmar:.2f}{_suffix}" if _cls_calmar is not None else '—',
                        '浮盈（持仓中）':    float_str,
                        '已实现盈亏':        realized_str,
                        '合计盈亏':          total_str,
                        '市值':              f"¥{latest['Total_Value']:,.0f}",
                        '占比':              f"{alloc_pct:.1f}%",
                    })

        if perf_rows:
            perf_df = pd.DataFrame(perf_rows)
            st.dataframe(perf_df, use_container_width=True, hide_index=True)
            st.caption("＊ 数据不足一年，年化折算及夏普/卡尔马仅供参考。夏普/卡尔马基于完整历史计算，不受上方日期筛选影响。")

        # ─── Section 3: Holdings Detail ───

        st.header("持仓明细")

        # Get latest date holdings
        latest_date_all = raw_df['Date'].max()
        holdings = raw_df[raw_df['Date'] == latest_date_all].copy()

        # Filters
        fcol1, fcol2 = st.columns(2)
        with fcol1:
            class_filter = st.selectbox(
                "资产类别",
                options=["全部"] + [display_map[c] for c in sorted(holdings['Asset_Class'].unique())],
            )
        with fcol2:
            platform_filter = st.selectbox(
                "交易平台",
                options=["全部"] + sorted(holdings['Platform'].unique().tolist()),
            )

        # Apply filters
        if class_filter != "全部":
            reverse_map = {v: k for k, v in display_map.items()}
            holdings = holdings[holdings['Asset_Class'] == reverse_map[class_filter]]
        if platform_filter != "全部":
            holdings = holdings[holdings['Platform'] == platform_filter]

        # Format display table
        display_holdings = holdings[['Asset_Class', 'Platform', 'Name', 'Code', 'Currency',
                                     'Exchange_Rate', 'Shares', 'Current_Price', 'Total_Value', 'Net_Cash_Flow']].copy()
        display_holdings['Asset_Class'] = display_holdings['Asset_Class'].map(display_map)
        display_holdings = display_holdings.rename(columns={
            'Asset_Class': '资产类别',
            'Platform': '平台',
            'Name': '名称',
            'Code': '代码',
            'Currency': '币种',
            'Exchange_Rate': '汇率',
            'Shares': '份额',
            'Current_Price': '当前价格',
            'Total_Value': '总市值',
            'Net_Cash_Flow': '净现金流',
        })
        display_holdings = display_holdings.sort_values('总市值', ascending=False)

        st.dataframe(
            display_holdings,
            use_container_width=True,
            hide_index=True,
            column_config={
                '总市值': st.column_config.NumberColumn(format="¥%.2f"),
                '当前价格': st.column_config.NumberColumn(format="%.4f"),
                '汇率': st.column_config.NumberColumn(format="%.4f"),
                '份额': st.column_config.NumberColumn(format="%.2f"),
                '净现金流': st.column_config.NumberColumn(format="¥%.2f"),
            },
        )

        st.caption(f"共 {len(holdings)} 条持仓 | 筛选市值合计: ¥{holdings['Total_Value'].sum():,.2f} | 数据日期: {latest_date_all}")

        # ─── Section 3b: Risk Concentration ───

        st.header("风险集中度")

        latest_all = raw_df[raw_df['Date'] == latest_date_all].copy()
        grand_total = latest_all['Total_Value'].sum()

        # 类别集中度
        CLASS_THRESHOLD = 0.40  # 单类别 > 40% 警示
        HOLDING_THRESHOLD = 0.20  # 单持仓 > 20% 警示

        class_conc = latest_all.groupby('Asset_Class')['Total_Value'].sum().reset_index()
        class_conc['Pct'] = class_conc['Total_Value'] / grand_total
        class_conc['Display'] = class_conc['Asset_Class'].map(display_map)

        holding_conc = latest_all.groupby('Name')['Total_Value'].sum().reset_index()
        holding_conc['Pct'] = holding_conc['Total_Value'] / grand_total

        warnings_conc = []
        for _, row in class_conc.iterrows():
            if row['Pct'] > CLASS_THRESHOLD:
                warnings_conc.append(f"**{row['Display']}** 占比 {row['Pct']*100:.1f}%，超过类别阈值 {CLASS_THRESHOLD*100:.0f}%")
        for _, row in holding_conc.iterrows():
            if row['Pct'] > HOLDING_THRESHOLD:
                warnings_conc.append(f"**{row['Name']}** 占比 {row['Pct']*100:.1f}%，超过单持仓阈值 {HOLDING_THRESHOLD*100:.0f}%")

        if warnings_conc:
            for w in warnings_conc:
                st.warning(w)
        else:
            st.success("集中度正常：无类别超过 40%，无单持仓超过 20%")

        # 类别集中度 bar
        class_conc_sorted = class_conc.sort_values('Pct', ascending=True)
        fig_conc = px.bar(
            class_conc_sorted,
            x='Pct', y='Display',
            orientation='h',
            labels={'Pct': '占比', 'Display': '资产类别'},
            title='各类别集中度',
            text=class_conc_sorted['Pct'].apply(lambda x: f'{x*100:.1f}%'),
        )
        fig_conc.add_vline(x=CLASS_THRESHOLD, line_dash='dash', line_color='orange',
                           annotation_text=f'警示线 {CLASS_THRESHOLD*100:.0f}%', annotation_position='top right')
        fig_conc.update_traces(marker_color='#2196F3', textposition='outside')
        fig_conc.update_layout(xaxis_tickformat=',.0%', height=300, margin=dict(l=0, r=40, t=40, b=0))
        st.plotly_chart(fig_conc, use_container_width=True)

        # ─── Section 3c: Currency Exposure ───

        st.header("货币敞口")

        # 按原始币种汇总（不换算），同时换算 CNY 市值
        # 黄金单独列为 Gold 桶（法币对冲/商品敞口，不归属任何货币）
        latest_all['CNY_Value'] = latest_all['Total_Value']  # Total_Value 已是 CNY
        _ccy_df = latest_all.copy()
        _ccy_df.loc[_ccy_df['Asset_Class'] == 'Gold', 'Currency'] = 'Gold'
        currency_exp = _ccy_df.groupby('Currency').agg(
            CNY_Value=('CNY_Value', 'sum'),
        ).reset_index()
        currency_exp['Pct'] = currency_exp['CNY_Value'] / grand_total
        currency_exp = currency_exp.sort_values('CNY_Value', ascending=False)

        # Metrics row
        ccy_cols = st.columns(len(currency_exp))
        for i, (_, row) in enumerate(currency_exp.iterrows()):
            with ccy_cols[i]:
                st.metric(
                    row['Currency'],
                    f"¥{row['CNY_Value']:,.0f}",
                )
                st.caption(f"占比 {row['Pct']*100:.1f}%")

        # Pie chart
        fig_ccy = px.pie(
            currency_exp,
            names='Currency',
            values='CNY_Value',
            title='货币敞口分布（按 CNY 折算市值）',
            color_discrete_sequence=['#2196F3', '#4CAF50', '#FF9800', '#9C27B0'],
            hole=0.4,
        )
        fig_ccy.update_traces(texttemplate='%{label}<br>%{percent:.1%}', textposition='outside')
        fig_ccy.update_layout(height=350, margin=dict(l=0, r=0, t=40, b=0))
        st.plotly_chart(fig_ccy, use_container_width=True)

        # ─── Section 4: P/L Analysis ───

        st.header("盈亏分析")

        if cost_basis_df is not None and len(cost_basis_df) > 0:
            # Cash 作为调仓中转池不计入盈亏；Market_Value=0 为已清仓持仓也排除
            pl_df = cost_basis_df[
                (cost_basis_df['Asset_Class'] != 'Cash') &
                (cost_basis_df['Market_Value'] > 0)
            ].copy()

            # Summary KPIs
            total_cost = pl_df['Cost_Basis'].sum()
            total_market = pl_df['Market_Value'].sum()
            total_pl = total_market - total_cost
            total_pl_rate = (total_pl / total_cost * 100) if total_cost > 0 else 0

            pl_col1, pl_col2, pl_col3, pl_col4 = st.columns(4)
            with pl_col1:
                st.metric("总成本", f"¥{total_cost:,.0f}")
            with pl_col2:
                st.metric("总市值", f"¥{total_market:,.0f}")
            with pl_col3:
                st.metric("总盈亏", f"¥{total_pl:+,.0f}",
                    help="非 Cash 资产 当前市值 - 累计成本(NCF 累加,含手续费)。\n\n"
                         "**与基金总览「累计收益」的差异**:此口径不含 Cash(中转池本身不参与盈亏),"
                         "更纯粹反映投资浮盈/浮亏。差额通常在百-千元量级,源于 Cash 调仓流转的微小不平衡。"
                         "两者都正确,只是不同视角。")
            with pl_col4:
                st.metric("总收益率", f"{total_pl_rate:+.2f}%")

            # P/L bar chart
            chart_data = pl_df.copy()
            chart_data['Display_Name'] = chart_data['Name']
            chart_data['Color'] = chart_data['Profit_Loss'].apply(lambda x: '盈利' if x >= 0 else '亏损')

            fig_pl = px.bar(
                chart_data, x='Profit_Loss', y='Display_Name',
                orientation='h', color='Color',
                color_discrete_map={'盈利': '#2e7d32', '亏损': '#d32f2f'},
                title='持仓盈亏',
                labels={'Profit_Loss': '盈亏 (CNY)', 'Display_Name': ''},
            )
            fig_pl.update_layout(height=max(300, len(chart_data) * 30 + 100), showlegend=False)
            st.plotly_chart(fig_pl, use_container_width=True)

            # P/L detail table
            pl_display = pl_df.copy()
            pl_display['Asset_Class'] = pl_display['Asset_Class'].map(display_map)
            pl_display = pl_display.rename(columns={
                'Asset_Class': '资产类别',
                'Platform': '平台',
                'Name': '名称',
                'Code': 'Code',
                'Cost_Basis': '累计成本',
                'Market_Value': '市值',
                'Profit_Loss': '持仓盈亏',
                'Profit_Loss_Rate': '持仓收益率(%)',
            })

            # 加载历史真实浮盈
            try:
                from historical_cost import compute_historical_pl
                from sap_stock import own_sap_summary, move_sap_summary, load_own_sap, load_move_sap
                _sap_be = None
                if os.path.exists(OWN_SAP_CSV) or os.path.exists(MOVE_SAP_CSV):
                    _own_df = load_own_sap(OWN_SAP_CSV) if os.path.exists(OWN_SAP_CSV) else None
                    _move_df = load_move_sap(MOVE_SAP_CSV) if os.path.exists(MOVE_SAP_CSV) else None
                    _sap_fx = st.session_state.get('sap_fx_rate', 7.9)
                    _own_s = own_sap_summary(_own_df, fx_rate=_sap_fx) if _own_df is not None else None
                    _move_s = move_sap_summary(_move_df, fx_rate=_sap_fx) if _move_df is not None else None
                    if _own_s and _move_s:
                        _total_shares = _own_s['total_shares'] + _move_s['total_shares']
                        _total_cost = _own_s['total_cost'] + _move_s['total_cost']
                        _sap_be = (_total_cost / _total_shares / _sap_fx) if _total_shares > 0 else None
                hist_pl_df = compute_historical_pl(
                    os.path.dirname(csv_path), raw_df, sap_break_even_eur=_sap_be
                )
                if not hist_pl_df.empty:
                    pl_display = pl_display.merge(
                        hist_pl_df[['Code','Hist_Total_Cost_CNY','Hist_PL_CNY','Hist_PL_Rate']],
                        on='Code', how='left'
                    )
                    pl_display = pl_display.rename(columns={
                        'Hist_Total_Cost_CNY': '历史成本',
                        'Hist_PL_CNY': '历史浮盈',
                        'Hist_PL_Rate': '历史收益率(%)',
                    })
            except Exception:
                pass

            _hist_cols = {}
            if '历史成本' in pl_display.columns:
                _hist_cols['历史成本'] = st.column_config.NumberColumn(format="¥%.2f")
                _hist_cols['历史浮盈'] = st.column_config.NumberColumn(format="¥%.2f")
                _hist_cols['历史收益率(%)'] = st.column_config.NumberColumn(format="%.2f%%")

            st.dataframe(
                pl_display,
                use_container_width=True,
                hide_index=True,
                column_config={
                    '累计成本': st.column_config.NumberColumn(format="¥%.2f"),
                    '市值': st.column_config.NumberColumn(format="¥%.2f"),
                    '持仓盈亏': st.column_config.NumberColumn(format="¥%.2f"),
                    '持仓收益率(%)': st.column_config.NumberColumn(format="%.2f%%"),
                    **_hist_cols,
                },
            )

        # ─── Section 5: 收益归因 ───
        st.divider()
        st.subheader("收益归因")
        st.caption("基于 TWR 口径：各类别 NAV 涨跌幅 × 期初权重，与基金总览净值口径一致。各类别贡献率之和 ≈ 基金总 NAV 变化幅度。")

        from datetime import timedelta

        RANGE_OPTIONS = {
            '本周':  8,
            '近1月': 35,
            '近3月': 100,
            '近6月': 190,
            '近1年': 370,
            '近2年': 740,
            '全部':  None,
        }

        attr_range = st.selectbox("时间范围", list(RANGE_OPTIONS.keys()), index=6, key='attr_range')

        all_dates = sorted(fund_nav_df['Date'].unique())
        end_date  = all_dates[-1]

        if RANGE_OPTIONS[attr_range] is None:
            start_date = all_dates[0]
        else:
            cutoff = (pd.Timestamp(end_date) - timedelta(days=RANGE_OPTIONS[attr_range])).strftime('%Y-%m-%d')
            candidates = [d for d in all_dates if d >= cutoff]
            start_date = candidates[0] if candidates else all_dates[0]

        n_snapshots = len([d for d in all_dates if start_date <= d <= end_date])
        st.caption(f"统计区间：{start_date} → {end_date}，共 {n_snapshots} 个快照")

        if n_snapshots < 2:
            st.info("当前时间范围内快照不足 2 个，无法计算归因。请选择更长的时间范围。")
        else:
            attr_rows = compute_attribution(raw_df, fund_nav_df, class_nav_dict, start_date, end_date)

            if not attr_rows:
                st.warning("归因计算失败，请检查数据。")
            else:
                # 瀑布图数据（排除 Cash）
                wf_rows = [r for r in attr_rows if r['contribution_pct'] is not None]
                total_contribution = sum(r['contribution_pct'] for r in wf_rows)

                wf_data = []
                for r in wf_rows:
                    wf_data.append({
                        'label': r['display_name'],
                        'value': r['contribution_pct'],
                        'type': 'relative',
                    })
                wf_data.append({'label': '合计', 'value': total_contribution, 'type': 'absolute'})

                attr_left, attr_right = st.columns([6, 4])

                with attr_left:
                    fig_attr = go.Figure(go.Waterfall(
                        orientation='v',
                        measure=[d['type'] for d in wf_data],
                        x=[d['label'] for d in wf_data],
                        y=[d['value'] for d in wf_data],
                        connector={'line': {'color': '#888'}},
                        increasing={'marker': {'color': '#2e7d32'}},
                        decreasing={'marker': {'color': '#d32f2f'}},
                        totals={'marker': {'color': '#1565c0'}},
                        texttemplate='%{y:+.2f}%',
                        textposition='outside',
                    ))
                    fig_attr.update_layout(
                        height=400,
                        margin=dict(t=40, b=60),
                        yaxis_title='贡献率 (%)',
                        yaxis_tickformat='.2f',
                    )
                    st.plotly_chart(fig_attr, use_container_width=True)

                with attr_right:
                    # 归因明细表格
                    table_rows = []
                    for r in wf_rows:
                        table_rows.append({
                            '资产类别': r['display_name'],
                            '期初NAV': f"{r['nav_start']:.4f}" if r['nav_start'] else '—',
                            '期末NAV': f"{r['nav_end']:.4f}" if r['nav_end'] else '—',
                            'NAV涨跌幅': f"{r['nav_return_pct']:+.2f}%" if r['nav_return_pct'] is not None else '—',
                            '期初权重': f"{r['weight_start']:.1f}%",
                            '贡献率': f"{r['contribution_pct']:+.2f}%" if r['contribution_pct'] is not None else '—',
                        })
                    # 合计行
                    table_rows.append({
                        '资产类别': '**合计**',
                        '期初NAV': '—',
                        '期末NAV': '—',
                        'NAV涨跌幅': '—',
                        '期初权重': '—',
                        '贡献率': f"{total_contribution:+.2f}%",
                    })
                    # Cash 行
                    cash_row = next((r for r in attr_rows if r['asset_class'] == 'Cash'), None)
                    if cash_row:
                        table_rows.append({
                            '资产类别': f"{cash_row['display_name']}（不参与归因）",
                            '期初NAV': '—',
                            '期末NAV': '—',
                            'NAV涨跌幅': '—',
                            '期初权重': f"{cash_row['weight_start']:.1f}%",
                            '贡献率': '—',
                        })
                    attr_df = pd.DataFrame(table_rows)
                    st.dataframe(attr_df, use_container_width=True, hide_index=True)

        # ─── Section 6: 再平衡建议 ───
        st.divider()
        st.subheader("再平衡建议")
        st.caption("基于目标配置比例，计算各类别当前偏差，叠加市场温度计信号。仅供参考，不自动操作。")

        # 编辑目标配置比例
        with st.expander("编辑目标配置比例", expanded=False):
            st.caption("修改后点击保存，Dashboard 立即更新。各类别合计须等于 100%。")
            ta_cols = st.columns(4)
            new_alloc = {}
            for i, (cls, display) in enumerate(CLASS_DISPLAY_NAMES.items()):
                with ta_cols[i % 4]:
                    new_alloc[cls] = st.number_input(
                        display,
                        min_value=0, max_value=100,
                        value=int(round(target_alloc.get(cls, 0.0) * 100)),
                        step=1, key=f'ta_{cls}',
                    ) / 100.0
            ta_total = sum(new_alloc.values())
            ta_color = 'red' if abs(ta_total - 1.0) > 0.005 else 'green'
            st.markdown(
                f"合计：<span style='color:{ta_color}; font-weight:bold'>{ta_total*100:.1f}%</span>",
                unsafe_allow_html=True,
            )
            if st.button("💾 保存目标比例", disabled=(abs(ta_total - 1.0) > 0.005), key='save_ta'):
                save_target_allocation(os.path.dirname(csv_path), new_alloc)
                target_alloc = new_alloc
                st.success("已保存")
                st.rerun()

        # 计算再平衡数据
        latest_date_rb = raw_df['Date'].max()
        fund_tv_rb = raw_df[raw_df['Date'] == latest_date_rb]['Total_Value'].sum()

        # 温度计信号（在 Tab1 内重新计算，market_data 已全局加载）
        _rb_market = get_market_data()
        _rb_vix   = (_rb_market.get('vix') or {}).get('price')
        _rb_vxn   = (_rb_market.get('vxn') or {}).get('price')
        _rb_qvix  = (_rb_market.get('qvix') or {}).get('price')
        _rb_pe_sp  = ((_rb_market.get('pe_sp500') or {}).get('manual_override')
                      or (_rb_market.get('pe_sp500') or {}).get('value'))
        _rb_pe_ndx = ((_rb_market.get('pe_ndx100') or {}).get('manual_override')
                      or (_rb_market.get('pe_ndx100') or {}).get('value'))
        _rb_pe_csi300 = (_rb_market.get('pe_csi300') or {}).get('value')
        _rb_gold_entry = _rb_market.get('gold')
        _rb_gold_bias = None
        if _rb_gold_entry and _rb_gold_entry.get('ma200'):
            _rb_gold_bias = (_rb_gold_entry['price'] - _rb_gold_entry['ma200']) / _rb_gold_entry['ma200'] * 100

        _CLASS_SIGNAL = {
            'US_Blend_Fund':    lookup_multiplier(_rb_pe_sp,  _rb_vix, 'sp500'),
            'US_Growth_Fund':   lookup_multiplier(_rb_pe_ndx, _rb_vxn, 'ndx100'),
            'CN_Index_Fund':    lookup_a_share_multiplier(_rb_pe_csi300, _rb_qvix, 'csi300'),
            'Smart_Beta':       lookup_a_share_multiplier(_rb_pe_csi300, _rb_qvix, 'csi300'),
            'Individual_Stock': '—（主动择时）',
            'Gold':             lookup_gold_multiplier(_rb_gold_bias, _rb_vix),
            'Fixed_Income':     '—',
            'Company_Stock':    '—',
            'Cash':           '—',
        }

        def _signal_color(sig):
            if sig in ('—', None): return '#9E9E9E'
            if sig == '暂停':       return '#9E9E9E'
            if sig == '顶格':       return '#FF6F00'
            val = float(sig.replace('x', '')) if sig.endswith('x') else 1.0
            if val >= 2.0: return '#1B5E20'
            if val >= 1.0: return '#388E3C'
            return '#81C784'

        # 构建再平衡行数据
        rb_rows = []
        for cls, display in CLASS_DISPLAY_NAMES.items():
            cur_alloc_row = allocation_df[allocation_df['Asset_Class'] == cls]
            cur_pct = float(cur_alloc_row.iloc[0]['Allocation_Percent']) if not cur_alloc_row.empty else 0.0
            cur_tv  = float(cur_alloc_row.iloc[0]['Total_Value'])        if not cur_alloc_row.empty else 0.0
            tgt_pct = target_alloc.get(cls, 0.0)
            dev_pct = cur_pct - tgt_pct
            suggest_amount = (tgt_pct - cur_pct) * fund_tv_rb  # 正=买入，负=卖出
            signal = _CLASS_SIGNAL.get(cls, '—')
            rb_rows.append({
                'cls': cls,
                'display': display,
                'cur_tv': cur_tv,
                'cur_pct': cur_pct * 100,
                'tgt_pct': tgt_pct * 100,
                'dev_pct': dev_pct * 100,
                'suggest_amount': suggest_amount,
                'signal': signal,
            })

        # 左列：偏差柱状图，右列：明细表格
        rb_left, rb_right = st.columns([55, 45])

        with rb_left:
            non_cash = [r for r in rb_rows if r['cls'] != 'Cash']
            bar_colors = ['#2e7d32' if r['dev_pct'] < 0 else '#d32f2f' for r in non_cash]
            fig_rb = go.Figure()
            fig_rb.add_trace(go.Bar(
                x=[r['display'] for r in non_cash],
                y=[r['dev_pct'] for r in non_cash],
                marker_color=bar_colors,
                text=[f"{r['cur_pct']:.1f}% / {r['tgt_pct']:.1f}%" for r in non_cash],
                textposition='outside',
                customdata=[[r['signal']] for r in non_cash],
                hovertemplate='%{x}<br>当前: %{text}<br>偏差: %{y:+.1f}%<br>信号: %{customdata[0]}<extra></extra>',
            ))
            fig_rb.add_hline(y=0, line_dash='dash', line_color='#888', line_width=1)
            fig_rb.update_layout(
                height=400,
                margin=dict(t=40, b=80),
                yaxis_title='偏差（百分点）',
                yaxis_ticksuffix='%',
                showlegend=False,
            )
            # 在 x 轴下方标注温度计信号
            for i, r in enumerate(non_cash):
                sig = r['signal']
                fig_rb.add_annotation(
                    x=r['display'], y=-max(abs(r['dev_pct']) for r in non_cash) * 0.15 - 1.5,
                    text=sig, showarrow=False,
                    font=dict(size=11, color=_signal_color(sig)),
                    yref='y',
                )
            st.plotly_chart(fig_rb, use_container_width=True)

        with rb_right:
            table_data = []
            for r in rb_rows:
                if r['cls'] == 'Cash':
                    op = '参考'
                elif abs(r['suggest_amount']) < 100:
                    op = '持平'
                elif r['suggest_amount'] > 0:
                    op = f"买入 ¥{r['suggest_amount']:,.0f}"
                else:
                    op = f"卖出 ¥{abs(r['suggest_amount']):,.0f}"
                table_data.append({
                    '资产类别':   r['display'],
                    '当前市值':   f"¥{r['cur_tv']:,.0f}",
                    '当前%':      f"{r['cur_pct']:.1f}%",
                    '目标%':      f"{r['tgt_pct']:.1f}%",
                    '偏差':       f"{r['dev_pct']:+.1f}%",
                    '建议操作':   op,
                    '温度计':     r['signal'],
                })
            rb_df = pd.DataFrame(table_data)
            st.dataframe(rb_df, use_container_width=True, hide_index=True)

        # ─── Section 7: 组合历史压力测试 ───
        st.divider()
        st.subheader("🧪 组合历史压力测试")
        st.caption(
            "用 Asset_Class 权重套到 2005-至今历史数据回测：「如果 2008/2015/2020 年就用这个配置，会经历多大回撤？」"
            "—— 心理校准用，不是预测未来。"
        )

        with st.expander("📊 跑历史压力测试 + 动态目标 What-If", expanded=False):
            from portfolio_stress_test import (
                fetch_all_proxies, _build_daily_returns, compute_portfolio_metrics,
                get_current_weights, PROXY_MAP,
            )
            from nav_engine import save_target_allocation
            import plotly.graph_objects as _go

            _stress_weights = get_current_weights(raw_df)
            if not _stress_weights:
                st.warning("无法读取当前权重")
            else:
                # ── FI 假设滑块 ──
                _fi_rate = st.slider(
                    "FI 假设年收益率（%）",
                    min_value=2.0, max_value=5.0, value=4.0, step=0.5,
                    help="历史上理财年收益率 4-5%；2026 年新发理财已降至 2.5-3%。",
                    key='stress_fi_rate',
                )
                PROXY_MAP['Fixed_Income']['rate'] = _fi_rate / 100
                PROXY_MAP['Cash']['rate'] = max(0, _fi_rate / 100 - 0.025)

                # ── 缓存数据（仅第一次拉，后续滑块仅算组合）──
                if 'stress_data_cache' not in st.session_state:
                    with st.spinner("首次拉 21 年历史数据（约 30 秒）..."):
                        try:
                            _all_classes = list(PROXY_MAP.keys())
                            _fetched = fetch_all_proxies(_all_classes, start='2005-01-01')
                            _daily_returns = _build_daily_returns(_fetched, '2005-01-01')
                            st.session_state['stress_data_cache'] = {
                                'fetched': _fetched,
                                'daily_returns': _daily_returns,
                            }
                        except Exception as _e:
                            st.error(f"拉数据失败: {_e}")
                            st.stop()
                _cache = st.session_state['stress_data_cache']
                _daily_returns = _cache['daily_returns']

                # ── 当前组合压力测试（始终用真实快照权重）──
                _cur_result = compute_portfolio_metrics(_daily_returns, _stress_weights)

                # ── 动态目标权重滑块 ──
                st.markdown("### 🎯 目标权重（动态调整）")
                st.caption(
                    "默认值来自 target_allocation.json（再平衡目标）。"
                    "拖动滑块查看「如果达到这个目标，组合会怎样」。"
                    "**滑块改动不会保存**，仅在点击「保存为新目标」时落 JSON。"
                )

                _target_default = target_alloc  # 已在 Tab 1 顶部加载
                _all_classes_sorted = sorted(_target_default.keys())

                # 用 4 列布局滑块
                _scols = st.columns(4)
                _new_target = {}
                for _i, _ac in enumerate(_all_classes_sorted):
                    with _scols[_i % 4]:
                        _default_pct = int(round(_target_default.get(_ac, 0) * 100))
                        _new_pct = st.number_input(
                            _ac,
                            min_value=0, max_value=100,
                            value=_default_pct, step=1,
                            key=f'stress_target_{_ac}',
                        )
                        _new_target[_ac] = _new_pct / 100

                _total_pct = sum(_new_target.values()) * 100

                # ── 合计验证 ──
                if abs(_total_pct - 100) > 0.5:
                    st.error(f"⚠️ 合计 {_total_pct:.1f}%（应 = 100%）。请调整后再回测。")
                    _tgt_result = None
                else:
                    st.success(f"✅ 合计 {_total_pct:.1f}%")
                    # 保存按钮
                    _save_col, _spacer = st.columns([1, 4])
                    with _save_col:
                        if st.button("💾 保存为新目标", key='stress_save_target',
                                     help="覆盖 target_allocation.json，影响 Section 6 再平衡建议"):
                            try:
                                save_target_allocation(os.path.dirname(csv_path), _new_target)
                                st.success("✅ 已保存（重新加载页面后生效）")
                            except Exception as _e:
                                st.error(f"保存失败: {_e}")

                    # ── 跑目标组合 ──
                    _tgt_result = compute_portfolio_metrics(_daily_returns, _new_target)

                # ── 显示对比 ──
                if 'error' in _cur_result:
                    st.error(f"当前组合回测失败: {_cur_result['error']}")
                elif _tgt_result is not None and 'error' in _tgt_result:
                    st.error(f"目标组合回测失败: {_tgt_result['error']}")
                elif _tgt_result is not None:
                    _diff_cagr = (_tgt_result['cagr'] - _cur_result['cagr']) * 100
                    _diff_mdd = (_tgt_result['max_drawdown'] - _cur_result['max_drawdown']) * 100
                    _cur_p10 = _cur_result.get('rolling_1y_quantiles', {}).get('p10', 0)
                    _tgt_p10 = _tgt_result.get('rolling_1y_quantiles', {}).get('p10', 0)
                    _diff_p10 = (_tgt_p10 - _cur_p10) * 100

                    # 对比表
                    st.markdown("### 📊 当前 vs 目标 对比")
                    _cmp_df = pd.DataFrame([
                        {'指标': '年化 CAGR',
                         '当前': f"{_cur_result['cagr']*100:+.2f}%",
                         '目标': f"{_tgt_result['cagr']*100:+.2f}%",
                         '差异': f"{_diff_cagr:+.2f}pp"},
                        {'指标': '最大回撤',
                         '当前': f"{_cur_result['max_drawdown']*100:+.2f}%",
                         '目标': f"{_tgt_result['max_drawdown']*100:+.2f}%",
                         '差异': f"{_diff_mdd:+.2f}pp"},
                        {'指标': '最差年',
                         '当前': f"{_cur_result['worst_year'][1]*100:+.2f}% ({_cur_result['worst_year'][0]})",
                         '目标': f"{_tgt_result['worst_year'][1]*100:+.2f}% ({_tgt_result['worst_year'][0]})",
                         '差异': f"{(_tgt_result['worst_year'][1] - _cur_result['worst_year'][1])*100:+.2f}pp"},
                        {'指标': '最佳年',
                         '当前': f"{_cur_result['best_year'][1]*100:+.2f}% ({_cur_result['best_year'][0]})",
                         '目标': f"{_tgt_result['best_year'][1]*100:+.2f}% ({_tgt_result['best_year'][0]})",
                         '差异': '—'},
                        {'指标': '滚动 1Y 最差',
                         '当前': f"{_cur_result['rolling_1y_min']*100:+.2f}%",
                         '目标': f"{_tgt_result['rolling_1y_min']*100:+.2f}%",
                         '差异': f"{(_tgt_result['rolling_1y_min'] - _cur_result['rolling_1y_min'])*100:+.2f}pp"},
                        {'指标': '滚动 3Y CAGR 最差',
                         '当前': f"{_cur_result['rolling_3y_min']*100:+.2f}%",
                         '目标': f"{_tgt_result['rolling_3y_min']*100:+.2f}%",
                         '差异': f"{(_tgt_result['rolling_3y_min'] - _cur_result['rolling_3y_min'])*100:+.2f}pp"},
                        {'指标': '滚动 1Y P10',
                         '当前': f"{_cur_p10*100:+.2f}%",
                         '目标': f"{_tgt_p10*100:+.2f}%",
                         '差异': f"{_diff_p10:+.2f}pp"},
                    ])
                    st.dataframe(_cmp_df, hide_index=True, use_container_width=True)

                    # Trade-off 总结
                    if abs(_diff_cagr) > 0.05:
                        if _diff_cagr > 0 and _diff_mdd < 0:
                            _ratio = abs(_diff_mdd) / _diff_cagr
                            st.info(
                                f"💡 **Trade-off**：CAGR 提升 **{_diff_cagr:+.2f}pp**，"
                                f"代价是最大回撤恶化 **{abs(_diff_mdd):.2f}pp**。"
                                f"风险/回报比 = {_ratio:.1f}x"
                            )
                        elif _diff_cagr > 0 and _diff_mdd >= 0:
                            st.success(
                                f"🎉 **目标组合双赢**：CAGR 提升 **{_diff_cagr:+.2f}pp** "
                                f"且最大回撤改善 **{abs(_diff_mdd):.2f}pp**！"
                            )
                        else:
                            st.warning(
                                f"⚠️ **目标组合更差**：CAGR 下降 **{_diff_cagr:.2f}pp**，"
                                f"回撤变化 {_diff_mdd:+.2f}pp"
                            )

                    # 双净值曲线
                    _fig = _go.Figure()
                    _fig.add_trace(_go.Scatter(
                        x=_cur_result['portfolio_nav'].index,
                        y=_cur_result['portfolio_nav'].values,
                        mode='lines', name=f'当前 (CAGR {_cur_result["cagr"]*100:+.1f}%)',
                        line=dict(color='#1f77b4', width=2),
                    ))
                    _fig.add_trace(_go.Scatter(
                        x=_tgt_result['portfolio_nav'].index,
                        y=_tgt_result['portfolio_nav'].values,
                        mode='lines', name=f'目标 (CAGR {_tgt_result["cagr"]*100:+.1f}%)',
                        line=dict(color='#ff7f0e', width=2),
                    ))
                    _fig.update_layout(
                        title='当前 vs 目标 — 净值曲线对比（起点 1.0）',
                        height=380, margin=dict(l=10, r=10, t=40, b=30),
                        xaxis_title='', yaxis_title='净值',
                    )
                    st.plotly_chart(_fig, use_container_width=True)

                    # 年度回报对比
                    _yr_cur = _cur_result.get('yearly_returns', {})
                    _yr_tgt = _tgt_result.get('yearly_returns', {})
                    if _yr_cur and _yr_tgt:
                        _years_sorted = sorted(set(_yr_cur.keys()) | set(_yr_tgt.keys()))
                        _fig2 = _go.Figure()
                        _fig2.add_trace(_go.Bar(
                            x=_years_sorted,
                            y=[_yr_cur.get(y, 0) * 100 for y in _years_sorted],
                            name='当前', marker_color='#1f77b4',
                        ))
                        _fig2.add_trace(_go.Bar(
                            x=_years_sorted,
                            y=[_yr_tgt.get(y, 0) * 100 for y in _years_sorted],
                            name='目标', marker_color='#ff7f0e',
                        ))
                        _fig2.update_layout(
                            barmode='group', title='年度回报对比',
                            height=320, margin=dict(l=10, r=10, t=40, b=30),
                            xaxis_title='', yaxis_title='%',
                        )
                        st.plotly_chart(_fig2, use_container_width=True)

                    # 数据说明
                    with st.expander("📋 代理数据说明", expanded=False):
                        _proxy_rows = []
                        for _ac in _all_classes_sorted:
                            _cfg = PROXY_MAP.get(_ac, {})
                            if _cfg.get('type') == 'fixed_yield':
                                _name = f"{_cfg.get('name','')}（固定 {_cfg.get('rate',0)*100:.1f}%/年）"
                            else:
                                _name = _cfg.get('name', '—')
                            _proxy_rows.append({'Asset_Class': _ac, '历史代理': _name})
                        st.dataframe(pd.DataFrame(_proxy_rows), hide_index=True, use_container_width=True)

                    st.caption(
                        "ℹ️ **不是预测**：历史回测告诉你「如果用这个配置」会怎样。"
                        "**Smart_Beta / Individual_Stock 类用沪深300代理**——个股 alpha 不在回测里。"
                        "**滑块即时**：拖动后立即看到对比变化（数据已缓存，无需重拉）。"
                    )

# ═══════════════════════════════════════════════════════════
# Tab 2: Weekly Update
# ═══════════════════════════════════════════════════════════

if tab_update.open:
    with tab_update:

        st.header("周报更新")

        # ─── Info bar ───
        last_snapshot_date = raw_df['Date'].max()
        last_snapshot_count = len(raw_df[raw_df['Date'] == last_snapshot_date])
        st.markdown(f"**上次快照**: `{last_snapshot_date}` | **持仓数**: {last_snapshot_count}")

        st.divider()

        # ─── New snapshot date ───
        last_date_obj = pd.to_datetime(last_snapshot_date).date()
        default_new_date = last_date_obj + timedelta(days=7)
        new_date = st.date_input(
            "新快照日期",
            value=default_new_date,
            min_value=last_date_obj + timedelta(days=1),
            help="必须晚于上次快照日期",
        )
        new_date_str = new_date.strftime('%Y-%m-%d')

        # ─── Template initialization ───
        if 'update_template' not in st.session_state:
            latest_rows = raw_df[raw_df['Date'] == last_snapshot_date].copy()
            template = latest_rows.drop(columns=['Date']).reset_index(drop=True)
            template['Net_Cash_Flow'] = 0.0
            st.session_state['update_template'] = template

        # ─── Batch CSV Import ───

        def _parse_csv_input(text, prev_template):
            """Parse CSV/TSV text into a DataFrame matching portfolio schema."""
            from io import StringIO

            text = text.strip()
            if not text:
                return None, "输入为空"

            # Auto-detect separator: tab vs comma
            first_line = text.split('\n')[0]
            sep = '\t' if '\t' in first_line else ','

            # Check if first line is a header
            expected_cols = {'Asset_Class', 'Platform', 'Name', 'Code', 'Currency',
                             'Exchange_Rate', 'Shares', 'Current_Price', 'Total_Value', 'Net_Cash_Flow'}
            first_fields = {f.strip() for f in first_line.split(sep)}
            has_header = len(first_fields & expected_cols) >= 3

            try:
                if has_header:
                    df = pd.read_csv(StringIO(text), sep=sep)
                else:
                    df = pd.read_csv(StringIO(text), sep=sep, header=None,
                                     names=list(prev_template.columns))
            except Exception as e:
                return None, f"解析失败: {e}"

            # Ensure all expected columns exist
            for col in expected_cols:
                if col not in df.columns:
                    df[col] = None

            # Fill missing fields from previous template by matching on Code (primary) or Name (fallback)
            prev_by_code = prev_template.set_index('Code')
            prev_by_name = prev_template.set_index('Name')
            for i, row in df.iterrows():
                code = row.get('Code')
                name = row.get('Name')
                prev_row = None
                if code and str(code).strip() and str(code).strip() in prev_by_code.index:
                    prev_row = prev_by_code.loc[str(code).strip()]
                elif name and name in prev_by_name.index:
                    prev_row = prev_by_name.loc[name]
                if prev_row is not None:
                    for col in ['Asset_Class', 'Platform', 'Code', 'Currency', 'Exchange_Rate']:
                        if pd.isna(row.get(col)) or str(row.get(col, '')).strip() == '':
                            df.at[i, col] = prev_row[col]

            # Defaults
            df['Net_Cash_Flow'] = df['Net_Cash_Flow'].fillna(0.0)
            df['Code'] = df['Code'].fillna('')
            df['Exchange_Rate'] = pd.to_numeric(df['Exchange_Rate'], errors='coerce').fillna(1.0)

            # Ensure numeric columns
            for col in ['Shares', 'Current_Price', 'Total_Value', 'Net_Cash_Flow', 'Exchange_Rate']:
                df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)

            # Reorder to match template columns
            df = df[list(prev_template.columns)]
            return df, None

        with st.expander("批量导入 (Paste CSV)", expanded=False):
            st.caption(
                "粘贴 CSV 或 Tab 分隔文本。表头可选。"
                "至少需要: Name, Shares, Current_Price, Total_Value。"
                "缺失字段将从上周模板补全。"
            )
            csv_input = st.text_area(
                "粘贴数据",
                height=200,
                placeholder="Asset_Class\tPlatform\tName\tCode\tCurrency\tExchange_Rate\tShares\tCurrent_Price\tTotal_Value\tNet_Cash_Flow\n"
                            "US_Index_Fund\t标普场外\t摩根标普500\tQDII A\tCNY\t1.0\t13108.21\t1.62\t21235.30\t0",
                key="csv_batch_input",
            )
            if st.button("解析", key="parse_csv_batch"):
                parsed_df, err = _parse_csv_input(csv_input, st.session_state['update_template'])
                if err:
                    st.error(err)
                else:
                    st.session_state['update_template'] = parsed_df
                    st.success(f"已解析 {len(parsed_df)} 行")
                    st.rerun()

        from dca_text_parser import parse_dca_text as _parse_dca_text

        # ─── 📋 定投记录导入（无短信标的）───────────────────────────
        st.subheader("📋 步骤一（补充）：导入定投记录（无短信标的）")
        st.caption("对于没有短信通知的标的（如天弘标普500、长城短债），在此粘贴定投记录，格式：每个标的以 `code: <代码>` 开头，后接每笔买入的「金额,份额,净值」。")

        dca_text = st.text_area(
            "定投记录",
            height=120,
            key="dca_input",
            placeholder="code: 022523\n100,45.14,2.2155\n100,45.56,2.1947\n\ncode: 007194\n10000,7944.05,1.2583",
        )
        if st.button("🔍 解析定投记录", key="dca_parse", type="primary"):
            if dca_text.strip():
                _entries, _errs = _parse_dca_text(dca_text, st.session_state['update_template'])
                st.session_state['dca_parsed'] = {'entries': _entries, 'errors': _errs}
                st.rerun()
            else:
                st.warning("请先粘贴定投记录")

        if 'dca_parsed' in st.session_state:
            _dp = st.session_state['dca_parsed']
            _dp_entries = _dp['entries']
            _dp_errors  = _dp['errors']

            for _err in _dp_errors:
                st.warning(f"⚠️ {_err}")

            if _dp_entries:
                st.markdown(f"**解析结果：共 {len(_dp_entries)} 条买入记录**")
                _preview_rows = [
                    {
                        '代码':   e['asset_code'],
                        '名称':   e['asset_name'],
                        '金额':   f"¥{e['amount']:,.2f}",
                        '份额':   e['shares'],
                        '净值':   e['price'],
                    }
                    for e in _dp_entries
                ]
                st.dataframe(_preview_rows, use_container_width=True, hide_index=True)

                if st.button("✅ 应用到调仓辅助器", key="dca_apply", type="primary"):
                    for e in _dp_entries:
                        st.session_state['rebalance_entries'].append(e)
                    _n = len(_dp_entries)
                    del st.session_state['dca_parsed']
                    st.success(f"✅ 已登记 {_n} 条交易到调仓辅助器，请在步骤二确认后点「应用到持仓表」")
                    st.rerun()
            else:
                st.info("没有可导入的记录")

            if st.button("清除解析结果", key="dca_clear"):
                del st.session_state['dca_parsed']
                st.rerun()

        st.divider()

        # ─── 📱 短信解析（第一步）───────────────────────────────
        st.subheader("📱 步骤一：导入定投确认短信")
        st.caption("粘贴本周所有定投确认短信，系统自动更新份额、净值，并登记调仓记录。完成后再手动补充其余持仓价格。")

        sms_text = st.text_area("短信内容（多条短信用空行分隔）", height=120, key="sms_input",
                                placeholder="【博时基金】尊敬的...确认成功，份额为...净值为...\n\n【南方基金】...")
        if st.button("🔍 解析短信", key="sms_parse", type="primary"):
            if sms_text.strip():
                from sms_parser import parse_sms
                _holdings = [
                    {'code': str(row['Code']), 'name': str(row['Name'])}
                    for _, row in st.session_state['update_template'][
                        st.session_state['update_template']['Asset_Class'] != 'Cash'
                    ].iterrows()
                    if pd.notna(row['Name']) and pd.notna(row['Code'])
                ]
                _parsed = parse_sms(sms_text, _holdings, data_dir=os.path.dirname(csv_path))
                st.session_state['sms_parsed'] = _parsed
                st.rerun()
            else:
                st.warning("请先粘贴短信内容")

        if 'sms_parsed' in st.session_state:
            _parsed = st.session_state['sms_parsed']
            st.markdown("**解析结果：**")
            _any_error = False
            for i, r in enumerate(_parsed):
                if r.get('parse_error'):
                    st.error(f"第{i+1}条短信无法解析")
                    _any_error = True
                    continue
                _match_str = f"{r['matched_code']} ({r['matched_name']})" if r['matched_code'] else "❓ 未匹配"
                _gold_str  = f"（{r['shares']}克）" if r['is_gold'] else ""
                st.markdown(
                    f"**{i+1}.** {r['confirm_date']} · {r['action']} · "
                    f"{r['fund_name']} → {_match_str}  "
                    f"金额 ¥{r['amount']:,.2f}{_gold_str} · 净值 {r['nav']:.4f} · 份额 {r['shares']}"
                )
                if not r['matched_code']:
                    # 未匹配：提供两种处理方式
                    _tab_match, _tab_new = st.tabs(["🔗 匹配现有持仓", "🆕 新建仓"])

                    with _tab_match:
                        _options = [''] + [
                            f"{row['Name']} ({row['Code']})"
                            for _, row in st.session_state['update_template'][
                                st.session_state['update_template']['Asset_Class'] != 'Cash'
                            ].iterrows()
                            if pd.notna(row['Name'])
                        ]
                        _sel = st.selectbox(f"选择持仓", _options, key=f"sms_match_{i}")
                        if _sel:
                            _name, _code = _sel.rsplit(' (', 1)
                            _code = _code.rstrip(')')
                            _parsed[i]['matched_code'] = _code
                            _parsed[i]['matched_name'] = _name
                            _parsed[i]['_is_new_position'] = False
                            st.session_state['sms_parsed'] = _parsed
                            # 自动保存映射，下次同名短信精确匹配
                            from sms_parser import add_sms_mapping
                            add_sms_mapping(os.path.dirname(csv_path), r['fund_name'], _code, _name)

                    with _tab_new:
                        st.caption("填写新标的信息，系统会验证 Code 并查询基金名称确认无误后建仓。")
                        _nc1, _nc2 = st.columns(2)
                        _new_code = _nc1.text_input("Code", key=f"new_code_{i}",
                            placeholder="如 513400 / HK9992 / 600309.SS")
                        _new_cls  = _nc2.selectbox("Asset_Class", options=sorted(VALID_ASSET_CLASSES),
                            key=f"new_cls_{i}")
                        _nc3, _nc4 = st.columns(2)
                        _new_name = _nc3.text_input("Name（持仓显示名）", key=f"new_name_{i}",
                            placeholder="如 道指ETF")
                        _new_platform = _nc4.text_input("Platform", key=f"new_platform_{i}",
                            placeholder="如 标普场外")
                        _nc5, _nc6 = st.columns(2)
                        _new_ccy = _nc5.selectbox("Currency", options=["CNY","HKD","EUR","USD"],
                            key=f"new_ccy_{i}")
                        _new_yf  = _nc6.text_input("yf_symbol（可选，个股用）", key=f"new_yf_{i}",
                            placeholder="如 0700.HK / SAP.DE")

                        # 验证按钮：拉取净值 + 查询基金名称
                        if st.button(f"🔍 验证 Code 并拉取净值", key=f"verify_code_{i}"):
                            if not _new_code.strip():
                                st.warning("请先填写 Code")
                            else:
                                from price_fetcher import _route, lookup_fund_name
                                import re as _re
                                _vcode = _new_code.strip()
                                with st.spinner(f"验证 {_vcode}..."):
                                    _vres = _route(_vcode)
                                st.session_state[f'_verify_{i}'] = {
                                    'code': _vcode,
                                    'result': _vres,
                                    'fund_name': lookup_fund_name(_vcode) if _re.match(r'^\d{6}$', _vcode) else None,
                                }
                                st.rerun()

                        # 显示验证结果
                        if f'_verify_{i}' in st.session_state:
                            _v = st.session_state[f'_verify_{i}']
                            _vres = _v['result']
                            if _vres['status'] == 'ok':
                                _vname = _v.get('fund_name')
                                _vname_str = f"\n\n   天天基金名称：**{_vname}**" if _vname else ""
                                st.success(
                                    f"✅ 验证成功\n\n"
                                    f"   Code：`{_v['code']}`{_vname_str}\n\n"
                                    f"   最新净值：**{_vres['price']:.4f}**（{_vres.get('date','')}）\n\n"
                                    f"   请确认与您要建仓的标的一致"
                                )
                            else:
                                st.error(f"❌ 拉取失败：{_vres['msg']}，请检查 Code 是否正确")

                        # 确认建仓按钮（需要验证成功才能点）
                        _verify_ok = (
                            f'_verify_{i}' in st.session_state and
                            st.session_state[f'_verify_{i}']['result']['status'] == 'ok' and
                            st.session_state[f'_verify_{i}']['code'] == _new_code.strip()
                        )
                        if st.button(f"✅ 确认新建仓", key=f"confirm_new_{i}",
                                     type="primary", disabled=not _verify_ok):
                            if _new_name.strip() and _new_cls:
                                _parsed[i]['matched_code'] = _new_code.strip()
                                _parsed[i]['matched_name'] = _new_name.strip()
                                _parsed[i]['_is_new_position'] = True
                                _parsed[i]['_new_asset'] = {
                                    'Code':        _new_code.strip(),
                                    'Name':        _new_name.strip(),
                                    'Asset_Class': _new_cls,
                                    'Platform':    _new_platform.strip() or '场外',
                                    'Currency':    _new_ccy,
                                    'yf_symbol':   _new_yf.strip(),
                                }
                                # 保存映射，下次同名短信精确匹配
                                from sms_parser import add_sms_mapping
                                add_sms_mapping(os.path.dirname(csv_path),
                                                r['fund_name'], _new_code.strip(), _new_name.strip())
                                # 后续同 fund_name 的未匹配条目自动关联为追加买入
                                _auto_linked = 0
                                for j in range(i + 1, len(_parsed)):
                                    if (not _parsed[j].get('matched_code') and
                                            _parsed[j].get('fund_name') == r['fund_name']):
                                        _parsed[j]['matched_code'] = _new_code.strip()
                                        _parsed[j]['matched_name'] = _new_name.strip()
                                        _parsed[j]['_is_new_position'] = False  # 追加买入
                                        _auto_linked += 1
                                # 清理验证缓存
                                st.session_state.pop(f'_verify_{i}', None)
                                st.session_state['sms_parsed'] = _parsed
                                if _auto_linked:
                                    st.toast(f"已自动关联后续 {_auto_linked} 条同标的短信为追加买入")
                                st.rerun()
                            else:
                                st.warning("Name 和 Asset_Class 为必填项")

            if not _any_error:
                if st.button("✅ 应用解析结果", key="sms_apply", type="primary"):
                    _applied = 0
                    for r in _parsed:
                        if r.get('parse_error') or not r['matched_code']:
                            continue
                        _is_new = r.get('_is_new_position', False)
                        _new_asset = r.get('_new_asset', {})
                        st.session_state['rebalance_entries'].append({
                            'type':        r['action'],
                            'asset_name':  r['matched_name'] if not _is_new else '新增标的',
                            'asset_label': f"{r['matched_name']} ({r['matched_code']})",
                            'asset_code':  r['matched_code'] if not _is_new else '',
                            'amount':      r['amount'],
                            'price':       r['nav'],
                            'fee':         0.0,
                            'shares':      float(r['shares']),
                            'is_new':      _is_new,
                            'new_asset':   _new_asset if _is_new else {},
                        })
                        _applied += 1
                    # 清理验证缓存
                    for i in range(len(_parsed)):
                        st.session_state.pop(f'_verify_{i}', None)
                    del st.session_state['sms_parsed']
                    st.success(f"✅ 已登记 {_applied} 条交易到调仓辅助器，请在步骤二确认后点「应用到持仓表」")
                    st.rerun()

            if st.button("清除解析结果", key="sms_clear"):
                del st.session_state['sms_parsed']
                st.rerun()

        st.divider()

        # ─── 短信匹配 Map 管理 ───
        with st.expander("🗂️ 短信匹配记录（sms_code_map）", expanded=False):
            from sms_parser import load_sms_map, save_sms_map
            _sms_map = load_sms_map(os.path.dirname(csv_path))
            if _sms_map:
                st.caption(f"共 {len(_sms_map)} 条精确匹配记录，下次解析同名短信自动命中，无需手动匹配。")
                _del_key = None
                for _fn, _entry in _sms_map.items():
                    _mc1, _mc2, _mc3 = st.columns([5, 3, 1])
                    _mc1.markdown(f"`{_fn}`")
                    _mc2.markdown(f"→ **{_entry['name']}** `{_entry['code']}`")
                    if _mc3.button("删除", key=f"del_smsmap_{_fn}"):
                        _del_key = _fn
                if _del_key:
                    del _sms_map[_del_key]
                    save_sms_map(os.path.dirname(csv_path), _sms_map)
                    st.rerun()
            else:
                st.caption("暂无记录。手动匹配或新建仓确认后自动保存。")

        st.divider()

        # ─── 调仓辅助器（步骤二）───
        with st.expander("⚖️ 步骤二：调仓辅助器（登记所有买卖 / 外部入金）", expanded=True):
            st.caption(
                "登记本期所有买卖及外部资金操作。点击「应用」后：\n"
                "① 更新 Shares（确认份额优先，无份额则金额÷净值估算）；"
                "② 更新 Cash 行 Total_Value；"
                "③ 在相关资产行写入 Net_Cash_Flow（买入为正，卖出为负）；"
                "④ 新增标的自动追加到持仓表（含初始 Shares）。"
            )

            if 'rebalance_entries' not in st.session_state:
                st.session_state['rebalance_entries'] = []

            col_add1, col_add2, col_add3, col_add4 = st.columns(4)
            with col_add1:
                if st.button("＋ 买入", key="rb_add_buy"):
                    st.session_state['rebalance_entries'].append(
                        {'type': '买入', 'asset_name': '', 'amount': 0.0, 'price': 0.0, 'fee': 0.0, 'is_new': False, 'new_asset': {}})
                    st.rerun()
            with col_add2:
                if st.button("＋ 卖出", key="rb_add_sell"):
                    st.session_state['rebalance_entries'].append(
                        {'type': '卖出', 'asset_name': '', 'amount': 0.0, 'price': 0.0, 'fee': 0.0, 'is_new': False, 'new_asset': {}})
                    st.rerun()
            with col_add3:
                if st.button("＋ 外部入金", key="rb_add_ext_in"):
                    st.session_state['rebalance_entries'].append(
                        {'type': '外部入金', 'asset_name': '', 'amount': 0.0, 'price': 0.0, 'fee': 0.0, 'is_new': False, 'new_asset': {}})
                    st.rerun()
            with col_add4:
                if st.button("＋ 外部取出", key="rb_add_ext_out"):
                    st.session_state['rebalance_entries'].append(
                        {'type': '外部取出', 'asset_name': '', 'amount': 0.0, 'price': 0.0, 'fee': 0.0, 'is_new': False, 'new_asset': {}})
                    st.rerun()

            # Build asset options: "Name (Code)" for clarity, excluding Cash
            asset_rows = st.session_state['update_template'][st.session_state['update_template']['Asset_Class'] != 'Cash'].dropna(subset=['Name'])
            def _asset_label(row):
                code = str(row.get('Code', '')).strip()
                name = str(row.get('Name', '')).strip()
                return f"{name} ({code})" if code else name
            asset_options_labels = [_asset_label(r) for _, r in asset_rows.iterrows()] + ['新增标的']
            # Keep a mapping from label back to Name (for NCF writing)
            asset_label_to_name = {_asset_label(r): r['Name'] for _, r in asset_rows.iterrows()}
            asset_label_to_name['新增标的'] = '新增标的'
            # label → Code（用于同名资产的精确匹配，如 GOLD / GOLD.P）
            asset_label_to_code = {_asset_label(r): str(r.get('Code', '')) for _, r in asset_rows.iterrows()}
            asset_label_to_code['新增标的'] = ''

            # 标签 → 原始货币（用于 Price 字段币种标签）
            # 优先看持仓表 Currency 字段；若为 CNY 但 Code 形如港股，强制识别为 HKD
            import re as _re_ccy
            def _detect_ccy(row):
                ccy = str(row.get('Currency', 'CNY')).strip().upper() or 'CNY'
                code = str(row.get('Code', '')).strip()
                # Code 形如 HK0700 / 0700.HK 强制为 HKD（覆盖历史 Currency=CNY 的情况）
                if _re_ccy.match(r'^HK\d+$', code, _re_ccy.IGNORECASE) or \
                   _re_ccy.match(r'^\d+\.HK$', code, _re_ccy.IGNORECASE):
                    return 'HKD'
                return ccy
            asset_label_to_ccy = {_asset_label(r): _detect_ccy(r) for _, r in asset_rows.iterrows()}
            asset_label_to_ccy['新增标的'] = 'CNY'

            entries = st.session_state['rebalance_entries']
            to_remove = []
            type_labels = {'买入': '🟢 买入', '卖出': '🔴 卖出', '外部入金': '🔵 外部入金', '外部取出': '🟠 外部取出'}

            for idx, entry in enumerate(entries):
                c1, c2, c3, c4 = st.columns([1.0, 2.5, 1.8, 0.5])
                with c1:
                    st.markdown("　")  # label 占位，与其他列对齐
                    st.markdown(f"**{type_labels.get(entry['type'], entry['type'])}**")
                with c2:
                    if entry['type'] in ('买入', '卖出'):
                        current_label = entry.get('asset_label', '')
                        # 短信新建仓进来时 asset_label 是具体基金名（不在 options 里），
                        # 需映射到"新增标的"让 selectbox 正确选中
                        if entry.get('is_new') and current_label not in ([''] + asset_options_labels):
                            current_label = '新增标的'
                        selected_label = st.selectbox(
                            "资产标的",
                            options=[''] + asset_options_labels,
                            index=([''] + asset_options_labels).index(current_label)
                                  if current_label in ([''] + asset_options_labels) else 0,
                            key=f"rb_asset_{idx}",
                            placeholder="选择资产（名称 + 代码）...",
                        )
                        entry['asset_label'] = selected_label
                        entry['asset_name'] = asset_label_to_name.get(selected_label, selected_label)
                        entry['asset_code'] = asset_label_to_code.get(selected_label, '')
                        entry['is_new'] = (selected_label == '新增标的')
                    else:
                        st.markdown("*外部资金*")
                        entry['asset_name'] = ''
                        entry['is_new'] = False
                with c3:
                    entry['amount'] = st.number_input(
                        "买入/卖出总金额 (CNY)", value=float(entry['amount']), min_value=0.0, step=100.0,
                        format="%.2f", key=f"rb_amt_{idx}",
                        help=(
                            "本次操作的人民币总金额（券商成交金额，不含手续费）。"
                            "买入填券商显示的成交金额，卖出填到账金额（扣费前）。"
                            "手续费在右下框单独填写，会与本金额合并写入 NCF。"
                        ),
                    )
                with c4:
                    st.markdown("　")  # label 占位
                    if st.button("✕", key=f"rb_del_{idx}"):
                        to_remove.append(idx)

                # 买入/卖出：展示成交价和手续费（可选，用于 transaction.csv 记录）
                if entry['type'] in ('买入', '卖出'):
                    # 检测当前所选标的的原始货币
                    _entry_ccy = asset_label_to_ccy.get(entry.get('asset_label', ''), 'CNY')

                    s_col, p_col, f_col = st.columns(3)
                    with s_col:
                        _shares_val = float(entry.get('shares', 0.0) or 0.0)
                        _shares_help = (
                            "短信确认份额（自动填入，精确值）。手动买入请填确认份额，"
                            "不填则由「金额 ÷ 成交净值」估算。港股填股数（如 100）。"
                        )
                        entry['shares'] = st.number_input(
                            "确认份额（短信自动填）",
                            value=_shares_val, min_value=0.0, format="%.4f",
                            key=f"rb_shares_{idx}",
                            help=_shares_help,
                        )
                    with p_col:
                        _price_label = f"成交单价（{_entry_ccy}，必填）" if _entry_ccy != 'CNY' \
                            else "申购/赎回确认净值（CNY，必填）"
                        _price_help = (
                            f"原始货币（{_entry_ccy}）单价，用于 transaction.csv 成本记录。"
                            f"对于港股请填港币股价（如 449.6 HKD/股）。"
                            f"主金额栏请填券商显示的人民币结算金额。"
                        ) if _entry_ccy != 'CNY' else \
                        "基金净值或黄金单价（CNY），用于 transaction.csv 成本记录及份额估算。"
                        entry['price'] = st.number_input(
                            _price_label,
                            value=float(entry.get('price', 0.0)), min_value=0.0, format="%.4f",
                            key=f"rb_price_{idx}",
                            help=_price_help,
                        )
                    with f_col:
                        entry['fee'] = st.number_input(
                            "手续费 CNY（可选，默认0）",
                            value=float(entry.get('fee', 0.0)), min_value=0.0, format="%.2f",
                            key=f"rb_fee_{idx}",
                            help="券商显示的交易费用（已计入 NCF 投资成本，Cash 同步扣减）",
                        )

                    # 港股提示：让用户知道主金额栏要填券商人民币结算金额
                    if _entry_ccy == 'HKD' and entry.get('amount', 0) == 0:
                        st.caption(
                            f"💡 港股提示：主金额栏请填**券商显示的人民币成交金额**（已含汇率换算）。"
                            f"成交单价填港币原始价。手续费已含在 NCF 投资成本中。"
                        )

                # 新增标的子表单
                if entry.get('is_new'):
                    st.info("新标的信息 — 应用后将追加一行到持仓表，请之后手动填写份额/价格/市值。如填写 yf_symbol,会自动注册到 yf_symbols.json,Research Tab 立即可见基本面")
                    na = entry.get('new_asset', {})
                    nc1, nc2, nc3, nc4, nc5, nc6 = st.columns([1.3, 1.3, 1.8, 1.3, 1.0, 1.4])
                    with nc1:
                        na['Asset_Class'] = st.selectbox("类别", options=sorted(VALID_ASSET_CLASSES),
                            index=sorted(VALID_ASSET_CLASSES).index(na['Asset_Class']) if na.get('Asset_Class') in VALID_ASSET_CLASSES else 0,
                            key=f"rb_new_ac_{idx}")
                    with nc2:
                        na['Platform'] = st.text_input("平台", value=na.get('Platform', ''), key=f"rb_new_plat_{idx}")
                    with nc3:
                        na['Name'] = st.text_input("名称", value=na.get('Name', ''), key=f"rb_new_name_{idx}")
                    with nc4:
                        na['Code'] = st.text_input("代码", value=na.get('Code', ''), key=f"rb_new_code_{idx}")
                    with nc5:
                        # 智能默认 Currency: 根据 Code 推断,用户可改
                        from fundamentals import infer_currency
                        _ccy_default = na.get('Currency') or infer_currency(na.get('Code', ''), na.get('Asset_Class', ''))
                        na['Currency'] = st.selectbox("货币", options=["CNY", "HKD", "USD", "EUR"],
                            index=["CNY", "HKD", "USD", "EUR"].index(_ccy_default) if _ccy_default in ["CNY", "HKD", "USD", "EUR"] else 0,
                            key=f"rb_new_ccy_{idx}",
                            help="根据 Code 智能推断:HK 开头/.HK 后缀→HKD;6 位数字→CNY;SAP→USD")
                    with nc6:
                        na['yf_symbol'] = st.text_input("yf_symbol(可选)", value=na.get('yf_symbol', ''),
                            key=f"rb_new_yf_{idx}",
                            help="如 9992.HK / 600309.SS / SAP。填写后自动注册到 yf_symbols.json,Research Tab 立即可见基本面")
                    entry['new_asset'] = na

            for idx in reversed(to_remove):
                st.session_state['rebalance_entries'].pop(idx)
            if to_remove:
                st.rerun()

            if entries:
                st.divider()

                # 买入/卖出含费成本（NCF 与 Cash 都按"成交金额 + 手续费"扣减）
                # 卖出时手续费从到手金额里扣，所以 Cash 增加 = (成交金额 - 手续费)
                total_buy  = sum(e['amount'] + e.get('fee', 0.0) for e in entries if e['type'] == '买入')
                total_sell = sum(e['amount'] - e.get('fee', 0.0) for e in entries if e['type'] == '卖出')
                ext_in     = sum(e['amount'] for e in entries if e['type'] == '外部入金')
                ext_out    = sum(e['amount'] for e in entries if e['type'] == '外部取出')
                cash_delta   = total_sell - total_buy + ext_in - ext_out
                external_ncf = ext_in - ext_out

                prev_cash_rows = st.session_state['update_template'][st.session_state['update_template']['Asset_Class'] == 'Cash']
                prev_cash_tv   = prev_cash_rows['Total_Value'].sum() if len(prev_cash_rows) > 0 else 0.0
                new_cash_tv    = prev_cash_tv + cash_delta

                res_col1, res_col2, res_col3, res_col4, res_col5 = st.columns(5)
                with res_col1:
                    st.metric("当前 Cash", f"¥{prev_cash_tv:,.0f}")
                with res_col2:
                    st.metric("操作后 Cash", f"¥{new_cash_tv:,.0f}", delta=f"{cash_delta:+,.0f}")
                with res_col3:
                    st.metric("Cash NCF（外部）", f"¥{external_ncf:+,.0f}", help="只有外部入金/取出计入 NCF")
                with res_col4:
                    st.metric("买入合计", f"¥{total_buy:,.0f}")
                with res_col5:
                    st.metric("卖出合计", f"¥{total_sell:,.0f}")

                if st.button("✅ 应用到持仓表", type="primary", key="rb_apply"):
                    template = st.session_state['update_template'].copy()
                    _template_before = template.copy()  # 应用前快照，用于 diff 高亮

                    # 预检警告（不阻断）
                    if new_cash_tv < 0:
                        st.warning(f"应用后 Cash 将为负 (¥{new_cash_tv:,.0f})，请检查买入金额")
                    if total_buy > prev_cash_tv and prev_cash_tv > 0:
                        st.warning(f"买入合计 ¥{total_buy:,.0f} 超过当前 Cash ¥{prev_cash_tv:,.0f}")
                    for e in entries:
                        if e['type'] == '卖出' and e['asset_name'] and not e['is_new']:
                            mask = template['Name'] == e['asset_name']
                            if mask.any():
                                asset_tv = template.loc[mask, 'Total_Value'].iloc[0]
                                if e['amount'] > asset_tv:
                                    st.warning(f"卖出「{e['asset_name']}」¥{e['amount']:,.0f} 超过当前市值 ¥{asset_tv:,.0f}")

                    # 更新 Cash 行
                    cash_mask = template['Asset_Class'] == 'Cash'
                    if cash_mask.any():
                        if cash_mask.sum() == 1:
                            ci = template[cash_mask].index[0]
                            template.at[ci, 'Total_Value']   = round(new_cash_tv, 2)
                            template.at[ci, 'Shares']        = round(new_cash_tv, 2)
                            template.at[ci, 'Net_Cash_Flow'] = round(external_ncf, 2)
                        else:
                            st.warning("检测到多条 Cash 行，请手动更新 Cash 的 Total_Value 和 NCF")
                    else:
                        st.warning("未找到 Cash 行，请手动更新")

                    # 写入各资产 NCF + Shares（已有持仓）
                    # NCF 含费：买入 = +(amount + fee)；卖出 = -(amount - fee)
                    for e in entries:
                        if e['type'] not in ('买入', '卖出') or not e['asset_name'] or e['is_new']:
                            continue
                        # 优先用 Code 精确匹配（避免同名资产如 GOLD/GOLD.P 混淆）
                        _e_code = e.get('asset_code', '')
                        if _e_code:
                            mask = template['Code'].astype(str) == _e_code
                        else:
                            mask = template['Name'] == e['asset_name']
                        if not mask.any():
                            st.warning(f"找不到资产「{e['asset_name']}」，跳过写入")
                            continue
                        if mask.sum() > 1:
                            st.warning(f"「{e['asset_name']}」有 {mask.sum()} 条匹配行，写入到第一条，请手动核查其余行")
                        idx_row = template[mask].index[0]
                        fee = e.get('fee', 0.0) or 0.0

                        # --- Shares 更新 ---
                        confirmed_shares = float(e.get('shares', 0.0) or 0.0)
                        if confirmed_shares > 0:
                            # 优先用确认份额（短信精确值 or 用户手填）
                            delta_shares = confirmed_shares if e['type'] == '买入' else -confirmed_shares
                        elif float(e.get('price', 0.0) or 0.0) > 0:
                            # 用金额 / 净值反算（price 是原始币种，amount 是 CNY）
                            er = float(template.at[idx_row, 'Exchange_Rate'] or 1.0)
                            price_cny = e['price'] * er
                            delta_shares = (e['amount'] / price_cny) if e['type'] == '买入' \
                                else -(e['amount'] / price_cny)
                        else:
                            delta_shares = 0.0
                            st.warning(f"「{e['asset_name']}」未填净值，Shares 无法计算，请手动更新")

                        if delta_shares != 0.0:
                            old_shares = float(template.at[idx_row, 'Shares'] or 0.0)
                            template.at[idx_row, 'Shares'] = max(0.0, round(old_shares + delta_shares, 6))

                        # --- NCF 写入 ---
                        ncf_delta = (e['amount'] + fee) if e['type'] == '买入' else -(e['amount'] - fee)
                        template.at[idx_row, 'Net_Cash_Flow'] = round(
                            (template.at[idx_row, 'Net_Cash_Flow'] or 0) + ncf_delta, 2
                        )

                    # 追加新标的行
                    new_rows = []
                    for e in entries:
                        if e['type'] not in ('买入', '卖出') or not e.get('is_new'):
                            continue
                        na = e.get('new_asset', {})
                        if not na.get('Name'):
                            st.warning("新增标的缺少 Name 字段，跳过追加")
                            continue
                        if na['Name'] in template['Name'].values:
                            st.warning(f"「{na['Name']}」已存在于持仓表，建议改用「买入」选择现有资产")
                        fee = e.get('fee', 0.0) or 0.0
                        if e['type'] == '买入':
                            ncf_val = e['amount'] + fee
                        else:
                            ncf_val = -(e['amount'] - fee)
                        # 新标的初始 Shares：优先确认份额，否则金额/净值反算
                        _confirmed = float(e.get('shares', 0.0) or 0.0)
                        if _confirmed > 0:
                            _initial_shares = _confirmed
                        elif float(e.get('price', 0.0) or 0.0) > 0:
                            _initial_shares = round(e['amount'] / e['price'], 6)
                        else:
                            _initial_shares = 0.0
                        new_rows.append({
                            'Asset_Class':   na.get('Asset_Class', ''),
                            'Platform':      na.get('Platform', ''),
                            'Name':          na.get('Name', ''),
                            'Code':          na.get('Code', ''),
                            'Currency':      na.get('Currency', 'CNY'),
                            'Exchange_Rate': 1.0,
                            'Shares':        _initial_shares,
                            'Current_Price': 0.0,
                            'Total_Value':   0.0,
                            'Net_Cash_Flow': round(ncf_val, 2),
                        })

                        # 同步注册 yf_symbol 映射(如用户填了)
                        _yf_sym_new = (na.get('yf_symbol') or '').strip()
                        _code_new = (na.get('Code') or '').strip()
                        if _yf_sym_new and _code_new:
                            try:
                                from fundamentals import add_yf_symbol
                                add_yf_symbol(os.path.dirname(csv_path), _code_new, _yf_sym_new,
                                              show_fundamentals=True)
                                st.success(f"✅ 已注册 yf_symbol 映射: {_code_new} → {_yf_sym_new}")
                            except Exception as _e:
                                st.warning(f"yf_symbol 注册失败: {_e}")
                    if new_rows:
                        template = pd.concat([template, pd.DataFrame(new_rows)], ignore_index=True)

                    # ─── 暂存 transaction 条目（不落盘，等保存快照时统一提交）───
                    if 'pending_transactions' not in st.session_state:
                        st.session_state['pending_transactions'] = []
                    for e in entries:
                        if e['type'] not in ('买入', '卖出') or not e['asset_name']:
                            continue
                        # 新增标的：从 new_asset 字典取真实字段，不从 template 查（template 里是真实名字，asset_name 是'新增标的'）
                        if e.get('is_new') and e.get('new_asset'):
                            na = e['new_asset']
                            tx_name        = na.get('Name', '')
                            tx_code        = na.get('Code', '')
                            tx_asset_class = na.get('Asset_Class', '')
                            tx_platform    = na.get('Platform', '')
                            tx_price_ccy   = na.get('Currency', 'CNY')
                            asset_row      = None
                        else:
                            asset_mask = template['Name'] == e['asset_name']
                            asset_row = template[asset_mask].iloc[0] if asset_mask.any() else None
                            tx_name        = e['asset_name']
                            tx_code        = asset_row['Code']        if asset_row is not None else ''
                            tx_asset_class = asset_row['Asset_Class'] if asset_row is not None else ''
                            tx_platform    = asset_row['Platform']    if asset_row is not None else ''
                            tx_price_ccy   = str(asset_row.get('Currency', '') or '').strip() if asset_row is not None else ''
                        price_val = e.get('price', 0.0)
                        if not price_val or price_val <= 0:
                            price_val = float(asset_row['Current_Price']) if asset_row is not None else 0.0
                        # 成交价统一存 CNY 单价（Amount_CNY / 份额），不存外币原价
                        _tx_shares = abs(float(e.get('shares', 0.0) or 0.0))
                        if _tx_shares <= 0 and price_val > 0:
                            # 没有份额时用原价×汇率反算
                            _er = float(asset_row['Exchange_Rate']) if asset_row is not None else 1.0
                            _tx_shares = e['amount'] / (price_val * _er) if price_val * _er > 0 else 0
                        price_cny = round(e['amount'] / _tx_shares, 6) if _tx_shares > 0 else 0.0
                        st.session_state['pending_transactions'].append({
                            'Date':           new_date_str,
                            'Asset_Class':    tx_asset_class,
                            'Platform':       tx_platform,
                            'Name':           tx_name,
                            'Code':           tx_code,
                            'Type':           e['type'],
                            'Amount_CNY':     round(e['amount'], 2),
                            'Price':          price_cny,
                            'Price_Currency': 'CNY',
                            'Fee_CNY':        round(e.get('fee', 0.0), 2),
                        })

                    st.session_state['update_template'] = template
                    st.session_state['rebalance_entries'] = []

                    # 记录 diff：Shares / NCF 有变化的标的
                    _diff_items = []
                    for _, row in template.iterrows():
                        name = row.get('Name', '')
                        code = str(row.get('Code', ''))
                        before_row = _template_before[_template_before['Name'] == name]
                        if before_row.empty:
                            # 新增标的
                            _diff_items.append({
                                'name': name, 'code': code,
                                'shares_before': 0.0, 'shares_after': float(row.get('Shares', 0)),
                                'ncf_delta': float(row.get('Net_Cash_Flow', 0)),
                                'is_new': True,
                            })
                        else:
                            b = before_row.iloc[0]
                            s_before = float(b.get('Shares', 0))
                            s_after  = float(row.get('Shares', 0))
                            ncf_delta = float(row.get('Net_Cash_Flow', 0)) - float(b.get('Net_Cash_Flow', 0))
                            if abs(s_after - s_before) > 0.001 or abs(ncf_delta) > 0.01:
                                _diff_items.append({
                                    'name': name, 'code': code,
                                    'shares_before': s_before, 'shares_after': s_after,
                                    'ncf_delta': ncf_delta,
                                    'is_new': False,
                                })
                    if _diff_items:
                        st.session_state['_apply_diff'] = _diff_items

                    st.rerun()

            if entries and st.button("清空所有条目", key="rb_clear", type="secondary"):
                st.session_state['rebalance_entries'] = []
                st.rerun()

        # ─── Editable table ───
        st.subheader("步骤三：确认持仓数据 / 刷新净值")
        st.caption("调仓辅助器应用后，Shares / NCF 已自动更新。点「刷新净值」拉取最新 Current_Price，固定收益如拉取失败请手动填写，最后重算市值。")

        # 调仓辅助器应用后的 diff 高亮
        if '_apply_diff' in st.session_state:
            _diff = st.session_state['_apply_diff']
            _diff_col, _diff_close = st.columns([10, 1])
            with _diff_col:
                _diff_lines = []
                for d in _diff:
                    if d['is_new']:
                        _diff_lines.append(f"🆕 **{d['name']}** 新建仓 {d['shares_after']:.2f}份（NCF +¥{d['ncf_delta']:,.0f}）")
                    else:
                        _delta = d['shares_after'] - d['shares_before']
                        _sign = '+' if _delta >= 0 else ''
                        _diff_lines.append(
                            f"📊 **{d['name']}** {d['shares_before']:.2f} → {d['shares_after']:.2f}份 "
                            f"（**{_sign}{_delta:.2f}份**，NCF {'+' if d['ncf_delta']>=0 else ''}{d['ncf_delta']:,.0f}）"
                        )
                st.info("**本次应用变更：**\n\n" + "\n\n".join(_diff_lines))
            with _diff_close:
                if st.button("✕", key="close_apply_diff", help="关闭"):
                    del st.session_state['_apply_diff']
                    st.rerun()

        edited_df = st.data_editor(
            st.session_state['update_template'],
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            column_config={
                "Asset_Class": st.column_config.SelectboxColumn(
                    "Asset_Class",
                    options=sorted(VALID_ASSET_CLASSES),
                    required=True,
                ),
                "Platform": st.column_config.TextColumn("Platform", required=True),
                "Name": st.column_config.TextColumn("Name", required=True),
                "Code": st.column_config.TextColumn("Code", default=""),
                "Currency": st.column_config.SelectboxColumn(
                    "Currency",
                    options=["CNY", "HKD", "USD", "EUR"],
                    required=True,
                ),
                "Exchange_Rate": st.column_config.NumberColumn(
                    "Exchange_Rate", min_value=0.0001, default=1.0,
                    help="Currency to CNY (e.g. EUR→CNY ≈ 7.92)",
                ),
                "Shares": st.column_config.NumberColumn("Shares", min_value=0.0),
                "Current_Price": st.column_config.NumberColumn("Current_Price", min_value=0.0),
                "Total_Value": st.column_config.NumberColumn("Total_Value", min_value=0.0),
                "Net_Cash_Flow": st.column_config.NumberColumn("Net_Cash_Flow", default=0.0),
            },
            column_order=[
                "Asset_Class", "Platform", "Name", "Code", "Currency", "Exchange_Rate",
                "Shares", "Current_Price", "Total_Value", "Net_Cash_Flow",
            ],
            key="weekly_editor",
        )

        # ─── 重算市值（在 data_editor 之后，读 edited_df）───
        if st.button("🔄 重算市值 (Shares × Price × Rate)", type="secondary",
                     help="对所有非 Cash 行重算 Total_Value = Shares × Current_Price × Exchange_Rate，Shares=0 时市值归零。"):
            recalc = edited_df.copy()
            mask = (recalc['Asset_Class'] != 'Cash')
            recalc.loc[mask, 'Total_Value'] = (
                pd.to_numeric(recalc.loc[mask, 'Shares'], errors='coerce').fillna(0) *
                pd.to_numeric(recalc.loc[mask, 'Current_Price'], errors='coerce').fillna(0) *
                pd.to_numeric(recalc.loc[mask, 'Exchange_Rate'], errors='coerce').fillna(1.0)
            ).round(2)
            updated_count = mask.sum()
            st.session_state['update_template'] = recalc
            st.success(f"已重算 {updated_count} 行市值")
            st.rerun()


        # ─── 工具栏：重置 / 汇率 / 净值刷新 ───
        btn_col1, btn_col2 = st.columns(2)
        with btn_col1:
            if st.button("重置为上周模板", type="secondary"):
                latest_rows = raw_df[raw_df['Date'] == last_snapshot_date].copy()
                template = latest_rows.drop(columns=['Date']).reset_index(drop=True)
                template['Net_Cash_Flow'] = 0.0
                st.session_state['update_template'] = template
                st.rerun()
        with btn_col2:
            if st.button("刷新汇率", type="secondary", help="从 frankfurter.app 获取最新汇率"):
                updated = 0
                errors_fx = []
                template = st.session_state['update_template']
                for i, row in template.iterrows():
                    currency = row.get('Currency', 'CNY')
                    if currency and currency != 'CNY':
                        try:
                            rate = get_exchange_rate(currency, 'CNY')
                            template.at[i, 'Exchange_Rate'] = round(rate, 4)
                            updated += 1
                        except Exception as e:
                            errors_fx.append(f"{row.get('Name', '?')} ({currency}): {e}")
                st.session_state['update_template'] = template
                if updated > 0:
                    st.success(f"已更新 {updated} 个汇率")
                if errors_fx:
                    for err in errors_fx:
                        st.warning(f"汇率获取失败: {err}")
                if updated > 0:
                    st.rerun()

        # ─── 刷新净值 ───
        _rf_col1, _rf_col2, _rf_col3 = st.columns([1, 1, 4])
        with _rf_col1:
            if st.button("🔄 刷新净值", key="refresh_prices", help="整轮最多等待约20秒，成功项填入编辑区，失败项与固定收益可手动填写"):
                st.session_state['_refresh_prices'] = True
                st.rerun()
        with _rf_col2:
            if st.button("⚙ 价格来源", key="price_source_btn", help="配置哪些标的走 yfinance 而非天天基金"):
                st.session_state['_show_price_source'] = not st.session_state.get('_show_price_source', False)

        if st.session_state.get('_show_price_source'):
            with st.container(border=True):
                st.caption("**价格来源配置**：添加映射后，对应标的刷新净值时走 yfinance；未添加的6位数字基金走天天基金。「展示基本面」勾选后在 Market Tab 个股基本面面板展示。")
                from fundamentals import load_yf_symbols, add_yf_symbol, remove_yf_symbol, get_yf_symbol, get_show_fundamentals, update_show_fundamentals
                _ps_map = load_yf_symbols(os.path.dirname(csv_path))
                _ps_entries = {k: v for k, v in _ps_map.items() if not k.startswith('_')}
                if _ps_entries:
                    for _ps_code, _ps_entry in _ps_entries.items():
                        _ps_sym  = get_yf_symbol(_ps_map, _ps_code)
                        _ps_show = get_show_fundamentals(_ps_map, _ps_code)
                        _pc1, _pc2, _pc3, _pc4 = st.columns([2, 2, 2, 1])
                        with _pc1: st.code(_ps_code)
                        with _pc2: st.code(_ps_sym)
                        with _pc3:
                            _ns = st.checkbox('展示基本面', value=_ps_show, key=f'ps_show_{_ps_code}')
                            if _ns != _ps_show:
                                update_show_fundamentals(os.path.dirname(csv_path), _ps_code, _ns)
                                st.rerun()
                        with _pc4:
                            if st.button('🗑️', key=f'ps_del_{_ps_code}'):
                                remove_yf_symbol(os.path.dirname(csv_path), _ps_code)
                                st.rerun()
                _pa1, _pa2, _pa3, _pa4 = st.columns([2, 2, 2, 1])
                with _pa1: _ps_new_code = st.text_input('Code', key='ps_new_code', placeholder='如 512890')
                with _pa2: _ps_new_sym  = st.text_input('YF Symbol', key='ps_new_sym', placeholder='如 512890.SS')
                with _pa3: _ps_new_show = st.checkbox('展示基本面', value=False, key='ps_new_show')
                with _pa4:
                    st.markdown('<div style="margin-top:28px"></div>', unsafe_allow_html=True)
                    if st.button('➕', key='ps_add'):
                        if _ps_new_code.strip() and _ps_new_sym.strip():
                            add_yf_symbol(os.path.dirname(csv_path), _ps_new_code.strip(),
                                          _ps_new_sym.strip(), show_fundamentals=_ps_new_show)
                            st.rerun()

        if st.session_state.pop('_refresh_prices', False):
            from price_fetcher import fetch_latest_prices
            from time import monotonic
            _refresh_started = monotonic()
            with st.spinner("拉取最新净值..."):
                _price_results = fetch_latest_prices(raw_df, os.path.dirname(csv_path))
            _refresh_elapsed = monotonic() - _refresh_started
            # 写入 session_state 的编辑模板
            _template = st.session_state['update_template'].copy()
            _ok, _manual, _err = 0, 0, 0
            import math as _math
            for i, row in _template.iterrows():
                code = str(row.get('Code', ''))
                res = _price_results.get(code)
                if res is None:
                    continue
                _price_ok = (res['status'] == 'ok'
                             and res['price'] is not None
                             and _math.isfinite(float(res['price'])) and float(res['price']) > 0)
                if _price_ok:
                    _template.at[i, 'Current_Price'] = res['price']
                    # 港股等带外币的资产：同步更新 Currency / Exchange_Rate
                    if res.get('currency') and res.get('fx_rate'):
                        _template.at[i, 'Currency'] = res['currency']
                        _template.at[i, 'Exchange_Rate'] = res['fx_rate']
                    _ok += 1
                elif res['status'] == 'ok':
                    # status=ok 但 price 是 NaN，归入 error 方便重试
                    _price_results[code]['status'] = 'error'
                    _price_results[code]['msg'] = f"返回 NaN（{res.get('msg', '')}）"
                    _err += 1
                elif res['status'] == 'manual':
                    _manual += 1
                else:
                    _err += 1
            from price_fetcher import stamp_quote_dates
            _template = stamp_quote_dates(_template, _price_results)
            st.session_state['update_template'] = _template
            st.session_state['_refresh_summary'] = {'ok': _ok, 'manual': _manual, 'err': _err,
                'results': _price_results, 'elapsed': _refresh_elapsed}
            st.rerun()

        # 单标的重试逻辑已移除，失败直接手动输入

        if '_refresh_summary' in st.session_state:
            _s = st.session_state['_refresh_summary']  # 不再 pop，持久显示
            _ok, _manual, _err = _s['ok'], _s['manual'], _s['err']
            _summary_col, _close_col = st.columns([10, 1])
            with _summary_col:
                if _err > 0:
                    st.warning(f"已刷新 {_ok} 个  |  ⚠️ {_manual} 个需手动  |  ❌ {_err} 个失败")
                else:
                    st.success(f"已刷新 {_ok} 个标的  |  {_manual} 个需手动确认")
                if 'elapsed' in _s:
                    st.caption(f"本轮用时 {_s['elapsed']:.1f} 秒；失败项保留原值，请手动填写并确认报价日期。")
            with _close_col:
                if st.button("✕", key="close_refresh_summary", help="关闭"):
                    del st.session_state['_refresh_summary']
                    st.rerun()

            # 构建 code → name 查询表
            _tmpl_now = st.session_state.get('update_template', pd.DataFrame())
            _code2name = {str(r.get('Code','')): str(r.get('Name','')) for _, r in _tmpl_now.iterrows()}

            with st.expander("刷新详情", expanded=(_err > 0 or _manual > 0)):
                for code, res in _s['results'].items():
                    _name = _code2name.get(code, '')
                    _label = f"`{code}`" + (f" {_name}" if _name and _name != code else '')
                    if res['status'] == 'ok' and res.get('msg') != '手动输入':
                        st.markdown(f"✅ {_label} — {res['price']:.4f}（{res['msg']}，{res.get('date','')}）")
                    else:
                        # manual / error / 手动已确认 — 统一显示手动输入框（可随时修改）
                        _is_confirmed = res.get('msg') == '手动输入'
                        _current_price = float(res['price']) if _is_confirmed and res.get('price') else 0.0
                        if res['status'] == 'manual':
                            _icon = '⚠️'
                            _hint = res['msg']
                        elif _is_confirmed:
                            _icon = '✏️'
                            _hint = f"已手动输入 {_current_price:.4f}，可修改"
                        else:
                            _icon = '❌'
                            _hint = res['msg']
                        _p_col1, _p_col2, _p_col3 = st.columns([5, 2, 1])
                        _p_col1.markdown(f"{_icon} {_label} — {_hint}")
                        _input_val = _p_col2.number_input(
                            "手动净值", min_value=0.0,
                            value=_current_price,
                            label_visibility="collapsed",
                            key=f"manual_price_{code}",
                        )
                        if _p_col3.button("确认", key=f"manual_confirm_{code}") and _input_val > 0:
                            _tmpl = st.session_state['update_template'].copy()
                            for _i, _row in _tmpl.iterrows():
                                if str(_row.get('Code', '')) == code:
                                    _tmpl.at[_i, 'Current_Price'] = _input_val
                            st.session_state['update_template'] = _tmpl
                            _prev_status = res['status']
                            st.session_state['_refresh_summary']['results'][code] = {
                                'status': 'ok', 'price': _input_val,
                                'msg': '手动输入', 'date': ''}
                            if _prev_status == 'manual':
                                st.session_state['_refresh_summary']['manual'] = max(0, _manual - 1)
                                st.session_state['_refresh_summary']['ok'] += 1
                            elif _prev_status == 'error':
                                st.session_state['_refresh_summary']['err'] = max(0, _err - 1)
                                st.session_state['_refresh_summary']['ok'] += 1
                            # 已确认再次修改：ok 计数不变，直接更新价格
                            st.rerun()
        # ─── Validation ───

        def validate_snapshot(df, prev_df, new_date_str, last_date_str):
            """Validate the new weekly snapshot. Returns (errors, warnings)."""
            errors = []
            warnings = []

            # Date check
            if new_date_str <= last_date_str:
                errors.append(f"新日期 ({new_date_str}) 必须晚于上次快照 ({last_date_str})")

            # Empty check
            if len(df) == 0:
                errors.append("持仓表为空，至少需要一条记录")
                return errors, warnings

            # Required fields
            for i, row in df.iterrows():
                if pd.isna(row.get('Asset_Class')) or str(row.get('Asset_Class', '')).strip() == '':
                    errors.append(f"第 {i+1} 行: Asset_Class 不能为空")
                elif row['Asset_Class'] not in VALID_ASSET_CLASSES:
                    errors.append(f"第 {i+1} 行: 无效的 Asset_Class '{row['Asset_Class']}'")
                if pd.isna(row.get('Name')) or str(row.get('Name', '')).strip() == '':
                    errors.append(f"第 {i+1} 行: Name 不能为空")
                if pd.isna(row.get('Platform')) or str(row.get('Platform', '')).strip() == '':
                    errors.append(f"第 {i+1} 行: Platform 不能为空")

            # Numeric checks
            for i, row in df.iterrows():
                tv = row.get('Total_Value', 0)
                if pd.isna(tv) or tv < 0:
                    errors.append(f"第 {i+1} 行 ({row.get('Name', '?')}): Total_Value 不能为负或空")
                shares = row.get('Shares', 0)
                if pd.isna(shares) or shares < 0:
                    errors.append(f"第 {i+1} 行 ({row.get('Name', '?')}): Shares 不能为负或空")
                price = row.get('Current_Price', 0)
                if pd.isna(price) or price < 0:
                    errors.append(f"第 {i+1} 行 ({row.get('Name', '?')}): Current_Price 不能为负或空")

            # Holdings count change
            prev_count = len(prev_df[prev_df['Date'] == last_date_str])
            if len(df) != prev_count:
                warnings.append(f"持仓数变化: 上周 {prev_count} 条 -> 本周 {len(df)} 条，请确认是否有新增/删除")

            # NCF 异常检查：只在 NCF 远超市值时警告（新语义下每行都可以有 NCF）
            for i, row in df.iterrows():
                ncf = abs(float(row.get('Net_Cash_Flow', 0) or 0))
                tv  = float(row.get('Total_Value', 0) or 0)
                if ncf > 0 and tv > 0 and ncf > tv * 2:
                    warnings.append(
                        f"{row.get('Name','?')}: Net_Cash_Flow ¥{ncf:+,.0f} 远超市值 ¥{tv:,.0f}，请核实"
                    )

            # 本期现金流汇总（只统计 Cash 行，其他资产行 NCF 是内部调仓，不是外部入金）
            cash_ncf = df[df['Asset_Class'] == 'Cash']['Net_Cash_Flow'].fillna(0).sum()
            if cash_ncf != 0:
                warnings.append(f"本期外部净现金流（Cash 行）: ¥{cash_ncf:+,.2f}")

            # Large price swings
            prev_latest = prev_df[prev_df['Date'] == last_date_str]
            for i, row in df.iterrows():
                name     = row.get('Name', '')
                platform = row.get('Platform', '')
                code     = row.get('Code', '')
                # 用 (Platform, Name, Code) 精确匹配，避免同名不同标的误报
                mask = (
                    (prev_latest['Name'] == name) &
                    (prev_latest['Platform'] == platform) &
                    (prev_latest['Code'].fillna('') == (code or ''))
                )
                prev_row = prev_latest[mask]
                if len(prev_row) > 0:
                    old_tv = prev_row.iloc[0]['Total_Value']
                    new_tv = row.get('Total_Value', 0)
                    if old_tv > 0 and not pd.isna(new_tv) and new_tv > 0:
                        pct_change = abs(new_tv - old_tv) / old_tv
                        if pct_change > 0.2:
                            warnings.append(f"{name}: 市值变化 {pct_change*100:.1f}%，请核实")

            # Total_Value vs Shares * Current_Price * Exchange_Rate mismatch
            for i, row in df.iterrows():
                shares = row.get('Shares', 0) or 0
                price = row.get('Current_Price', 0) or 0
                exchange_rate = row.get('Exchange_Rate', 1.0) or 1.0
                tv = row.get('Total_Value', 0) or 0
                expected = shares * price * exchange_rate
                if expected > 0 and tv > 0 and abs(tv - expected) / expected > 0.05:
                    warnings.append(f"{row.get('Name', '?')}: Total_Value({tv:.2f}) != Shares*Price*ExRate({expected:.2f})")

            return errors, warnings

        st.divider()

        # Run validation
        errors, warnings = validate_snapshot(edited_df, raw_df, new_date_str, last_snapshot_date)

        # Display validation results
        if errors:
            for e in errors:
                st.error(e)
        if warnings:
            for w in warnings:
                st.warning(w)
        if not errors and not warnings:
            st.success("数据校验通过")
        elif not errors:
            st.info("有警告信息，但不影响保存")

        # ─── Preview ───
        with st.expander("预览将追加的数据", expanded=False):
            preview_df = edited_df.copy()
            preview_df.insert(0, 'Date', new_date_str)
            st.dataframe(preview_df, use_container_width=True, hide_index=True)
            st.caption(f"共 {len(preview_df)} 行 | 总市值: ¥{preview_df['Total_Value'].sum():,.2f}")

        # ─── Transaction Review ───
        _pending_tx = st.session_state.get('pending_transactions', [])
        if _pending_tx:
            with st.expander(f"📋 待写入交易记录（{len(_pending_tx)} 条，保存快照时一并落盘）", expanded=True):
                st.dataframe(pd.DataFrame(_pending_tx), use_container_width=True, hide_index=True)
                if st.button("🗑️ 清空待写入记录", type="secondary", key="clear_pending_tx"):
                    st.session_state['pending_transactions'] = []
                    st.rerun()
        else:
            st.caption("本次无交易记录待写入")

        # ─── Save ───
        st.divider()

        if errors:
            st.button("保存到 CSV", disabled=True, help="请先修正错误")
        else:
            confirm = st.checkbox("我已确认数据无误")
            if st.button("保存到 CSV", type="primary", disabled=not confirm):
                # Build the final rows
                save_df = edited_df.copy()
                save_df.insert(0, 'Date', new_date_str)
                save_df['Quote_Metadata_Version'] = 1
                save_df['Code'] = save_df['Code'].fillna('').astype(str)
                save_df['Exchange_Rate'] = save_df['Exchange_Rate'].fillna(1.0)
                save_df['Net_Cash_Flow'] = save_df['Net_Cash_Flow'].fillna(0.0)

                # Read fresh CSV and append
                existing_df = pd.read_csv(csv_path, dtype={'Code': str})
                combined_df = pd.concat([existing_df, save_df], ignore_index=True)

                # Atomic write with file lock
                _atomic_write_csv(combined_df, csv_path)

                # ─── 写入 transaction.csv ───
                _pending_tx = st.session_state.get('pending_transactions', [])
                if _pending_tx:
                    tx_df = pd.DataFrame(_pending_tx)
                    tx_path = csv_path.replace('portfolio.csv', 'transaction.csv')
                    if os.path.exists(tx_path):
                        existing_tx = pd.read_csv(tx_path)
                        if 'Price_Currency' not in existing_tx.columns:
                            existing_tx['Price_Currency'] = ''
                            cols = list(existing_tx.columns)
                            cols.remove('Price_Currency')
                            insert_at = cols.index('Price') + 1 if 'Price' in cols else len(cols)
                            cols.insert(insert_at, 'Price_Currency')
                            existing_tx = existing_tx[cols]
                        tx_df = pd.concat([existing_tx, tx_df], ignore_index=True)
                    tx_df.to_csv(tx_path, index=False)
                    st.session_state['pending_transactions'] = []

                st.success(f"已保存 {len(save_df)} 条记录 (日期: {new_date_str}) 到 {os.path.basename(csv_path)}")
                st.balloons()

                # Only publish the minimal local replica; GitHub publication follows
                # the knowledge-base commit workflow and never uploads the ledger.
                try:
                    from push_manifest import export_manifest
                    _push_export = export_manifest(os.path.dirname(csv_path))
                    st.info('📋 每日推送清单已更新；在侧边栏点击「发布到GitHub」后，GCP下次同步采用新版。')
                except Exception:
                    st.warning('持仓已保存；每日推送清单生成失败，GCP继续使用上次发布版本。')

                # ─── 自动生成 MD 周报 ───
                try:
                    from weekly_report import generate_weekly_report
                    _report_path = generate_weekly_report(
                        data_dir=os.path.dirname(csv_path),
                        this_week=new_date_str,
                    )
                    st.info(f"📝 周报已生成：{os.path.basename(_report_path)}")
                except Exception as _rpt_err:
                    st.warning(f"周报生成失败（不影响数据）：{_rpt_err}")

                # ─── 滚动更新历史成本均价 ───
                try:
                    from historical_cost import roll_historical_cost
                    _updated_df = pd.read_csv(csv_path)
                    _updated_df['Date'] = pd.to_datetime(_updated_df['Date']).dt.strftime('%Y-%m-%d')
                    roll_historical_cost(os.path.dirname(csv_path), _updated_df)
                except Exception:
                    pass  # 静默失败，不影响主流程

                # ─── 同步到 Obsidian vault ───
                try:
                    from obsidian_sync import sync_to_obsidian
                    # 重新加载最新数据（刚保存的快照已写入 csv）
                    _sync_df = pd.read_csv(csv_path)
                    from nav_engine import (
                        compute_fund_nav, compute_allocation, compute_cost_basis, compute_xirr
                    )
                    _sync_nav = compute_fund_nav(_sync_df)
                    _sync_alloc = compute_allocation(_sync_df)
                    _sync_cost = compute_cost_basis(_sync_df)
                    _sync_xirr = compute_xirr(_sync_df)

                    # 最大回撤
                    _sync_mdd = None
                    if _sync_nav is not None and len(_sync_nav) > 1:
                        _navs = _sync_nav['NAV'].astype(float)
                        _peak = _navs.cummax()
                        _sync_mdd = float(((_navs - _peak) / _peak).min())

                    # 儿子基金（可选）
                    _son_df = _son_nav_s = _son_cost_s = _son_xirr_s = None
                    _son_csv = os.path.join(
                        os.environ.get('FAMILYFUND_SON_DATA',
                                       os.path.join(os.path.dirname(csv_path), 'son')),
                        'portfolio.csv'
                    )
                    if os.path.exists(_son_csv):
                        try:
                            from nav_engine import compute_fund_nav as _cfn
                            _son_df = load_portfolio(_son_csv)
                            _son_nav_s = _cfn(_son_df)
                            _son_cost_s = compute_cost_basis(_son_df)
                            _son_xirr_s = compute_xirr(_son_df)
                        except Exception:
                            pass

                    # class_nav、sharpe、calmar、total_invested
                    from nav_engine import compute_class_nav, compute_sharpe, compute_calmar
                    _sync_class_nav = compute_class_nav(_sync_df)
                    _sync_sharpe = compute_sharpe(_sync_nav) if _sync_nav is not None else None
                    _sync_calmar = compute_calmar(_sync_nav) if _sync_nav is not None else None
                    _first_date = _sync_df['Date'].min()
                    _sync_invested = float(
                        _sync_df[_sync_df['Date'] == _first_date]['Total_Value'].sum()
                    )
                    _sync_inflows = float(
                        _sync_df[
                            (_sync_df['Date'] > _first_date) &
                            (_sync_df['Asset_Class'].isin(['Cash', 'Company_Stock'])) &
                            (_sync_df['Net_Cash_Flow'] > 0)
                        ]['Net_Cash_Flow'].sum()
                    )
                    _sync_total_invested = _sync_invested + _sync_inflows

                    _obs_result = sync_to_obsidian(
                        date_str=new_date_str,
                        data_dir=os.path.dirname(csv_path),
                        fund_nav_df=_sync_nav,
                        allocation_df=_sync_alloc,
                        cost_basis_df=_sync_cost,
                        xirr=_sync_xirr,
                        max_drawdown=_sync_mdd,
                        raw_df=_sync_df,
                        class_nav_dict=_sync_class_nav,
                        sharpe=_sync_sharpe,
                        calmar=_sync_calmar,
                        total_invested=_sync_total_invested,
                        son_nav_df=_son_nav_s,
                        son_cost_df=_son_cost_s,
                        son_xirr=_son_xirr_s,
                        son_raw_df=_son_df,
                    )
                    if _obs_result['ok']:
                        st.info(f"📱 Obsidian 已同步：{_obs_result['files_written']} 个文件")
                    else:
                        st.warning(f"Obsidian 同步失败（不影响数据）：{_obs_result['error']}")
                except Exception as _obs_err:
                    st.warning(f"Obsidian 同步失败（不影响数据）：{_obs_err}")

                # 检测新建仓标的是否有研报，暂存到 session_state，等用户确认后再 rerun
                _new_entries = [
                    e for e in st.session_state.get('rebalance_entries', [])
                    if e.get('is_new') and e.get('new_asset', {}).get('Code')
                ]
                _pending_sync = []
                if _new_entries:
                    from research_library import find_folder_by_code, get_reports_dir as _get_rpt_dir
                    _rpt_dir = _get_rpt_dir(os.path.dirname(csv_path))
                    for _e in _new_entries:
                        _code = _e['new_asset']['Code']
                        _folder = find_folder_by_code(_rpt_dir, _code)
                        if _folder:
                            _pending_sync.append({'folder': _folder, 'code': _code})

                # Clear cache and refresh
                st.cache_data.clear()
                del st.session_state['update_template']
                if _pending_sync:
                    st.session_state['wu_pending_sync'] = _pending_sync
                else:
                    st.rerun()

        # ─── Research Tab 同步提示（保存后弹出）───
        if st.session_state.get('wu_pending_sync'):
            _pending = st.session_state['wu_pending_sync']
            _folders_str = '、'.join(p['folder'] for p in _pending)
            st.info(f"检测到新建仓标的已有研报：{_folders_str}")
            _col_sync, _col_skip = st.columns(2)
            if _col_sync.button("一键同步 Research Tab", key='wu_sync_research', type='primary'):
                from research_library import sync_new_holding, get_reports_dir as _get_rpt_dir2
                _rpt_dir2 = _get_rpt_dir2(os.path.dirname(csv_path))
                for _p in _pending:
                    sync_new_holding(_rpt_dir2, _p['folder'], portfolio_codes=[_p['code']])
                del st.session_state['wu_pending_sync']
                st.success("Research Tab 已同步，点 🔄 刷新研报库即可看到变化")
                st.rerun()
            if _col_skip.button("跳过", key='wu_sync_skip'):
                del st.session_state['wu_pending_sync']
                st.rerun()


        st.divider()
        st.header("历史快照管理")

        st.header("历史快照管理")

        all_dates = sorted(raw_df['Date'].unique(), reverse=True)

        if len(all_dates) == 0:
            st.info("暂无历史数据")
        else:
            selected_date = st.selectbox("选择快照日期", options=all_dates, key="history_date")

            snapshot_rows = raw_df[raw_df['Date'] == selected_date].copy()
            st.markdown(f"**{selected_date}** — {len(snapshot_rows)} 条持仓 | 总市值: ¥{snapshot_rows['Total_Value'].sum():,.2f}")

            st.divider()

            # ─── Edit snapshot ───
            st.subheader("编辑快照")

            edit_key = f"history_editor_{selected_date}"
            edit_template = snapshot_rows.drop(columns=['Date']).reset_index(drop=True)

            edited_history = st.data_editor(
                edit_template,
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Asset_Class": st.column_config.SelectboxColumn(
                        "Asset_Class",
                        options=sorted(VALID_ASSET_CLASSES),
                        required=True,
                    ),
                    "Platform": st.column_config.TextColumn("Platform", required=True),
                    "Name": st.column_config.TextColumn("Name", required=True),
                    "Code": st.column_config.TextColumn("Code", default=""),
                    "Currency": st.column_config.SelectboxColumn(
                        "Currency",
                        options=["CNY", "HKD", "USD", "EUR"],
                        required=True,
                    ),
                    "Exchange_Rate": st.column_config.NumberColumn(
                        "Exchange_Rate", min_value=0.0001, default=1.0,
                    ),
                    "Shares": st.column_config.NumberColumn("Shares", min_value=0.0),
                    "Current_Price": st.column_config.NumberColumn("Current_Price", min_value=0.0),
                    "Total_Value": st.column_config.NumberColumn("Total_Value", min_value=0.0),
                    "Net_Cash_Flow": st.column_config.NumberColumn("Net_Cash_Flow"),
                },
                column_order=[
                    "Asset_Class", "Platform", "Name", "Code", "Currency", "Exchange_Rate",
                    "Shares", "Current_Price", "Total_Value", "Net_Cash_Flow",
                ],
                key=edit_key,
            )

            save_col, delete_col = st.columns(2)

            with save_col:
                if st.button("保存修改", type="primary", key="save_history"):
                    update_snapshot(csv_path, selected_date, edited_history)
                    st.success(f"已更新 {selected_date} 的快照")
                    st.cache_data.clear()
                    if 'update_template' in st.session_state:
                        del st.session_state['update_template']
                    st.rerun()

            with delete_col:
                if len(all_dates) <= 1:
                    st.button("删除此快照", disabled=True, help="不能删除唯一的快照", key="delete_history")
                else:
                    confirm_delete = st.checkbox("确认删除", key="confirm_delete_history")
                    if st.button("删除此快照", type="secondary", disabled=not confirm_delete, key="delete_history"):
                        delete_snapshot(csv_path, selected_date)
                        st.success(f"已删除 {selected_date} 的快照")
                        st.cache_data.clear()
                        if 'update_template' in st.session_state:
                            del st.session_state['update_template']
                        st.rerun()

# Tab 3: SAP
# ═══════════════════════════════════════════════════════════

if tab_sap.open:
    with tab_sap:

        st.header("SAP 公司股票")

        own_df = load_own_sap(OWN_SAP_CSV) if os.path.exists(OWN_SAP_CSV) else None
        move_df = load_move_sap(MOVE_SAP_CSV) if os.path.exists(MOVE_SAP_CSV) else None

        if own_df is None and move_df is None:
            st.info("未找到 SAP 股票数据。请先运行 `python src/import_sap_xlsx.py CurrentAsset.xlsx data/` 导入数据。")
        else:

            # ─── Section 1: Summary KPIs ───

            st.subheader("持仓概览")

            # Handle refresh: try Yahoo Finance for price, frankfurter for FX
            if st.session_state.get('_sap_do_refresh'):
                st.session_state['_sap_do_refresh'] = False
                refresh_errors = []
                try:
                    price = get_stock_price("SAP.DE")
                    if price:
                        st.session_state['sap_current_price'] = round(price, 2)
                except Exception:
                    refresh_errors.append("stock price (VPN required)")
                try:
                    rate = get_exchange_rate('EUR', 'CNY')
                    if rate:
                        st.session_state['sap_fx_rate'] = round(rate, 4)
                except Exception:
                    refresh_errors.append("FX rate")
                save_sap_price_cache(
                    st.session_state.get('sap_current_price', 170.0),
                    st.session_state.get('sap_fx_rate', 8.0),
                )
                if refresh_errors:
                    st.session_state['_sap_refresh_errors'] = refresh_errors

            # Show refresh errors from previous cycle
            errs = st.session_state.pop('_sap_refresh_errors', None)
            if errs:
                st.warning(f"Failed to fetch: {', '.join(errs)}. Using cached/manual values.")

            # User-input price & FX
            price_col, fx_col, refresh_col = st.columns([2, 2, 1])
            with price_col:
                sap_price_eur = st.number_input(
                    "SAP Price (EUR)",
                    value=float(st.session_state.get('sap_current_price', 170.0)),
                    min_value=0.01,
                    format="%.2f",
                    key="sap_current_price")
            with fx_col:
                sap_fx_rate = st.number_input(
                    "EUR/CNY Rate",
                    value=float(st.session_state.get('sap_fx_rate', 8.0)),
                    min_value=0.01,
                    format="%.4f",
                    key="sap_fx_rate")
            with refresh_col:
                st.markdown("<br>", unsafe_allow_html=True)
                if st.button("Refresh", key="sap_refresh"):
                    st.session_state['_sap_do_refresh'] = True
                    st.rerun()

            # Persist any change (manual or refreshed) to iCloud-synced cache
            save_sap_price_cache(sap_price_eur, sap_fx_rate)

            cache = load_sap_price_cache()
            if cache and cache.get('updated'):
                st.caption(f"Last updated: {cache['updated']}")

            kpi_cols = st.columns(3)

            if own_df is not None:
                own_sum = own_sap_summary(own_df, fx_rate=sap_fx_rate)
                own_value = own_sum['total_shares'] * sap_price_eur * sap_fx_rate
                own_pl = own_value - own_sum['total_cost']
                own_pl_pct = own_pl / own_sum['total_cost'] * 100 if own_sum['total_cost'] > 0 else None
                with kpi_cols[0]:
                    st.markdown("**Own SAP (ESPP)**")
                    st.metric("持股", f"{own_sum['total_shares']:.2f} 股")
                    st.metric("成本", f"¥{own_sum['total_cost']:,.2f}")
                    st.metric("市值", f"¥{own_value:,.2f}")
                    st.metric("盈亏", f"¥{own_pl:+,.2f}")
                    if own_pl_pct is not None:
                        st.metric("盈亏%", f"{own_pl_pct:+.2f}%")
                    if own_sum['break_even_eur']:
                        st.caption(f"盈亏平衡价: {own_sum['break_even_eur']:.2f} EUR")

            if move_df is not None:
                move_sum = move_sap_summary(move_df, fx_rate=sap_fx_rate)
                move_value = move_sum['total_shares'] * sap_price_eur * sap_fx_rate
                move_pl = move_value - move_sum['total_cost']
                move_pl_pct = move_pl / move_sum['total_cost'] * 100 if move_sum['total_cost'] > 0 else None
                with kpi_cols[1]:
                    st.markdown("**Move SAP (RSU)**")
                    st.metric("持股", f"{move_sum['total_shares']:.2f} 股")
                    st.metric("成本", f"¥{move_sum['total_cost']:,.2f}")
                    st.metric("市值", f"¥{move_value:,.2f}")
                    st.metric("盈亏", f"¥{move_pl:+,.2f}")
                    if move_pl_pct is not None:
                        st.metric("盈亏%", f"{move_pl_pct:+.2f}%")
                    if move_sum['break_even_eur']:
                        st.caption(f"盈亏平衡价: {move_sum['break_even_eur']:.2f} EUR")

            with kpi_cols[2]:
                combined_shares = (own_sum['total_shares'] if own_df is not None else 0) + \
                                  (move_sum['total_shares'] if move_df is not None else 0)
                combined_cost = (own_sum['total_cost'] if own_df is not None else 0) + \
                                (move_sum['total_cost'] if move_df is not None else 0)
                combined_value = combined_shares * sap_price_eur * sap_fx_rate
                combined_pl = combined_value - combined_cost
                combined_pl_pct = combined_pl / combined_cost * 100 if combined_cost > 0 else None
                st.markdown("**Combined**")
                st.metric("总持股", f"{combined_shares:.2f} 股")
                st.metric("总成本", f"¥{combined_cost:,.2f}")
                st.metric("总市值", f"¥{combined_value:,.2f}")
                st.metric("总盈亏", f"¥{combined_pl:+,.2f}")
                if combined_pl_pct is not None:
                    st.metric("总盈亏%", f"{combined_pl_pct:+.2f}%")
                st.caption(f"当前股价: {sap_price_eur:.2f} EUR")
                if combined_shares > 0 and combined_cost > 0 and sap_fx_rate > 0:
                    combined_break_even = combined_cost / combined_shares / sap_fx_rate
                    st.caption(f"盈亏平衡价: {combined_break_even:.2f} EUR")

            st.divider()

            # ─── Section 2: Transaction History ───

            st.subheader("交易记录")

            history_program = st.selectbox("选择计划", ["Own SAP", "Move SAP"], key="sap_history_select")

            if history_program == "Own SAP" and own_df is not None:
                st.dataframe(
                    own_df.sort_values('Date', ascending=False),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Price_EUR": st.column_config.NumberColumn(format="%.4f"),
                        "Quantity": st.column_config.NumberColumn(format="%.4f"),
                        "Discount_Ratio": st.column_config.NumberColumn(format="%.2f"),
                        "CNY": st.column_config.NumberColumn(format="¥%.2f"),
                        "Cost_CNY": st.column_config.NumberColumn(format="¥%.2f"),
                    },
                )
                st.caption(f"共 {len(own_df)} 条记录")
            elif history_program == "Move SAP" and move_df is not None:
                st.dataframe(
                    move_df.sort_values('Date', ascending=False),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Price_EUR": st.column_config.NumberColumn(format="%.4f"),
                        "Quantity": st.column_config.NumberColumn(format="%.4f"),
                        "FX_Rate": st.column_config.NumberColumn(format="%.4f"),
                        "CNY": st.column_config.NumberColumn(format="¥%.2f"),
                    },
                )
                st.caption(f"共 {len(move_df)} 条记录")
            else:
                st.info("无数据")

            st.divider()

            # ─── Section 3: Add New Transaction ───

            st.subheader("新增交易")

            add_program = st.selectbox("选择计划", ["Own SAP", "Move SAP"], key="sap_add_select")

            # ── Own SAP Form ──
            if add_program == "Own SAP":

                own_col1, own_col2, own_col3 = st.columns(3)
                with own_col1:
                    own_date = st.date_input("交易日期", value=date.today(), key="own_sap_date")
                with own_col2:
                    own_price = st.number_input("Price (EUR)", value=170.0, min_value=0.01, format="%.5f", key="own_sap_price")
                with own_col3:
                    own_tax_rate = st.number_input("Tax Rate", value=0.25, min_value=0.0, max_value=1.0,
                                                   step=0.05, format="%.2f", key="own_sap_tax")

                # Dynamic rows
                if 'own_sap_rows' not in st.session_state:
                    st.session_state['own_sap_rows'] = [
                        {'type': 'Match', 'cny': 0.0, 'qty': 0.0},
                        {'type': 'Purchase', 'cny': 0.0, 'qty': 0.0},
                    ]

                rows_to_display = []
                for i, row_data in enumerate(st.session_state['own_sap_rows']):
                    c1, c2, c3, c4, c5 = st.columns([1.5, 1.5, 1.5, 1, 1.5])
                    with c1:
                        rtype = st.selectbox("Type", ["Match", "Purchase", "Dividend", "Sell"],
                                             index=["Match", "Purchase", "Dividend", "Sell"].index(row_data['type']),
                                             key=f"own_type_{i}")
                    with c2:
                        cny = st.number_input("CNY", value=row_data['cny'], format="%.2f", key=f"own_cny_{i}")
                    with c3:
                        qty = st.number_input("Quantity", value=row_data['qty'], format="%.6f", key=f"own_qty_{i}")

                    # Derive discount and cost
                    if rtype == 'Match':
                        discount = own_tax_rate
                    elif rtype == 'Purchase':
                        discount = 1.0 - own_tax_rate
                    else:
                        discount = 1.0
                    cost = round(cny * discount, 2)

                    with c4:
                        st.text_input("Discount", value=f"{discount:.2f}", disabled=True, key=f"own_disc_{i}")
                    with c5:
                        st.text_input("Cost CNY", value=f"{cost:.2f}", disabled=True, key=f"own_cost_{i}")

                    rows_to_display.append({
                        'type': rtype, 'cny': cny, 'qty': qty,
                        'discount': discount, 'cost': cost,
                    })

                # Update session state with current values
                st.session_state['own_sap_rows'] = [
                    {'type': r['type'], 'cny': r['cny'], 'qty': r['qty']} for r in rows_to_display
                ]

                btn_own_col1, btn_own_col2 = st.columns(2)
                with btn_own_col1:
                    if st.button("+ Add Row", key="own_add_row"):
                        st.session_state['own_sap_rows'].append({'type': 'Purchase', 'cny': 0.0, 'qty': 0.0})
                        st.rerun()
                with btn_own_col2:
                    if len(st.session_state['own_sap_rows']) > 1:
                        if st.button("- Remove Last", key="own_remove_row"):
                            st.session_state['own_sap_rows'].pop()
                            st.rerun()

                # Summary
                total_qty = sum(r['qty'] for r in rows_to_display)
                total_cost = sum(r['cost'] for r in rows_to_display)
                st.markdown(f"**Total: {total_qty:.4f} shares, Cost: ¥{total_cost:,.2f}**")

                # Save
                if st.button("Save to own_sap.csv", type="primary", key="own_sap_save"):
                    if total_qty == 0 and total_cost == 0:
                        st.error("No data to save")
                    else:
                        new_rows = []
                        date_str = own_date.strftime('%Y-%m-%d')
                        for r in rows_to_display:
                            if r['qty'] != 0 or r['cny'] != 0:
                                new_rows.append({
                                    'Date': date_str,
                                    'Activity': r['type'],
                                    'Price_EUR': round(own_price, 6),
                                    'Quantity': round(r['qty'], 6),
                                    'Discount_Ratio': round(r['discount'], 4),
                                    'CNY': round(r['cny'], 2),
                                    'Cost_CNY': round(r['cost'], 2),
                                })
                        new_df = pd.DataFrame(new_rows)
                        if os.path.exists(OWN_SAP_CSV):
                            existing = pd.read_csv(OWN_SAP_CSV)
                            combined = pd.concat([existing, new_df], ignore_index=True)
                        else:
                            combined = new_df
                        _atomic_write_csv(combined, OWN_SAP_CSV)
                        st.success(f"Saved {len(new_rows)} rows to own_sap.csv")
                        st.cache_data.clear()
                        st.session_state.pop('own_sap_rows', None)
                        st.rerun()

            # ── Move SAP Form ──
            else:

                # Handle FX refresh: must set session_state BEFORE widget renders
                if st.session_state.get('_move_fx_do_refresh'):
                    st.session_state['_move_fx_do_refresh'] = False
                    try:
                        rate = get_exchange_rate('EUR', 'CNY')
                        st.session_state['move_sap_fx'] = round(rate, 4)
                    except Exception as e:
                        st.error(f"FX fetch failed: {e}")

                move_activity = st.selectbox("Activity", ["Award", "Dividend"], key="move_sap_activity")

                move_col1, move_col2, move_col3 = st.columns(3)
                with move_col1:
                    move_date = st.date_input("交易日期", value=date.today(), key="move_sap_date")
                with move_col2:
                    move_price = st.number_input("Price (EUR)", value=170.0, min_value=0.01, format="%.2f", key="move_sap_price")
                with move_col3:
                    move_fx_col1, move_fx_col2 = st.columns([3, 1])
                    with move_fx_col1:
                        move_fx = st.number_input("EUR/CNY Rate", value=8.0, min_value=0.01,
                                                  format="%.4f", key="move_sap_fx")
                    with move_fx_col2:
                        st.markdown("<br>", unsafe_allow_html=True)
                        if st.button("Refresh", key="move_fx_refresh"):
                            st.session_state['_move_fx_do_refresh'] = True
                            st.rerun()

                # Dynamic rows
                if 'move_sap_rows' not in st.session_state:
                    st.session_state['move_sap_rows'] = [{'qty': 0.0}]

                move_rows = []
                if move_activity == 'Dividend':
                    # 分红：单行输入
                    mc1, mc2 = st.columns([2, 2])
                    with mc1:
                        mqty = st.number_input("Dividend Qty (shares)", value=st.session_state['move_sap_rows'][0]['qty'],
                                               format="%.6f", key="move_qty_0")
                    cny_val = round(move_price * mqty * move_fx, 2)
                    with mc2:
                        st.text_input("CNY", value=f"¥{cny_val:,.2f}", disabled=True, key="move_cny_0")
                    move_rows = [{'qty': mqty, 'cny': cny_val}]
                    st.session_state['move_sap_rows'] = [{'qty': mqty}]
                else:
                    # Award：多 tranche 布局
                    for i, row_data in enumerate(st.session_state['move_sap_rows']):
                        mc1, mc2 = st.columns([2, 2])
                        with mc1:
                            mqty = st.number_input(f"Tranche {i+1} Qty", value=row_data['qty'],
                                                   format="%.4f", key=f"move_qty_{i}")
                        cny_val = round(move_price * mqty * move_fx, 2)
                        with mc2:
                            st.text_input(f"CNY", value=f"¥{cny_val:,.2f}", disabled=True, key=f"move_cny_{i}")
                        move_rows.append({'qty': mqty, 'cny': cny_val})

                    st.session_state['move_sap_rows'] = [{'qty': r['qty']} for r in move_rows]

                    btn_move_col1, btn_move_col2 = st.columns(2)
                    with btn_move_col1:
                        if st.button("+ Add Row", key="move_add_row"):
                            st.session_state['move_sap_rows'].append({'qty': 0.0})
                            st.rerun()
                    with btn_move_col2:
                        if len(st.session_state['move_sap_rows']) > 1:
                            if st.button("- Remove Last", key="move_remove_row"):
                                st.session_state['move_sap_rows'].pop()
                                st.rerun()

                # Summary
                move_total_qty = sum(r['qty'] for r in move_rows)
                move_total_cny = sum(r['cny'] for r in move_rows)
                st.markdown(f"**Total: {move_total_qty:.4f} shares, CNY: ¥{move_total_cny:,.2f}**")

                # Save
                if st.button("Save to move_sap.csv", type="primary", key="move_sap_save"):
                    if move_total_qty == 0:
                        st.error("No data to save")
                    else:
                        new_rows = []
                        date_str = move_date.strftime('%Y-%m-%d')
                        for r in move_rows:
                            if r['qty'] != 0:
                                new_rows.append({
                                    'Date': date_str,
                                    'Activity': move_activity,
                                    'Price_EUR': round(move_price, 6),
                                    'Quantity': round(r['qty'], 6),
                                    'FX_Rate': round(move_fx, 4),
                                    'CNY': round(r['cny'], 2),
                                })
                        new_df = pd.DataFrame(new_rows)
                        if os.path.exists(MOVE_SAP_CSV):
                            existing = pd.read_csv(MOVE_SAP_CSV)
                            combined = pd.concat([existing, new_df], ignore_index=True)
                        else:
                            combined = new_df
                        _atomic_write_csv(combined, MOVE_SAP_CSV)
                        st.success(f"Saved {len(new_rows)} rows to move_sap.csv")
                        st.cache_data.clear()
                        st.session_state.pop('move_sap_rows', None)
                        st.rerun()

# ═══════════════════════════════════════════════════════════
# Tab 4: Market
# ═══════════════════════════════════════════════════════════

if tab_market.open:
    with tab_market:

        st.header("市场温度计")

        # ─── 顶部栏：最后更新 + 刷新按钮 ───

        top_col1, top_col2 = st.columns([5, 1])
        with top_col2:
            if st.button("🔄 刷新数据", key="market_refresh"):
                st.session_state['_market_force_refresh'] = True
                st.rerun()

        force = st.session_state.pop('_market_force_refresh', False)

        with st.spinner("加载市场数据..."):
            market_data = get_market_data(force_refresh=force)
        for _data_key, _widget_key in [('pe_sp500', 'pe_sp_override'), ('pe_ndx100', 'pe_ndx_override'),
                                       ('vix', 'vix_override'), ('vxn', 'vxn_override')]:
            if market_data.get('refresh_status', {}).get(_data_key) == 'updated':
                st.session_state.pop(_widget_key, None)

        meta = market_data.get('meta', {})

        # 仅比较日期，旧缓存中的 manual / 清除提示不属于时间。
        update_times = []
        for key, value in meta.items():
            if key.endswith('_updated') and isinstance(value, str):
                try:
                    update_times.append(date.fromisoformat(value).isoformat())
                except ValueError:
                    pass
        last_update  = max(update_times) if update_times else '未知'
        with top_col1:
            st.caption(f"最近记录日期: {last_update}　｜　各项行情日期与刷新结果见下方")

        _market_names = {key: cfg['name'] for key, cfg in TARGETS.items()}
        _market_names.update({
            'vix': 'VIX 标普波动率', 'vxn': 'VXN 纳指波动率', 'qvix': 'QVIX A股波动率',
            'pe_sp500': '标普500 PE', 'pe_ndx100': '纳指100 PE',
            'pe_csi300': '沪深300 PE', 'pe_csi_a500': '中证A500代理 PE',
            'treasury_10y': '美债10Y', 'cn_treasury_10y': '中国10Y国债', 'brent': 'Brent 原油',
        })
        _market_status = market_data.get('refresh_status', {})
        _failed = [_market_names[k] for k, v in _market_status.items() if v == 'fallback']
        _missing = [_market_names[k] for k, v in _market_status.items() if v == 'unavailable']
        _manual = [_market_names[k] for k in _market_names
                   if (market_data.get(k) or {}).get('manual_override') is not None]
        if _failed:
            st.warning('本次获取失败，保留上次记录：' + '、'.join(_failed))
        if _missing:
            st.warning('暂无有效数据：' + '、'.join(_missing))
        if _manual:
            st.info('当前手动值：' + '、'.join(_manual) + '。刷新会尝试获取自动值，按记录时间采用较新的值；失败时保留原值。')
        if force and not _failed and not _missing:
            st.success('市场数据刷新完成')
        with st.expander('各项数据状态与时间', expanded=False):
            _status_labels = {'updated': '已获取', 'cached': '当日缓存', 'manual': '手动值',
                              'fallback': '获取失败，保留原值', 'unavailable': '暂无有效数据'}
            _status_rows = []
            for key, name in _market_names.items():
                entry = market_data.get(key) or {}
                timestamp = pd.to_datetime(entry.get('updated_at'), utc=True, errors='coerce')
                record_time = (timestamp.tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')
                               if pd.notna(timestamp) else meta.get(f'{key}_updated', '未知'))
                _status_rows.append({'指标': name, '状态': _status_labels.get(_market_status.get(key), '未知'),
                                     '记录时间（北京时间）': record_time, '行情日期': entry.get('price_date', '未知')})
            st.dataframe(pd.DataFrame(_status_rows), hide_index=True, use_container_width=True)

        st.divider()

        # ─── Section 1: 乖离率监测 ───

        st.subheader("乖离率监测")
        st.caption("乖离率 = (当前价 − MAn) / MAn × 100%　｜　主要信号列显示主要参考均线信号")

        # 颜色图例
        st.markdown(
            "🔵 深度超卖 (≤−10%)　　"
            "🟢 超卖 (−10~−5%)　　"
            "⚪ 正常 (−5~+8%)　　"
            "🟡 偏高 (+8~+15%)　　"
            "🔴 超买 (>+15%)"
        )

        bias_rows = []
        for key, cfg in TARGETS.items():
            entry = market_data.get(key)
            updated = meta.get(f'{key}_updated', '未知')
            is_stale = (updated != last_update and updated != '未知')

            if entry is None:
                bias_rows.append({
                    '标的':        cfg['name'] + (' ⚠️陈旧' if is_stale else ''),
                    '当前价':      '—',
                    'MA60':        '—',
                    'MA60乖离':    '—',
                    'MA200':       '—',
                    'MA200乖离':   '—',
                    '主要信号':    '无数据',
                })
                continue

            bias = compute_bias(entry)
            primary_ma = cfg['primary_ma']

            def _fmt_bias(b, signal, emoji, is_primary):
                if b is None:
                    return '—'
                sign = '+' if b >= 0 else ''
                return f"{emoji} {sign}{b:.2f}%"

            bias60_str  = _fmt_bias(bias['bias60'],  bias['signal60'],  bias['emoji60'],  primary_ma == 60)
            bias200_str = _fmt_bias(bias['bias200'], bias['signal200'], bias['emoji200'], primary_ma == 200)

            main_signal = bias[f"signal{primary_ma}"]
            main_emoji  = bias[f"emoji{primary_ma}"]

            price = entry.get('price', 0)
            ma60  = entry.get('ma60')
            ma200 = entry.get('ma200')

            bias_rows.append({
                '标的':      cfg['name'] + (' ⚠️' if is_stale else ''),
                '当前价':    f"{price:,.2f}",
                'MA60':      f"{ma60:,.2f}"  if ma60  else '—',
                'MA60乖离':  bias60_str,
                'MA200':     f"{ma200:,.2f}" if ma200 else '—',
                'MA200乖离': bias200_str,
                '主要信号':  f"{main_emoji} {main_signal}",
            })

        if bias_rows:
            bias_df = pd.DataFrame(bias_rows)
            st.dataframe(
                bias_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    '标的':      st.column_config.TextColumn(width='medium'),
                    'MA60乖离':  st.column_config.TextColumn('MA60乖离 ★A股', width='medium'),
                    'MA200乖离': st.column_config.TextColumn('MA200乖离 ★美股/金', width='medium'),
                    '主要信号':  st.column_config.TextColumn(width='small'),
                },
            )

        st.divider()

        # ─── Section 2: 恐慌与估值 ───

        st.subheader("恐慌与估值")

        vix_entry       = market_data.get('vix')
        vxn_entry       = market_data.get('vxn')
        qvix_entry      = market_data.get('qvix')
        pe_sp_entry     = market_data.get('pe_sp500')
        pe_ndx_entry    = market_data.get('pe_ndx100')
        treasury_entry    = market_data.get('treasury_10y')
        cn_treasury_entry = market_data.get('cn_treasury_10y')

        vix_val       = vix_entry.get('price')      if vix_entry      else None
        vxn_val       = vxn_entry.get('price')      if vxn_entry      else None
        vix_manual    = bool((vix_entry or {}).get('manual_override'))
        vxn_manual    = bool((vxn_entry or {}).get('manual_override'))
        qvix_val      = qvix_entry.get('price')     if qvix_entry     else None
        pe_sp         = (pe_sp_entry.get('manual_override') or pe_sp_entry.get('value'))   if pe_sp_entry  else None
        pe_ndx        = (pe_ndx_entry.get('manual_override') or pe_ndx_entry.get('value')) if pe_ndx_entry else None
        treasury_val    = treasury_entry.get('price')    if treasury_entry    else None
        cn_treasury_val = cn_treasury_entry.get('price') if cn_treasury_entry else None
        sp_src        = ('手动' if (pe_sp_entry or {}).get('manual_override') else 'VOO auto') if pe_sp_entry else '—'
        ndx_src       = ('手动' if (pe_ndx_entry or {}).get('manual_override') else 'QQQ auto') if pe_ndx_entry else '—'

        vix_label,   vix_emoji   = compute_vix_signal(vix_val)
        vxn_label,   vxn_emoji   = compute_vxn_signal(vxn_val)
        qvix_label,  qvix_emoji  = compute_qvix_signal(qvix_val)
        sp_pe_label,  sp_pe_emoji  = compute_pe_signal(pe_sp,  'sp500')
        ndx_pe_label, ndx_pe_emoji = compute_pe_signal(pe_ndx, 'ndx100')

        # 中国10Y国债信号
        if cn_treasury_val is None:
            cn_treasury_label, cn_treasury_emoji = '数据不可用', '❓'
        elif cn_treasury_val >= 3.0:
            cn_treasury_label, cn_treasury_emoji = '偏高', '🔴'
        elif cn_treasury_val >= 2.5:
            cn_treasury_label, cn_treasury_emoji = '中性', '🟡'
        else:
            cn_treasury_label, cn_treasury_emoji = '偏低（宽松）', '🟢'

        # 红利利差（沪深300 PE倒数×40% 近似股息率 - 中国10Y国债）
        _pe_csi300_for_div = (market_data.get('pe_csi300') or {}).get('value')
        _div_yield_proxy = (1 / _pe_csi300_for_div * 100 * 0.4) if (_pe_csi300_for_div and _pe_csi300_for_div > 0) else None
        _div_spread = round(_div_yield_proxy - cn_treasury_val, 2) if (_div_yield_proxy and cn_treasury_val) else None

        # 美债收益率信号（仅展示，不参与矩阵）
        if treasury_val is None:
            treasury_label, treasury_emoji = '数据不可用', '❓'
        elif treasury_val >= 4.5:
            treasury_label, treasury_emoji = '偏高（压估值）', '🔴'
        elif treasury_val >= 3.5:
            treasury_label, treasury_emoji = '中性', '🟡'
        else:
            treasury_label, treasury_emoji = '偏低（宽松）', '🟢'

        kpi1, kpi2, kpi3, kpi4, kpi5, kpi6, kpi7, kpi8 = st.columns(8)
        with kpi1:
            st.metric("VIX 标普波动率", f"{vix_val:.1f}" if vix_val else "—")
            st.markdown(f"{vix_emoji} **{vix_label}**")
            _vix_src = '手动' if vix_manual else f"更新: {meta.get('vix_updated', '未知')}"
            st.caption(f"标普500期权隐含波动率　{_vix_src}")
        with kpi2:
            st.metric("VXN 纳指波动率", f"{vxn_val:.1f}" if vxn_val else "—")
            st.markdown(f"{vxn_emoji} **{vxn_label}**")
            _vxn_src = '手动' if vxn_manual else f"更新: {meta.get('vxn_updated', '未知')}"
            st.caption(f"纳指100期权隐含波动率　{_vxn_src}")
        with kpi3:
            st.metric("QVIX A股波动率", f"{qvix_val:.1f}" if qvix_val else "—")
            st.markdown(f"{qvix_emoji} **{qvix_label}**")
            st.caption(f"行情日期: {(qvix_entry or {}).get('price_date', '未知')}")
            from market_monitor import get_qvix_percentile
            _qvix_pct = get_qvix_percentile(os.path.dirname(csv_path), qvix_val)
            if _qvix_pct:
                _qp = _qvix_pct['percentile']
                _qp_color = '#d32f2f' if _qp >= 80 else ('#2e7d32' if _qp <= 20 else '#888')
                st.caption(
                    f"300ETF期权隐含波动率　更新: {meta.get('qvix_updated', '未知')}"
                    f"\n近{_qvix_pct['days']}天分位: "
                    f"<span style='color:{_qp_color};font-weight:bold'>{_qp:.1f}%</span>"
                    f"　区间 {_qvix_pct['min']:.1f}–{_qvix_pct['max']:.1f}",
                    unsafe_allow_html=True,
                )
            else:
                st.caption(f"300ETF期权隐含波动率　更新: {meta.get('qvix_updated', '未知')}")
        with kpi4:
            st.metric("标普500 PE", f"{pe_sp:.1f}" if pe_sp else "—")
            st.markdown(f"{sp_pe_emoji} **{sp_pe_label}**")
            st.caption(f"来源: {sp_src}　更新: {meta.get('pe_sp500_updated', '未知')}")
        with kpi5:
            st.metric("纳指100 PE", f"{pe_ndx:.1f}" if pe_ndx else "—")
            st.markdown(f"{ndx_pe_emoji} **{ndx_pe_label}**")
            st.caption(f"来源: {ndx_src}　更新: {meta.get('pe_ndx100_updated', '未知')}")
        with kpi6:
            st.metric("美债10Y收益率", f"{treasury_val:.2f}%" if treasury_val else "—")
            st.markdown(f"{treasury_emoji} **{treasury_label}**")
            st.caption(f"仅供参考　更新: {meta.get('treasury_10y_updated', '未知')}")
        with kpi7:
            st.metric("中国10Y国债", f"{cn_treasury_val:.2f}%" if cn_treasury_val else "—")
            st.markdown(f"{cn_treasury_emoji} **{cn_treasury_label}**")
            st.caption(f"更新: {meta.get('cn_treasury_10y_updated', '未知')}")
        with kpi8:
            if _div_spread is not None:
                _ds_color = '#2e7d32' if _div_spread >= 2 else ('#888' if _div_spread >= 1 else '#d32f2f')
                st.metric("红利-国债利差", f"{_div_spread:+.2f}pp")
                st.markdown(f"<span style='color:{_ds_color};font-weight:bold'>"
                           f"{'宽松✓' if _div_spread>=2 else ('中性' if _div_spread>=1 else '收窄✗')}</span>",
                           unsafe_allow_html=True)
                st.caption(f"沪深300近似股息率 - 中国10Y　参考第十八节结论")
            else:
                st.metric("红利-国债利差", "—")
                st.caption("数据不完整")

        # 手动覆盖（折叠）
        with st.expander("手动输入（网络不可达时使用）", expanded=False):
            st.caption("仅填写需要手动更新的项；0表示自动获取。手动值记录当前时间，点击刷新或次日自动获取成功后采用较新的自动值；失败保留原值。")
            ov_col1, ov_col2, ov_col3, ov_col4, ov_col5 = st.columns([2, 2, 2, 2, 1])
            with ov_col1:
                sp_ov = st.number_input(
                    "标普PE (VOO)", value=float((pe_sp_entry or {}).get('manual_override') or 0),
                    min_value=0.0, step=0.1, format="%.1f", key="pe_sp_override",
                )
            with ov_col2:
                ndx_ov = st.number_input(
                    "纳指PE (QQQ)", value=float((pe_ndx_entry or {}).get('manual_override') or 0),
                    min_value=0.0, step=0.1, format="%.1f", key="pe_ndx_override",
                )
            with ov_col3:
                vix_ov = st.number_input(
                    "VIX", value=float((vix_entry or {}).get('manual_override') or 0),
                    min_value=0.0, step=0.1, format="%.1f", key="vix_override",
                )
            with ov_col4:
                vxn_ov = st.number_input(
                    "VXN", value=float((vxn_entry or {}).get('manual_override') or 0),
                    min_value=0.0, step=0.1, format="%.1f", key="vxn_override",
                )
            with ov_col5:
                st.markdown("<br>", unsafe_allow_html=True)
                if st.button("应用", key="override_apply"):
                    set_pe_override('sp500',  sp_ov  if sp_ov  > 0 else None)
                    set_pe_override('ndx100', ndx_ov if ndx_ov > 0 else None)
                    set_vol_override('vix',   vix_ov if vix_ov > 0 else None)
                    set_vol_override('vxn',   vxn_ov if vxn_ov > 0 else None)
                    st.success("已保存手动值")
                    st.rerun()
                if st.button("全部恢复自动", key="override_clear"):
                    set_pe_override('sp500',  None)
                    set_pe_override('ndx100', None)
                    set_vol_override('vix',   None)
                    set_vol_override('vxn',   None)
                    for _override_key in ('pe_sp_override', 'pe_ndx_override', 'vix_override', 'vxn_override'):
                        del st.session_state[_override_key]
                    st.success("已清除，将恢复自动获取")
                    st.rerun()

        st.divider()

        # ─── Section 3: 定投倍数建议（标普 + 纳指） ───

        st.subheader("定投倍数建议")
        st.caption("标普500使用 PE×VIX 矩阵；纳指100使用 PE×VXN 矩阵（VXN为纳指专属波动率，更精准）。A股请参考下方A股矩阵，黄金请参考黄金矩阵。")

        mult_sp  = lookup_multiplier(pe_sp,  vix_val, 'sp500')
        mult_ndx = lookup_multiplier(pe_ndx, vxn_val, 'ndx100')

        def _mult_color(m):
            if m in ('暂停',):
                return '#d32f2f'
            if m == '顶格':
                return '#1565c0'
            return '#2e7d32'

        def _render_matrix(matrix, row_labels, col_labels, current_row, current_col):
            """将矩阵渲染为带高亮的 DataFrame，current_row/col 为当前所在格子索引。"""
            import pandas as pd

            df = pd.DataFrame(matrix, index=row_labels, columns=col_labels)

            def style_cell(val):
                return ''

            def highlight(df):
                styles = pd.DataFrame('', index=df.index, columns=df.columns)
                for i in range(len(df)):
                    for j in range(len(df.columns)):
                        cell_val = df.iloc[i, j]
                        if i == current_row and j == current_col:
                            styles.iloc[i, j] = 'background-color: #fff9c4; font-weight: bold; border: 2px solid #f9a825;'
                        elif cell_val == '暂停':
                            styles.iloc[i, j] = 'color: #d32f2f; opacity: 0.5;'
                        elif cell_val == '顶格':
                            styles.iloc[i, j] = 'color: #1565c0;'
                        else:
                            styles.iloc[i, j] = 'color: #2e7d32;'
                return styles

            return df.style.apply(highlight, axis=None)

        mult_col1, mult_col2 = st.columns(2)

        with mult_col1:
            color = _mult_color(mult_sp)
            if pe_sp and vix_val:
                st.markdown(
                    f"<div style='border:1px solid #ddd; border-radius:8px; padding:16px; text-align:center;'>"
                    f"<div style='font-size:14px; color:#666; margin-bottom:8px;'>标普500</div>"
                    f"<div style='font-size:13px; color:#999;'>PE {pe_sp:.1f} × VIX {vix_val:.1f}</div>"
                    f"<div style='font-size:40px; font-weight:bold; color:{color}; margin:12px 0;'>{mult_sp}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
                st.caption("ℹ️ 回测验证：标普500矩阵策略在20年（2005起）视角下有效，XIRR超额+0.2%，绝对多赚约150万。核心价值在于危机时顶格加仓（2008/2020），而非日常减仓择时。")
            else:
                st.info("标普500: 数据不完整，无法计算")

        with mult_col2:
            color = _mult_color(mult_ndx)
            if pe_ndx and vxn_val:
                st.markdown(
                    f"<div style='border:1px solid #ddd; border-radius:8px; padding:16px; text-align:center;'>"
                    f"<div style='font-size:14px; color:#666; margin-bottom:8px;'>纳指100</div>"
                    f"<div style='font-size:13px; color:#999;'>PE {pe_ndx:.1f} × VXN {vxn_val:.1f}</div>"
                    f"<div style='font-size:40px; font-weight:bold; color:{color}; margin:12px 0;'>{mult_ndx}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.info("纳指100: 数据不完整，无法计算")

        st.markdown(
            "**倍数说明**: 暂停 = 不建议定投（原『观望』已合并）；顶格 = 全力加仓。"
            "倍数以您自身基准定投金额为基础执行。"
        )

        # 美股矩阵表格（当前位置高亮）
        sp_col_labels  = ['VIX<18', 'VIX 18-25', 'VIX 25-35', 'VIX>35']
        ndx_col_labels = ['VXN<20', 'VXN 20-27', 'VXN 27-35', 'VXN>35']
        sp_row_labels  = ['>32', '29-32', '26-29', '23-26', '20-23', '17-20', '14-17', '<14']
        ndx_row_labels = ['>37', '35-37', '32-35', '28-32', '24-28', '20-24', '16-20', '<16']

        def _find_row(val, bands):
            """找当前值所在行索引。"""
            if val is None:
                return None
            for i, b in enumerate(bands):
                if val > b:
                    return i
            return len(bands)

        def _find_col(val, bands):
            """找当前值所在列索引。"""
            if val is None:
                return None
            for j, b in enumerate(bands):
                if val < b:
                    return j
            return len(bands)

        mat_col1, mat_col2 = st.columns(2)
        with mat_col1:
            st.caption("标普500 完整矩阵（🟨 当前位置）")
            sp_row = _find_row(pe_sp, SP500_PE_BANDS) if pe_sp else None
            sp_col = _find_col(vix_val, SP500_VIX_BANDS) if vix_val else None
            if sp_row is not None and sp_col is not None:
                st.dataframe(_render_matrix(SP500_MATRIX, sp_row_labels, sp_col_labels, sp_row, sp_col),
                             use_container_width=True)
            else:
                st.dataframe(pd.DataFrame(SP500_MATRIX, index=sp_row_labels, columns=sp_col_labels),
                             use_container_width=True)

        with mat_col2:
            st.caption("纳指100 完整矩阵（🟨 当前位置）")
            ndx_row = _find_row(pe_ndx, NDX100_PE_BANDS) if pe_ndx else None
            ndx_col = _find_col(vxn_val, NDX100_VIX_BANDS) if vxn_val else None
            if ndx_row is not None and ndx_col is not None:
                st.dataframe(_render_matrix(NDX100_MATRIX, ndx_row_labels, ndx_col_labels, ndx_row, ndx_col),
                             use_container_width=True)
            else:
                st.dataframe(pd.DataFrame(NDX100_MATRIX, index=ndx_row_labels, columns=ndx_col_labels),
                             use_container_width=True)

        st.caption("⚠️ 仅供参考，不构成投资建议。数据来自公开市场，存在延迟。")

        st.divider()

        # ─── 红利低波估值温度计 ───────────────────────────────────
        st.subheader("🌡️ 红利低波估值温度计")
        st.caption("数据源：理杏仁 Open API · 中证红利低波动指数（H30269）· 5年历史分位 · akshare中国10Y国债")

        _div_data_dir = os.path.dirname(csv_path)

        _div_refresh = st.button('🔄 刷新', key='div_refresh')
        if _div_refresh or 'div_monitor' not in st.session_state:
            with st.spinner('拉取理杏仁 & 国债数据…'):
                from dividend_monitor import get_dividend_monitor_data, signal_label as _div_signal
                _div = get_dividend_monitor_data(_div_data_dir, force_refresh=_div_refresh)
                st.session_state['div_monitor'] = _div
        else:
            from dividend_monitor import signal_label as _div_signal
            _div = st.session_state['div_monitor']

        if _div['status'] == 'no_token':
            st.warning(_div['error_msg'])
        elif _div['status'] == 'error':
            st.error(_div['error_msg'])
        else:
            _idx = _div['index']
            st.caption(f"数据日期：{_idx['date']}  ·  缓存：{_div.get('updated','')[:16]}")
            st.caption(f"中国10Y国债日期：{_idx.get('bond_date') or '未取得'}；无可靠日期时不生成利差分位。")

            # ── 512890 / H30269 ──────────────────────────────────
            st.markdown("**华泰柏瑞中证红利低波动ETF（512890）· H30269**")

            # 行一：三大估值指标
            _dc1, _dc2, _dc3 = st.columns(3)

            _dyr_label, _dyr_color = _div_signal(_idx['dyr_pct5'], invert=True)
            with _dc1:
                st.metric('当前股息率', f"{_idx['dyr']*100:.2f}%")
                st.markdown(
                    f"5年分位：**{_idx['dyr_pct5']*100:.1f}%**　"
                    f"<span style='color:{_dyr_color}'>{_dyr_label}</span>",
                    unsafe_allow_html=True,
                )
                st.caption("分位越低 = 股息率越低 = 通常越贵")

            _pb_label, _pb_color = _div_signal(_idx['pb_pct5'], invert=False)
            with _dc2:
                st.metric('当前 PB', f"{_idx['pb']:.3f}")
                st.markdown(
                    f"5年分位：**{_idx['pb_pct5']*100:.1f}%**　"
                    f"<span style='color:{_pb_color}'>{_pb_label}</span>",
                    unsafe_allow_html=True,
                )
                st.caption("分位越高 = PB 越高 = 通常越贵")

            with _dc3:
                _spd    = _idx.get('spread')
                _rfr    = _idx.get('risk_free_rate')
                _spd5   = _idx.get('spread_pct5')
                if _spd is not None and _rfr is not None:
                    _spd_label, _spd_color = _div_signal(_spd5, invert=True) if _spd5 is not None else ('N/A', '#999')
                    st.metric('股息率 − 国债利差',
                              f"{_spd*100:.2f}%",
                              help=f"股息率 {_idx['dyr']*100:.2f}% − 10Y国债 {_rfr*100:.2f}%")
                    if _spd5 is not None:
                        st.markdown(
                            f"5年分位：**{_spd5*100:.1f}%**　"
                            f"<span style='color:{_spd_color}'>{_spd_label}</span>",
                            unsafe_allow_html=True,
                        )
                    st.caption("利差分位越低 = 补偿越少 = 相对债券越不吸引")
                else:
                    st.metric('股息率 − 国债利差', 'N/A')
                    st.caption('国债历史数据暂无')

            # 行二：风险背景
            _rv1, _rv2 = st.columns(2)
            with _rv1:
                _vol = _idx.get('vol3y')
                st.metric('3年年化波动率',
                          f"{_vol*100:.1f}%" if _vol is not None else 'N/A',
                          help='近3年日收益率标准差×√252，反映价格日常起伏')
            with _rv2:
                _dd = _idx.get('max_dd')
                st.metric('历史最大回撤',
                          f"{_dd*100:.1f}%" if _dd is not None else 'N/A',
                          help='2016年以来峰谷最大跌幅，了解过去极端损失')

            # 展开：全历史参考
            with st.expander("📊 全历史参考数据", expanded=False):
                _hc1, _hc2, _hc3 = st.columns(3)
                with _hc1:
                    st.markdown("**股息率（dyr）**")
                    st.markdown(f"- 历史均值：{_idx['dyr_mean_all']*100:.2f}%")
                    st.markdown(f"- 历史最低：{_idx['dyr_min_all']*100:.2f}%")
                    st.markdown(f"- 历史最高：{_idx['dyr_max_all']*100:.2f}%")
                    st.markdown(f"- 全历史分位：{_idx['dyr_pct_all']*100:.1f}%")
                with _hc2:
                    st.markdown("**PB**")
                    st.markdown(f"- 历史均值：{_idx['pb_mean_all']:.3f}")
                    st.markdown(f"- 历史最低：{_idx['pb_min_all']:.3f}")
                    st.markdown(f"- 历史最高：{_idx['pb_max_all']:.3f}")
                    st.markdown(f"- 全历史分位：{_idx['pb_pct_all']*100:.1f}%")
                with _hc3:
                    _sm = _idx.get('spread_mean_all')
                    _sn = _idx.get('spread_min_all')
                    _sx = _idx.get('spread_max_all')
                    _sa = _idx.get('spread_pct_all')
                    st.markdown("**股债利差**")
                    st.markdown(f"- 历史均值：{_sm*100:.2f}%" if _sm is not None else "- 历史均值：N/A")
                    st.markdown(f"- 历史最低：{_sn*100:.2f}%" if _sn is not None else "- 历史最低：N/A")
                    st.markdown(f"- 历史最高：{_sx*100:.2f}%" if _sx is not None else "- 历史最高：N/A")
                    st.markdown(f"- 全历史分位：{_sa*100:.1f}%" if _sa is not None else "- 全历史分位：N/A")
                st.caption(
                    f"历史数据范围：{_idx['history_start']} ~ {_idx['date']}，共 {_idx['history_n']} 个交易日。"
                    f"5年窗口：{_idx['window5_start']} 起，{_idx['window5_n']} 个交易日。"
                )

            # ── 515450 净值走势 ──
            st.markdown("---")
            st.markdown("**南方标普红利低波50ETF（515450）**")
            st.info(
                "指数估值数据暂不可用。515450 跟踪「标普中国A股大盘红利低波50指数」，"
                "该指数历史股息率序列目前无可靠的免费数据来源（理杏仁不收录标普系指数）。"
                "当前仅展示 ETF 价格走势，不生成估值高低位信号。"
            )
            _show_bond_line = st.toggle('叠加中国10Y国债收益率', value=False, key='div_show_bond')
            try:
                import yfinance as _yf_nav
                _nav_ticker = _yf_nav.Ticker('515450.SS')
                _nav_hist = _nav_ticker.history(start='2020-01-01', interval='1wk')
                _nav_hist = _nav_hist.dropna(subset=['Close'])
                if not _nav_hist.empty:
                    _fig_nav = go.Figure()
                    _fig_nav.add_trace(go.Scatter(
                        x=_nav_hist.index, y=_nav_hist['Close'],
                        mode='lines', name='515450 周收盘价',
                        line=dict(color='#42A5F5', width=1.5),
                        yaxis='y1',
                    ))

                    if _show_bond_line:
                        # 从缓存读国债历史数据
                        import json as _json_bond, os as _os_bond
                        _bond_cache = _os_bond.path.join(_div_data_dir, 'cache', 'bond_yield_cache.json')
                        if _os_bond.path.exists(_bond_cache):
                            with open(_bond_cache, encoding='utf-8') as _bf:
                                _bond_data = _json_bond.load(_bf).get('data', {})
                            if _bond_data:
                                import pandas as _pd_bond
                                _bond_df = _pd_bond.DataFrame(
                                    [(k, v * 100) for k, v in _bond_data.items()],
                                    columns=['date', 'yield_pct']
                                )
                                _bond_df['date'] = _pd_bond.to_datetime(_bond_df['date'])
                                _bond_df = _bond_df.sort_values('date')
                                _fig_nav.add_trace(go.Scatter(
                                    x=_bond_df['date'], y=_bond_df['yield_pct'],
                                    mode='lines', name='中国10Y国债收益率（%）',
                                    line=dict(color='#EF5350', width=1.2, dash='dot'),
                                    yaxis='y2',
                                ))
                                _fig_nav.update_layout(
                                    yaxis2=dict(
                                        title='国债收益率（%）',
                                        overlaying='y',
                                        side='right',
                                        showgrid=False,
                                        tickformat='.2f',
                                    ),
                                )

                    _fig_nav.update_layout(
                        height=260, margin=dict(t=10, b=30),
                        yaxis_title='收盘价（元）',
                        hovermode='x unified',
                        legend=dict(orientation='h', yanchor='bottom', y=1.02, x=0),
                    )
                    st.plotly_chart(_fig_nav, use_container_width=True)
            except Exception as _nav_e:
                st.caption(f"净值走势暂时无法加载：{_nav_e}")

        st.divider()

        # ─── Section 4: A股定投倍数建议（CSI300 + 中证A500） ───

        st.subheader("A股定投倍数建议")
        st.caption(
            "基于 PE百分位 × QVIX百分位 矩阵。A股PE历史区间波动极大（8x–51x），"
            "百分位法比绝对值更稳健。QVIX为300ETF期权隐含波动率（A股波动率基准）。"
        )

        pe_csi300_entry  = market_data.get('pe_csi300')
        pe_csi_a500_entry = market_data.get('pe_csi_a500')

        pe_csi300   = pe_csi300_entry.get('value')   if pe_csi300_entry  else None
        pe_csi_a500 = pe_csi_a500_entry.get('value') if pe_csi_a500_entry else None

        mult_csi300  = lookup_a_share_multiplier(pe_csi300,   qvix_val, 'csi300')
        mult_csi_a500 = lookup_a_share_multiplier(pe_csi_a500, qvix_val, 'csi_a500')

        a_col1, a_col2 = st.columns(2)

        with a_col1:
            color = _mult_color(mult_csi300)
            if pe_csi300 and qvix_val:
                st.markdown(
                    f"<div style='border:1px solid #ddd; border-radius:8px; padding:16px; text-align:center;'>"
                    f"<div style='font-size:14px; color:#666; margin-bottom:8px;'>CSI 300 沪深300</div>"
                    f"<div style='font-size:13px; color:#999;'>PE {pe_csi300:.1f} × QVIX {qvix_val:.1f}</div>"
                    f"<div style='font-size:40px; font-weight:bold; color:{color}; margin:12px 0;'>{mult_csi300}</div>"
                    f"<div style='font-size:11px; color:#aaa;'>PE来源: akshare 沪深300 滚动PE</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.info("CSI300: 数据不完整，无法计算")

        with a_col2:
            color = _mult_color(mult_csi_a500)
            if pe_csi_a500 and qvix_val:
                pe_src_note = (pe_csi_a500_entry or {}).get('source', '')
                st.markdown(
                    f"<div style='border:1px solid #ddd; border-radius:8px; padding:16px; text-align:center;'>"
                    f"<div style='font-size:14px; color:#666; margin-bottom:8px;'>中证A500</div>"
                    f"<div style='font-size:13px; color:#999;'>PE {pe_csi_a500:.1f} × QVIX {qvix_val:.1f}</div>"
                    f"<div style='font-size:40px; font-weight:bold; color:{color}; margin:12px 0;'>{mult_csi_a500}</div>"
                    f"<div style='font-size:11px; color:#e65100;'>⚠️ PE代理: 中证500（A500于2023-11-17发布，历史数据不足，待积累3年后切换）</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.info("中证A500: 数据不完整，无法计算")

        st.markdown(
            "**倍数说明**: 暂停 = 不建议定投（原『观望』已合并）；顶格 = 全力加仓。"
            "倍数以您自身基准定投金额为基础执行。"
        )

        # A股矩阵表格
        a_row_labels  = ['PE>80th 高估', 'PE 60-80th 偏贵', 'PE 30-60th 合理', 'PE<30th 低估']
        a_col_labels  = ['QVIX<30th', 'QVIX 30-60th', 'QVIX 60-80th', 'QVIX>80th']

        def _find_a_row(pe, bands):
            if pe is None:
                return None
            for i, b in enumerate(bands):
                if pe > b:
                    return i
            return len(bands)

        amat_col1, amat_col2 = st.columns(2)
        with amat_col1:
            st.caption("CSI300 完整矩阵（🟨 当前位置）")
            csi300_row = _find_a_row(pe_csi300, CSI300_PE_BANDS) if pe_csi300 else None
            csi300_col = _find_col(qvix_val, CSI300_QVIX_BANDS) if qvix_val else None
            if csi300_row is not None and csi300_col is not None:
                st.dataframe(_render_matrix(CSI300_MATRIX, a_row_labels, a_col_labels, csi300_row, csi300_col),
                             use_container_width=True)
            else:
                st.dataframe(pd.DataFrame(CSI300_MATRIX, index=a_row_labels, columns=a_col_labels),
                             use_container_width=True)

        with amat_col2:
            st.caption("中证A500 完整矩阵（🟨 当前位置）")
            a500_row = _find_a_row(pe_csi_a500, CSI_A500_PE_BANDS) if pe_csi_a500 else None
            a500_col = _find_col(qvix_val, CSI_A500_QVIX_BANDS) if qvix_val else None
            if a500_row is not None and a500_col is not None:
                st.dataframe(_render_matrix(CSI_A500_MATRIX, a_row_labels, a_col_labels, a500_row, a500_col),
                             use_container_width=True)
            else:
                st.dataframe(pd.DataFrame(CSI_A500_MATRIX, index=a_row_labels, columns=a_col_labels),
                             use_container_width=True)

        st.caption("⚠️ 仅供参考，不构成投资建议。数据来自公开市场，存在延迟。")

        st.divider()

        # ─── Section 5: 黄金定投倍数建议 ───

        st.subheader("黄金定投倍数建议")
        st.caption(
            "基于 MA200乖离率 × VIX 矩阵。黄金无PE，以MA200乖离率作为估值锚。"
            "黄金定位为对冲/压舱石仓位，顶格=5x，整体倍数低于权益类。"
        )
        st.warning("⚠️ 回测验证：黄金两套矩阵（原始+对冲）在2024年结构性牛市中均失效，固定定投反而最优。矩阵策略对黄金的择时价值有限，建议黄金采用固定定投，不依赖矩阵信号。", icon=None)

        gold_entry = market_data.get('gold')
        gold_bias200 = None
        gold_bias_emoji = None
        if gold_entry:
            gold_bias_data = compute_bias(gold_entry)
            gold_bias200 = gold_bias_data.get('bias200')
            gold_bias_emoji = gold_bias_data.get('emoji200')

        mult_gold = lookup_gold_multiplier(gold_bias200, vix_val)
        color = _mult_color(mult_gold)

        if gold_bias200 is not None and vix_val:
            sign = '+' if gold_bias200 >= 0 else ''
            st.markdown(
                f"<div style='border:1px solid #ddd; border-radius:8px; padding:16px; text-align:center; max-width:300px;'>"
                f"<div style='font-size:14px; color:#666; margin-bottom:8px;'>黄金 (USD/oz)</div>"
                f"<div style='font-size:13px; color:#999;'>MA200乖离 {sign}{gold_bias200:.1f}% {gold_bias_emoji or ''} × VIX {vix_val:.1f}</div>"
                f"<div style='font-size:40px; font-weight:bold; color:{color}; margin:12px 0;'>{mult_gold}</div>"
                f"<div style='font-size:11px; color:#aaa;'>顶格 = 5x（对冲仓，低于权益类顶格10x）</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
        else:
            st.info("黄金: 数据不完整，无法计算")

        # 黄金矩阵表格
        gold_row_labels = ['乖离>+20%', '乖离+10~+20%', '乖离-5~+10%', '乖离-10~-5%', '乖离<-10%']
        gold_col_labels = ['VIX<18', 'VIX 18-25', 'VIX 25-35', 'VIX>35']

        st.caption("黄金完整矩阵（🟨 当前位置）")
        gold_row = _find_a_row(gold_bias200, GOLD_BIAS_BANDS) if gold_bias200 is not None else None
        gold_col = _find_col(vix_val, GOLD_VIX_BANDS) if vix_val else None
        if gold_row is not None and gold_col is not None:
            st.dataframe(_render_matrix(GOLD_MATRIX, gold_row_labels, gold_col_labels, gold_row, gold_col),
                         use_container_width=True)
        else:
            st.dataframe(pd.DataFrame(GOLD_MATRIX, index=gold_row_labels, columns=gold_col_labels),
                         use_container_width=True)
        st.caption("⚠️ 基于黄金自身乖离率，适合趋势跟踪逻辑。")

        # ── 黄金对冲矩阵（标普PE×VIX，反向对冲逻辑）──────────────
        st.divider()
        st.subheader("黄金对冲矩阵（标普PE × VIX）")
        st.caption(
            "**对冲逻辑**：股市高估+恐慌时加仓黄金（对冲价值高），股市低估+平静时减仓（不需要对冲）。"
            "与上方乖离率矩阵方向相反，适合将黄金定位为压舱石/对冲工具的投资者。"
        )

        from market_monitor import GOLD_HEDGE_PE_BANDS, GOLD_HEDGE_VIX_BANDS, GOLD_HEDGE_MATRIX

        mult_gold_hedge = lookup_gold_hedge_multiplier(pe_sp, vix_val)
        color_hedge = _mult_color(mult_gold_hedge)

        if pe_sp and vix_val:
            st.markdown(
                f"<div style='border:1px solid #ddd; border-radius:8px; padding:16px; text-align:center; max-width:300px;'>"
                f"<div style='font-size:14px; color:#666; margin-bottom:8px;'>黄金对冲建议</div>"
                f"<div style='font-size:13px; color:#999;'>标普PE {pe_sp:.1f} × VIX {vix_val:.1f}</div>"
                f"<div style='font-size:40px; font-weight:bold; color:{color_hedge}; margin:12px 0;'>{mult_gold_hedge}</div>"
                f"<div style='font-size:11px; color:#aaa;'>顶格 = 5x</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
        else:
            st.info("标普PE或VIX数据不完整，无法计算对冲建议")

        hedge_row_labels = ['PE>32（高估）', 'PE 29-32', 'PE 26-29', 'PE 23-26', 'PE 20-23', 'PE 17-20', 'PE<17（低估）']
        hedge_col_labels = ['VIX<18(平静)', 'VIX 18-25(警觉)', 'VIX 25-35(恐慌)', 'VIX>35(极恐)']

        st.caption("黄金对冲完整矩阵（🟨 当前位置）")
        hedge_row = _find_row(pe_sp, GOLD_HEDGE_PE_BANDS) if pe_sp else None
        hedge_col = _find_col(vix_val, GOLD_HEDGE_VIX_BANDS) if vix_val else None
        if hedge_row is not None and hedge_col is not None:
            st.dataframe(_render_matrix(GOLD_HEDGE_MATRIX, hedge_row_labels, hedge_col_labels, hedge_row, hedge_col),
                         use_container_width=True)
        else:
            st.dataframe(pd.DataFrame(GOLD_HEDGE_MATRIX, index=hedge_row_labels, columns=hedge_col_labels),
                         use_container_width=True)
        st.caption("⚠️ 仅供参考，不构成投资建议。数据来自公开市场，存在延迟。")

        # ═══════════════════════════════════════════════════════════
        # AH 溢价监测
        # ═══════════════════════════════════════════════════════════

        st.divider()
        _data_dir = os.path.dirname(csv_path)
        with st.expander("🔀 AH 股溢价监测", expanded=False):
            from ah_monitor import (
                load_ah_config, get_ah_data,
                add_ah_stock, remove_ah_stock,
            )

            _ah_force = st.session_state.pop('_ah_force_refresh', False)
            with st.spinner("拉取 AH 股价格...") if _ah_force else contextlib.nullcontext():
                _ah_results = get_ah_data(_data_dir, force_refresh=_ah_force)

            if st.button('🔄 刷新', key='ah_refresh'):
                st.session_state['_ah_force_refresh'] = True
                st.rerun()

            # ── 溢价率汇总表 ──
            if _ah_results:
                _ah_rows = []
                for r in _ah_results:
                    _prem = r['premium']
                    if _prem is None:
                        _prem_str = '—'
                    elif _prem >= 120:
                        _prem_str = f'🟢 {_prem:.1f}'
                    elif _prem >= 90:
                        _prem_str = f'🟡 {_prem:.1f}'
                    else:
                        _prem_str = f'🔴 {_prem:.1f}'

                    _ah_rows.append({
                        '名称':       r['name'],
                        'A股价格':    f"¥{r['a_price']:.2f}" if r['a_price'] else '—',
                        'H股价格':    f"HK${r['h_price']:.2f}" if r['h_price'] else '—',
                        'H股(CNY)':  f"¥{r['h_price_cny']:.3f}" if r['h_price_cny'] else '—',
                        '溢价率':     _prem_str,
                        '1年分位':    f"{r['pct_1y']:.0f}%" if r['pct_1y'] is not None else '积累中',
                        '信号':       r['signal'],
                    })
                import pandas as _pd_ah
                st.dataframe(_pd_ah.DataFrame(_ah_rows), use_container_width=True, hide_index=True)
                st.caption(
                    "溢价率 = A股价格 ÷ (H股价格 × HKD/CNY) × 100。"
                    "🟢 >120 港股便宜  🟡 90-120 接近平价  🔴 <90 港股贵。"
                    f"当前 HKD/CNY = {_ah_results[0]['hkd_cny']:.4f}"
                )
            else:
                st.info("暂无关注标的，请在下方添加。")

            # ── 管理 UI ──
            with st.expander("⚙ 管理关注标的", expanded=False):
                _ah_config = load_ah_config(_data_dir)
                for _s in _ah_config.get('stocks', []):
                    _sc1, _sc2, _sc3, _sc4 = st.columns([2, 2, 2, 1])
                    with _sc1: st.text(_s['name'])
                    with _sc2: st.text(_s['a_code'])
                    with _sc3: st.text(_s['h_code'])
                    with _sc4:
                        if st.button('🗑', key=f'ah_del_{_s["a_code"]}'):
                            remove_ah_stock(_data_dir, _s['a_code'])
                            st.rerun()

                st.markdown("**新增标的：**")
                _an1, _an2, _an3, _an4 = st.columns([2, 2, 2, 1])
                with _an1: _add_ah_name  = st.text_input('名称',   key='ah_add_name',   placeholder='如 中海油')
                with _an2: _add_ah_acode = st.text_input('A股代码', key='ah_add_acode', placeholder='如 600938.SS')
                with _an3: _add_ah_hcode = st.text_input('H股代码', key='ah_add_hcode', placeholder='如 0883.HK')
                with _an4:
                    st.markdown('<div style="margin-top:28px"></div>', unsafe_allow_html=True)
                    if st.button('➕', key='ah_add_btn'):
                        if _add_ah_name.strip() and _add_ah_acode.strip() and _add_ah_hcode.strip():
                            add_ah_stock(_data_dir, _add_ah_name, _add_ah_acode, _add_ah_hcode)
                            st.rerun()
                        else:
                            st.warning('三个字段均不能为空')

        # ═══════════════════════════════════════════════════════════
        # DCA Plan 定投管理
        # ═══════════════════════════════════════════════════════════

        st.divider()
        st.subheader("🛢️ Brent 原油")
        st.caption("辅助观察指标——不直接触发买卖，用于中海油等能源持仓的背景参考。")

        _brent_entry = market_data.get('brent', {})
        _brent_val   = _brent_entry.get('price')

        if _brent_val:
            _bc1, _bc2, _bc3 = st.columns(3)
            _bc1.metric('Brent (USD/桶)', f"${_brent_val:.1f}")

            # 历史分位（从 vol_history.json 里的 brent 序列）
            _brent_hist_path = os.path.join(os.path.dirname(csv_path), 'cache', 'vol_history.json')
            _brent_pct = None
            if os.path.exists(_brent_hist_path):
                try:
                    with open(_brent_hist_path, encoding='utf-8') as _bf:
                        _brent_hist = json.load(_bf).get('brent', [])
                    if len(_brent_hist) >= 20:
                        _vals = [r['value'] for r in _brent_hist if r.get('value')]
                        _brent_pct = sum(1 for v in _vals if v <= _brent_val) / len(_vals) * 100
                except Exception:
                    pass

            if _brent_pct is not None:
                _bc2.metric('历史分位', f"{_brent_pct:.0f}%",
                            help=f"基于 {len(_brent_hist)} 个历史记录点")
            else:
                _bc2.metric('历史分位', '积累中')

            # 与中海油买入线的关系提示
            _bc3.metric('中海油触发价参考', 'HKD 16',
                        help='基于悲观情景（Brent 65/派息30%/PE8x）要求8%年化的买入线，非价格预测')
        else:
            st.info("Brent 数据暂无，请刷新市场数据。")

        st.divider()
        st.subheader("📅 定投计划管理")
        st.caption("本周建议 = 基础金额 × 市场温度计倍数，取整到10元。执行后正常维护 Weekly Update，无额外步骤。")

        from dca_manager import (
            load_dca_config, save_dca_config, add_plan, update_plan, remove_plan,
            compute_all_suggestions, _ASSET_CLASS_LABELS, _FREQUENCIES, _FREQ_LABELS,
        )

        _dca_config = load_dca_config(_data_dir)
        _dca_plans  = _dca_config.get('plans', [])

        # ── 展示区 ──────────────────────────────────────────────
        _suggestions = compute_all_suggestions(_dca_plans, market_data)

        if _suggestions:
            _rows = []
            _total_suggested = 0
            for _plan, _sug in _suggestions:
                _mult = _sug['multiplier_str']
                _arrow = _sug['arrow']
                _ac = _plan.get('asset_class', '')
                if _sug['unit'] == 'gram':
                    _base_str = f"{_plan.get('base_amount_unit', '—')}g"
                    _sug_str  = f"{_sug['suggested_unit']:g}g"
                    if _sug['suggested_cny']:
                        _sug_str += f"（≈¥{_sug['suggested_cny']:,}）"
                else:
                    _base_str = f"¥{_plan.get('base_amount_cny', 0):,}"
                    _sug_str  = f"¥{_sug['suggested_cny']:,}"
                # 标普/黄金加警示标注；固定模式用不同标签
                _is_fixed_mode = _plan.get('mode', 'matrix') == 'fixed'
                if _is_fixed_mode:
                    _signal_str = '固定 →'
                else:
                    _signal_str = f"{_mult} {_arrow}"
                    if _ac == 'US_Blend_Fund':
                        _signal_str += ' ⚠️'
                    elif _ac == 'Gold':
                        _signal_str += ' ⚠️'
                _rows.append({
                    '标的':      _plan.get('name', '—'),
                    '类型':      _ASSET_CLASS_LABELS.get(_ac, _ac or '—'),
                    '平台':      _plan.get('platform', '—'),
                    '频率':      _FREQ_LABELS.get(_plan.get('frequency', 'weekly'), _plan.get('frequency', '—')),
                    '基础金额':  _base_str,
                    '温度计信号': _signal_str,
                    '本周建议':  _sug_str,
                })
                if _sug['suggested_cny']:
                    _total_suggested += _sug['suggested_cny']
            import pandas as _pd_dca
            _dca_df = _pd_dca.DataFrame(_rows)
            st.dataframe(_dca_df, use_container_width=True, hide_index=True)
            st.markdown(f"**本周建议总投入：¥{_total_suggested:,}**")
            st.caption("⚠️ 回测验证：黄金两套矩阵在结构性行情中均失效，建议黄金采用固定定投。标普500矩阵策略经20年回测验证有效（核心在危机加仓），可正常执行。")
        else:
            st.info("暂无启用的定投计划，点击下方「管理定投计划」添加。")

        # ═══════════════════════════════════════════════════════════
        # 弹药池与现金流压力测试
        # ═══════════════════════════════════════════════════════════
        st.divider()
        st.subheader("💰 弹药健康度")

        # ── 数据准备 ──────────────────────────────────────────────
        from fi_engine import load_fi_config as _load_fi_cfg_ammo
        _ammo_fi_cfg = _load_fi_cfg_ammo(_data_dir)
        _emergency_reserve = float(_ammo_fi_cfg.get('emergency_reserve_cny', 200000))
        _top_mult_equity   = float(_ammo_fi_cfg.get('top_multiplier_equity', 10.0))
        _top_mult_gold     = float(_ammo_fi_cfg.get('top_multiplier_gold', 5.0))
        _monthly_savings   = (float(_ammo_fi_cfg.get('monthly_income_cny', 0))
                              * float(_ammo_fi_cfg.get('monthly_savings_target_pct', 0)))

        _ammo_latest_date = raw_df['Date'].max()
        _ammo_latest      = raw_df[raw_df['Date'] == _ammo_latest_date]
        _cash_val  = float(_ammo_latest[_ammo_latest['Asset_Class'] == 'Cash']['Total_Value'].sum())
        _fi_val    = float(_ammo_latest[_ammo_latest['Asset_Class'] == 'Fixed_Income']['Total_Value'].sum())
        _ammo_pool = _cash_val + _fi_val - _emergency_reserve

        # 月消耗（按当前信号，按频率折算）
        _monthly_cost = 0.0
        if _suggestions:
            for _ap, _as in _suggestions:
                _acny = _as.get('suggested_cny') or 0
                _freq = _ap.get('frequency', 'weekly')
                if _freq == 'weekly':
                    _monthly_cost += _acny * 4.33
                elif _freq == 'biweekly':
                    _monthly_cost += _acny * 2.17
                else:
                    _monthly_cost += _acny
        _weekly_cost = _total_suggested if _suggestions else 0.0

        # 全部顶格每周消耗
        _gold_price_cny = (market_data.get('gold', {}).get('price') or 0)
        _max_weekly = 0.0
        for _ap in _dca_plans:
            if not _ap.get('enabled', True):
                continue
            if _ap.get('asset_class') == 'Gold':
                _base_cny = float(_ap.get('base_amount_unit', 0)) * _gold_price_cny
                _max_weekly += _base_cny * _top_mult_gold
            else:
                _base_cny = float(_ap.get('base_amount_cny', 0))
                _max_weekly += _base_cny * _top_mult_equity

        _weeks_current = (_ammo_pool / _weekly_cost) if _weekly_cost > 0 else float('inf')
        _weeks_extreme = (_ammo_pool / _max_weekly)  if _max_weekly > 0 else float('inf')

        # 颜色标签
        def _ammo_status(weeks):
            if weeks == float('inf'):
                return '🟢', '无限'
            if weeks > 8:
                return '🟢', f'{weeks:.1f} 周'
            if weeks >= 4:
                return '🟡', f'⚠️ {weeks:.1f} 周'
            return '🔴', f'🔴 {weeks:.1f} 周'

        _ic, _iv = _ammo_status(_weeks_current)
        _ec, _ev = _ammo_status(_weeks_extreme)

        # ── KPI 展示 ──────────────────────────────────────────────
        _ac1, _ac2, _ac3 = st.columns(3)
        with _ac1:
            st.metric("弹药池余额", f"¥{_ammo_pool:,.0f}")
        with _ac2:
            st.metric("可支撑（当前信号）", _iv)
        with _ac3:
            st.metric("可支撑（全部顶格）", _ev)

        st.caption(
            f"弹药池 = Cash ¥{_cash_val:,.0f} + 固收 ¥{_fi_val:,.0f} - 备用金 ¥{_emergency_reserve:,.0f}　｜　"
            f"月消耗速率 ¥{_monthly_cost:,.0f}（当前信号持续）　｜　月新增储蓄 ¥{_monthly_savings:,.0f}"
        )

        if _weeks_extreme < 4:
            st.error(f"🔴 警告：全部顶格仅能支撑 {_weeks_extreme:.1f} 周，建议补充现金或降低基础金额。")
        elif _weeks_extreme < 8:
            st.warning(f"⚠️ 关注：全部顶格可支撑 {_weeks_extreme:.1f} 周（健康基准：≥8周）。")

        # ── 压力测试（折叠）─────────────────────────────────────
        with st.expander("⚡ 压力测试", expanded=False):
            _sc1, _sc2, _sc3, _sc4 = st.columns([2, 2, 2, 1])
            with _sc1:
                _stress_weeks = st.number_input("极端持续周数", min_value=1, max_value=52,
                                                value=8, step=1, key='ammo_stress_weeks')
            with _sc2:
                _stress_mode = st.selectbox("信号强度", ["当前信号", "全部顶格"],
                                            key='ammo_stress_mode')
            with _sc3:
                _stress_savings = st.number_input("月新增储蓄（¥）", min_value=0,
                                                  value=int(_monthly_savings), step=1000,
                                                  key='ammo_stress_savings')
            with _sc4:
                st.write("")
                st.write("")
                _run_stress = st.button("运行压测", key='ammo_run_stress')

            if _stress_mode == "当前信号":
                _stress_weekly = _weekly_cost
            else:
                _stress_weekly = _max_weekly

            # 压测摘要（按钮触发或直接展示）
            if _stress_weekly > 0:
                _total_consume = _stress_weekly * _stress_weeks
                _months_in_period = _stress_weeks / 4.33
                _savings_inject   = _stress_savings * _months_in_period
                _end_balance      = _ammo_pool - _total_consume + _savings_inject

                # 临界周数（逐步模拟，含月储蓄补充）
                _b = _ammo_pool
                _critical_week = None
                for _w in range(1, _stress_weeks + 1):
                    _b -= _stress_weekly
                    if (_w % 4) == 0:
                        _b += _stress_savings
                    if _b < 0 and _critical_week is None:
                        _critical_week = _w

                st.markdown(f"""
| 项目 | 数值 |
|------|------|
| 每周消耗 | ¥{_stress_weekly:,.0f} |
| {_stress_weeks}周总消耗 | ¥{_total_consume:,.0f} |
| 弹药池起始 | ¥{_ammo_pool:,.0f} |
| 月储蓄补充（{_months_in_period:.1f}个月）| +¥{_savings_inject:,.0f} |
| {_stress_weeks}周后余额 | ¥{_end_balance:,.0f} {'✅' if _end_balance >= 0 else '⚠️ 不足'} |
| 临界周数 | {'**第 ' + str(_critical_week) + ' 周耗尽**' if _critical_week else f'≥{_stress_weeks}周，不会耗尽'} |
""")

                if _critical_week:
                    _half_base  = int(_ammo_pool / (_critical_week / 0.5) / 1000) * 1000 if _stress_weekly else 0
                    st.warning(
                        f"**建议方案 A**：将所有基础金额降低 50%，每周消耗 ¥{_stress_weekly/2:,.0f}，可延长至约 {_critical_week * 2} 周\n\n"
                        f"**建议方案 B**：补充现金至弹药池达 ¥{_total_consume - _savings_inject:,.0f}，保证全程不中断"
                    )

                # 折线图
                import plotly.graph_objects as _go_ammo
                _bal_list = []
                _b2 = _ammo_pool
                for _w2 in range(_stress_weeks + 1):
                    _bal_list.append(_b2)
                    if _w2 < _stress_weeks:
                        _b2 -= _stress_weekly
                        if _w2 % 4 == 3:
                            _b2 += _stress_savings
                _fig_ammo = _go_ammo.Figure()
                _fig_ammo.add_trace(_go_ammo.Scatter(
                    x=list(range(_stress_weeks + 1)), y=_bal_list,
                    mode='lines+markers', name='弹药池余额',
                    line=dict(color='#2196F3', width=2),
                ))
                _fig_ammo.add_hline(y=0, line_dash='dash', line_color='red',
                                    annotation_text='耗尽线', annotation_position='bottom right')
                _fig_ammo.update_layout(
                    xaxis_title='第N周', yaxis_title='弹药池余额（¥）',
                    height=320, margin=dict(l=40, r=20, t=20, b=40),
                    yaxis=dict(tickformat=',.0f'),
                )
                st.plotly_chart(_fig_ammo, use_container_width=True)
            else:
                st.info("暂无定投计划，无法计算消耗速率。")

        # ── 配置区（可折叠）────────────────────────────────────
        with st.expander("⚙ 管理定投计划", expanded=False):

            # 初始化 session_state
            if 'dca_editing' not in st.session_state:
                st.session_state['dca_editing'] = {}
            if 'dca_adding' not in st.session_state:
                st.session_state['dca_adding'] = False

            # ── 现有计划 ──
            for _plan in _dca_plans:
                _pid = _plan['id']
                with st.container(border=True):
                    _hc1, _hc2, _hc3 = st.columns([5, 1, 1])
                    with _hc1:
                        _enabled = st.toggle(
                            _plan.get('name', '未命名'),
                            value=_plan.get('enabled', True),
                            key=f'dca_enabled_{_pid}',
                        )
                        if _enabled != _plan.get('enabled', True):
                            update_plan(_data_dir, _pid, {'enabled': _enabled})
                            st.rerun()
                    with _hc2:
                        if st.button('✏ 编辑', key=f'dca_edit_{_pid}'):
                            st.session_state['dca_editing'][_pid] = True
                    with _hc3:
                        if st.button('🗑 删除', key=f'dca_del_{_pid}', type='secondary'):
                            remove_plan(_data_dir, _pid)
                            st.rerun()

                    if st.session_state['dca_editing'].get(_pid):
                        _ec1, _ec2, _ec3 = st.columns(3)
                        with _ec1:
                            _new_name = st.text_input('标的名称', value=_plan.get('name', ''), key=f'dca_name_{_pid}')
                            _new_code = st.text_input('基金/股票代码', value=_plan.get('code', ''), key=f'dca_code_{_pid}')
                        with _ec3:
                            _ac_idx = list(_ASSET_CLASS_LABELS.keys()).index(_plan.get('asset_class', 'CN_Index_Fund')) \
                                      if _plan.get('asset_class') in _ASSET_CLASS_LABELS else 0
                            _new_ac = st.selectbox('资产类别', options=list(_ASSET_CLASS_LABELS.keys()),
                                                   format_func=lambda x: _ASSET_CLASS_LABELS[x],
                                                   index=_ac_idx, key=f'dca_ac_{_pid}')
                            _freq_idx = _FREQUENCIES.index(_plan.get('frequency', 'weekly')) \
                                        if _plan.get('frequency') in _FREQUENCIES else 0
                            _new_freq = st.selectbox('频率', options=_FREQUENCIES,
                                                     format_func=lambda x: _FREQ_LABELS[x],
                                                     index=_freq_idx, key=f'dca_freq_{_pid}')
                        with _ec2:
                            _new_plat = st.text_input('执行平台', value=_plan.get('platform', ''), key=f'dca_plat_{_pid}')
                            _is_gold_edit = (_new_ac == 'Gold')
                            if _is_gold_edit:
                                _raw_unit_str = st.text_input(
                                    '基础买入克数（g，≥1，支持任意小数）',
                                    value=str(_plan.get('base_amount_unit', 2)),
                                    key=f'dca_base_{_pid}',
                                )
                                try:
                                    _new_base_unit = float(_raw_unit_str)
                                    if _new_base_unit < 1:
                                        st.warning('克数不能小于 1g')
                                        _new_base_unit = max(1.0, _new_base_unit)
                                except ValueError:
                                    st.warning('请输入有效数字')
                                    _new_base_unit = float(_plan.get('base_amount_unit', 2))
                            else:
                                _new_base_cny = st.number_input('基础金额（CNY）', value=int(_plan.get('base_amount_cny', 500)), min_value=0, step=100, key=f'dca_base_{_pid}')
                        _new_note = st.text_input('备注', value=_plan.get('note', ''), key=f'dca_note_{_pid}')
                        _new_use_matrix = st.toggle(
                            '启用矩阵信号（关闭则固定定投 1.0x）',
                            value=(_plan.get('mode', 'matrix') == 'matrix'),
                            key=f'dca_mode_{_pid}',
                        )
                        _sv1, _sv2 = st.columns([1, 5])
                        with _sv1:
                            if st.button('💾 保存', key=f'dca_save_{_pid}'):
                                if _is_gold_edit:
                                    _save_fields = {
                                        'name': _new_name, 'code': _new_code,
                                        'platform': _new_plat,
                                        'asset_class': _new_ac, 'frequency': _new_freq,
                                        'note': _new_note,
                                        'unit': 'gram',
                                        'base_amount_unit': _new_base_unit,
                                        'min_unit': 1,
                                        'mode': 'matrix' if _new_use_matrix else 'fixed',
                                    }
                                else:
                                    _save_fields = {
                                        'name': _new_name, 'code': _new_code,
                                        'platform': _new_plat, 'base_amount_cny': _new_base_cny,
                                        'asset_class': _new_ac, 'frequency': _new_freq,
                                        'note': _new_note,
                                        'unit': 'cny',
                                        'mode': 'matrix' if _new_use_matrix else 'fixed',
                                    }
                                update_plan(_data_dir, _pid, _save_fields)
                                st.session_state['dca_editing'].pop(_pid, None)
                                st.rerun()
                        with _sv2:
                            if st.button('取消', key=f'dca_cancel_{_pid}'):
                                st.session_state['dca_editing'].pop(_pid, None)
                                st.rerun()

            # ── 新增计划 ──
            if st.button('＋ 新增定投计划', key='dca_add_btn'):
                st.session_state['dca_adding'] = True

            if st.session_state.get('dca_adding'):
                st.markdown("**新增定投计划**")
                _na1, _na2, _na3 = st.columns(3)
                with _na1:
                    _add_name = st.text_input('标的名称', key='dca_add_name')
                    _add_code = st.text_input('基金/股票代码', key='dca_add_code')
                with _na3:
                    _add_ac = st.selectbox('资产类别', options=list(_ASSET_CLASS_LABELS.keys()),
                                           format_func=lambda x: _ASSET_CLASS_LABELS[x], key='dca_add_ac')
                    _add_freq = st.selectbox('频率', options=_FREQUENCIES,
                                             format_func=lambda x: _FREQ_LABELS[x], key='dca_add_freq')
                with _na2:
                    _add_plat = st.text_input('执行平台', key='dca_add_plat')
                    _is_gold_add = (_add_ac == 'Gold')
                    if _is_gold_add:
                        _raw_add_unit_str = st.text_input('基础买入克数（g，≥1，支持任意小数）', value='2', key='dca_add_base')
                        try:
                            _add_base_unit = float(_raw_add_unit_str)
                            if _add_base_unit < 1:
                                st.warning('克数不能小于 1g')
                                _add_base_unit = max(1.0, _add_base_unit)
                        except ValueError:
                            st.warning('请输入有效数字')
                            _add_base_unit = 2.0
                    else:
                        _add_base_cny  = st.number_input('基础金额（CNY）', value=500, min_value=0, step=100, key='dca_add_base')
                _add_note = st.text_input('备注（可选）', key='dca_add_note')
                _add_use_matrix = st.toggle(
                    '启用矩阵信号（关闭则固定定投 1.0x）',
                    value=True,
                    key='dca_add_mode',
                )
                _ab1, _ab2 = st.columns([1, 5])
                with _ab1:
                    if st.button('✅ 添加', key='dca_add_confirm'):
                        if _add_name.strip():
                            if _is_gold_add:
                                _new_plan = {
                                    'name': _add_name.strip(),
                                    'code': _add_code.strip(),
                                    'platform': _add_plat.strip(),
                                    'asset_class': _add_ac,
                                    'frequency': _add_freq,
                                    'enabled': True,
                                    'note': _add_note.strip(),
                                    'unit': 'gram',
                                    'base_amount_unit': _add_base_unit,
                                    'min_unit': 1,
                                    'mode': 'matrix' if _add_use_matrix else 'fixed',
                                }
                            else:
                                _new_plan = {
                                    'name': _add_name.strip(),
                                    'code': _add_code.strip(),
                                    'platform': _add_plat.strip(),
                                    'base_amount_cny': _add_base_cny,
                                    'asset_class': _add_ac,
                                    'frequency': _add_freq,
                                    'enabled': True,
                                    'note': _add_note.strip(),
                                    'unit': 'cny',
                                    'mode': 'matrix' if _add_use_matrix else 'fixed',
                                }
                            add_plan(_data_dir, _new_plan)
                            st.session_state['dca_adding'] = False
                            st.rerun()
                        else:
                            st.warning('标的名称不能为空')
                with _ab2:
                    if st.button('取消', key='dca_add_cancel'):
                        st.session_state['dca_adding'] = False
                        st.rerun()


# ═══════════════════════════════════════════════════════════

if tab_backtest.open:
    with tab_backtest:
        st.header("定投策略回测")
        st.caption(
            "对比「固定金额定投」与「矩阵策略定投」的历史表现。"
            "相同起始日期、相同基准金额，验证市场温度计矩阵是否真正有效。"
            "权益类使用 PE×VIX/QVIX 矩阵；黄金使用 MA200乖离率×VIX 矩阵。"
        )

        from datetime import date as _date

        _TARGET_NAMES = {
            'csi300':   'CSI 300 沪深300',
            'csi_a500': '中证A500',
            'sp500':    '标普500 (^GSPC)',
            'ndx100':   '纳指100 (^NDX)',
            'gold':     '黄金 (GC=F)',
        }
        _DEFAULT_STARTS = {
            'csi300':   _date(2015, 3, 1), 'csi_a500': _date(2015, 3, 1),
            'sp500':    _date(2000, 1, 1), 'ndx100':   _date(2010, 1, 1),
            'gold':     _date(2000, 1, 1),
        }
        _MIN_DATES = {
            'csi300':   _date(2015, 3, 1), 'csi_a500': _date(2015, 3, 1),
            'sp500':    _date(1990, 1, 1), 'ndx100':   _date(2009, 10, 1),
            'gold':     _date(1990, 1, 1),
        }
        _CURRENCY = {
            'csi300': '¥', 'csi_a500': '¥',
            'sp500': '$', 'ndx100': '$', 'gold': '$',
        }

        def _make_effectiveness_scatter(points: list, currency: str = '¥'):
            """四象限散点图：X=XIRR超额(%)，Y=绝对盈亏超额(CNY)。"""
            import plotly.graph_objects as _go

            xs = [p['xirr_excess'] for p in points]
            ys = [p['pl_excess']    for p in points]
            labels = [p['label']   for p in points]

            # 坐标轴范围：覆盖所有点，两侧留 30% padding，且至少有基本空间
            max_abs_x = max((abs(x) for x in xs), default=1)
            max_abs_y = max((abs(y) for y in ys), default=1000)
            x_pad = max_abs_x * 1.4
            y_pad = max_abs_y * 1.4

            fig = _go.Figure()

            # 四象限背景色
            for x0, x1, y0, y1, color, label in [
                (0, x_pad,  0, y_pad,  'rgba(46,125,50,0.07)',  ''),   # I  右上
                (-x_pad, 0, 0, y_pad,  'rgba(255,193,7,0.07)',  ''),   # II 左上
                (-x_pad, 0, -y_pad, 0, 'rgba(211,47,47,0.07)',  ''),   # III左下
                (0, x_pad,  -y_pad, 0, 'rgba(255,152,0,0.07)',  ''),   # IV 右下
            ]:
                fig.add_shape(type='rect', x0=x0, x1=x1, y0=y0, y1=y1,
                              fillcolor=color, line_width=0, layer='below')

            # 象限标注（用 paper 坐标系，与数据范围无关，永远在角落）
            for px, py, txt, xanc, yanc in [
                (0.97, 0.97, '多投多赚 ✓', 'right', 'top'),
                (0.03, 0.97, '少投高效',   'left',  'top'),
                (0.03, 0.03, '两者皆输 ✗', 'left',  'bottom'),
                (0.97, 0.03, '多投无超额', 'right', 'bottom'),
            ]:
                fig.add_annotation(
                    x=px, y=py, text=txt, showarrow=False,
                    xref='paper', yref='paper',
                    font=dict(size=11, color='#aaa'),
                    xanchor=xanc, yanchor=yanc,
                )

            # 原点十字线
            fig.add_shape(type='line', x0=-x_pad, x1=x_pad, y0=0, y1=0,
                          line=dict(color='#ccc', width=1))
            fig.add_shape(type='line', x0=0, x1=0, y0=-y_pad, y1=y_pad,
                          line=dict(color='#ccc', width=1))

            # 散点
            colors = ['#1565c0','#c62828','#2e7d32','#f57f17','#6a1b9a']
            for i, (p, x, y, lbl) in enumerate(zip(points, xs, ys, labels)):
                fig.add_trace(_go.Scatter(
                    x=[x], y=[y], mode='markers+text',
                    text=[lbl], textposition='top center',
                    marker=dict(size=14, color=colors[i % len(colors)]),
                    name=lbl,
                    hovertemplate=(
                        f"<b>{lbl}</b><br>"
                        f"XIRR超额: {x:+.2f}%<br>"
                        f"盈亏超额: {currency}{y:+,.0f}<extra></extra>"
                    ),
                ))

            fig.update_layout(
                height=420,
                xaxis_title='XIRR 超额（矩阵 - 固定，%）',
                yaxis_title=f'绝对盈亏超额（矩阵 - 固定，{currency}）',
                showlegend=False,
                xaxis=dict(range=[-x_pad, x_pad], zeroline=False),
                yaxis=dict(range=[-y_pad, y_pad], zeroline=False),
                margin=dict(t=30, b=50),
            )
            return fig

        # ─── Controls ───────────────────────────────────────────
        bt_col1, bt_col2, bt_col3, bt_col4 = st.columns(4)
        with bt_col1:
            bt_target = st.selectbox(
                "回测标的", options=list(_TARGET_NAMES.keys()),
                format_func=lambda t: _TARGET_NAMES[t], key='bt_target',
            )
        with bt_col2:
            bt_start = st.date_input(
                "起始日期",
                value=_DEFAULT_STARTS.get(bt_target, _date(2015, 1, 1)),
                min_value=_MIN_DATES.get(bt_target, _date(2000, 1, 1)),
                max_value=_date.today() - timedelta(days=365),
                key='bt_start_date',
            )
        with bt_col3:
            bt_end = st.date_input(
                "截止日期",
                value=_date.today(),
                min_value=_MIN_DATES.get(bt_target, _date(2000, 1, 1)),
                max_value=_date.today(),
                key='bt_end_date',
                help="可截短回测区间，用于分析特定市场周期（如排除单边行情）",
            )
        with bt_col4:
            bt_freq = st.radio(
                "定投频率", options=['月频', '周频'], horizontal=True, key='bt_freq',
                help="周频使用每周一作为定投日；PE 数据为月频，同月内各周使用同一 PE 值",
            )

        bt_col4, bt_col5, bt_col6, bt_col7 = st.columns(4)
        with bt_col4:
            bt_base_amount = st.number_input(
                "每期基准金额", min_value=100.0, max_value=1_000_000.0,
                value=1000.0, step=100.0, key='bt_base_amount',
            )
        with bt_col5:
            bt_top_equity = st.number_input(
                "顶格上限（权益类）", min_value=1.0, max_value=20.0,
                value=10.0, step=0.5,
                help="矩阵'顶格'对应的实际倍数（权益类标的）",
                key='bt_top_equity',
            )
        with bt_col6:
            bt_top_gold = st.number_input(
                "顶格上限（黄金）", min_value=1.0, max_value=10.0,
                value=5.0, step=0.5,
                help="矩阵'顶格'对应的实际倍数（黄金）",
                key='bt_top_gold',
            )
        with bt_col7:
            st.markdown("<br>", unsafe_allow_html=True)
            bt_run = st.button("▶ 运行回测", type="primary", key='bt_run', use_container_width=True)
            bt_run_all = st.button("🔭 全标的对比", key='bt_run_all', use_container_width=True,
                                   help="批量跑5个标的，在散点图上对比策略有效性（约需30-60秒）")
            bt_gen_report = st.button("📄 生成回测报告", key='bt_gen_report', use_container_width=True,
                                      help="生成全标的 HTML 报告，保存到 data/reports/，可用浏览器打印为PDF")

        if bt_target == 'ndx100':
            st.info(
                "**纳指100 回测说明**：纳指历史 PE 无免费数据源，回测使用标普500 PE（Shiller）作为代理信号。"
                "纳指实际 PE 历史上高于标普（科技溢价），代理信号在科技泡沫期（2000年、2021年）偏乐观。"
                "当前实时展示仍使用 QQQ 真实 PE，本说明仅适用于回测历史数据。"
                "波动率信号使用 **VXN**（纳指专属，来源 CBOE），与实时 Market Tab 保持一致。"
            )

        if bt_target == 'gold':
            bt_gold_hedge = st.radio(
                "黄金矩阵模式",
                options=['原始矩阵（MA200乖离率×VIX）', '对冲矩阵（标普PE×VIX）'],
                index=0,
                horizontal=True,
                key='bt_gold_hedge',
                help="原始：基于黄金自身估值；对冲：基于股市估值，高PE+高VIX时多买黄金",
            )
        else:
            bt_gold_hedge = '原始矩阵（MA200乖离率×VIX）'

        st.divider()

        # ─── 日期校验 ────────────────────────────────────────────
        if bt_end <= bt_start:
            st.warning("截止日期必须晚于起始日期")

        # ─── Run ────────────────────────────────────────────────
        if bt_run:
            top_mult = bt_top_gold if bt_target == 'gold' else bt_top_equity
            _gold_hedge = (bt_target == 'gold' and '对冲矩阵' in bt_gold_hedge)
            with st.spinner(f"正在拉取 {_TARGET_NAMES[bt_target]} 历史数据并运行回测..."):
                try:
                    result = run_backtest(
                        target=bt_target,
                        start_date=bt_start.strftime('%Y-%m-%d'),
                        end_date=bt_end.strftime('%Y-%m-%d'),
                        base_amount=bt_base_amount,
                        freq='W' if bt_freq == '周频' else 'M',
                        top_multiplier=top_mult,
                        gold_hedge_mode=_gold_hedge,
                    )
                    st.session_state['bt_result'] = result
                except Exception as e:
                    st.error(f"回测运行失败: {e}")

        # ─── 全标的对比 ──────────────────────────────────────────
        if bt_run_all:
            with st.spinner("正在批量跑5个标的（约需30-60秒）..."):
                try:
                    _all_results = run_all_targets(
                        user_start_date=bt_start.strftime('%Y-%m-%d'),
                        base_amount=bt_base_amount,
                        freq='W' if bt_freq == '周频' else 'M',
                        top_multiplier_equity=bt_top_equity,
                        top_multiplier_gold=bt_top_gold,
                        end_date=bt_end.strftime('%Y-%m-%d'),
                    )
                    st.session_state['bt_all_results'] = _all_results
                except Exception as e:
                    st.error(f"全标的对比失败: {e}")

        # ─── 生成回测报告 ────────────────────────────────────
        if bt_gen_report:
            with st.spinner("正在跑全标的回测并生成报告（约需60-90秒）..."):
                try:
                    from backtest_report import generate_backtest_report
                    report_path = generate_backtest_report(
                        data_dir=os.path.dirname(csv_path),
                        start_date=bt_start.strftime('%Y-%m-%d'),
                        end_date=bt_end.strftime('%Y-%m-%d'),
                        base_amount=bt_base_amount,
                        freq='W' if bt_freq == '周频' else 'M',
                        top_multiplier_equity=bt_top_equity,
                        top_multiplier_gold=bt_top_gold,
                    )
                    st.success(f"报告已生成：`{os.path.basename(report_path)}`")
                    st.caption(f"保存路径：{report_path}　用浏览器打开后可打印为 PDF")
                    # 提供下载
                    with open(report_path, 'rb') as f:
                        st.download_button(
                            label="⬇ 下载 HTML 报告",
                            data=f.read(),
                            file_name=os.path.basename(report_path),
                            mime='text/html',
                        )
                except Exception as e:
                    st.error(f"报告生成失败: {e}")

        result = st.session_state.get('bt_result')

        if result is None:
            st.info("配置回测参数后，点击「▶ 运行回测」开始")
        else:
            fixed      = result['fixed']
            matrix     = result['matrix']
            history_df = result['history']
            cur        = _CURRENCY.get(result['target'], '¥')

            # ─── Section 1: 对比指标卡 ──────────────────────────
            st.subheader("策略对比")

            def _fmt_money(v, currency=cur):
                return f'{currency}{v:,.0f}' if v is not None else '—'

            def _fmt_pct(v):
                return f'{v:+.2f}%' if v is not None else '—'

            def _card(label, f_val, m_val, fmt_fn, higher_is_better=True):
                if f_val is not None and m_val is not None:
                    delta = m_val - f_val
                    if higher_is_better:
                        dc = '#2e7d32' if delta > 0 else ('#d32f2f' if delta < 0 else '#888')
                    else:
                        dc = '#2e7d32' if delta < 0 else ('#d32f2f' if delta > 0 else '#888')
                    delta_str = fmt_fn(delta) if callable(fmt_fn) else str(delta)
                else:
                    dc, delta_str = '#888', '—'
                return (
                    f"<div style='border:1px solid #e0e0e0;border-radius:8px;padding:14px;'>"
                    f"<div style='font-size:12px;color:#888;'>{label}</div>"
                    f"<div style='font-size:13px;color:#444;margin-top:4px;'>固定: {fmt_fn(f_val)}</div>"
                    f"<div style='font-size:13px;color:#444;'>矩阵: {fmt_fn(m_val)}</div>"
                    f"<div style='font-size:15px;font-weight:bold;color:{dc};margin-top:6px;'>"
                    f"超额: {delta_str}</div></div>"
                )

            c1, c2, c3 = st.columns(3)
            c1.markdown(_card('总投入成本',   fixed['total_cost'],   matrix['total_cost'],   _fmt_money, False), unsafe_allow_html=True)
            c2.markdown(_card('最终市值',     fixed['final_value'],  matrix['final_value'],  _fmt_money, True),  unsafe_allow_html=True)
            c3.markdown(_card('绝对盈亏',     fixed['profit_loss'],  matrix['profit_loss'],  _fmt_money, True),  unsafe_allow_html=True)

            c4, c5, c6 = st.columns(3)
            c4.markdown(_card('XIRR（年化）', fixed['xirr'],         matrix['xirr'],         _fmt_pct,   True),  unsafe_allow_html=True)
            c5.markdown(_card('最大回撤',     fixed['max_drawdown'], matrix['max_drawdown'], _fmt_pct,   False), unsafe_allow_html=True)
            c6.markdown(_card('每元成本市值', fixed['value_per_cost'], matrix['value_per_cost'],
                              lambda v: f'{v:.4f}' if v else '—', True), unsafe_allow_html=True)

            # 定投次数
            st.caption(f"定投次数：固定 {fixed['periods']} 期 / 矩阵 {matrix['periods']} 期（暂停 {fixed['periods']-matrix['periods']} 期）")

            st.divider()

            # ─── Section 2: 累计市值对比 ────────────────────────
            st.subheader("累计市值走势")

            fig_val = go.Figure()
            fig_val.add_trace(go.Scatter(x=history_df['date'], y=history_df['fixed_cum_value'],
                                         name='固定策略 市值', line=dict(color='#4ECDC4', width=2)))
            fig_val.add_trace(go.Scatter(x=history_df['date'], y=history_df['matrix_cum_value'],
                                         name='矩阵策略 市值', line=dict(color='#FF6B6B', width=2)))
            fig_val.add_trace(go.Scatter(x=history_df['date'], y=history_df['fixed_cum_cost'],
                                         name='固定策略 成本', line=dict(color='#4ECDC4', width=1, dash='dash'), opacity=0.5))
            fig_val.add_trace(go.Scatter(x=history_df['date'], y=history_df['matrix_cum_cost'],
                                         name='矩阵策略 成本', line=dict(color='#FF6B6B', width=1, dash='dash'), opacity=0.5))
            fig_val.update_layout(height=400, hovermode='x unified',
                                  legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
                                  yaxis_title=f'金额 ({cur})', margin=dict(t=40, b=40))
            st.plotly_chart(fig_val, use_container_width=True)

            # ─── Section 3: 每期倍数柱状图 ──────────────────────
            st.subheader("每期矩阵倍数 & 指数价格")

            bar_colors = [
                '#d32f2f' if m == 0
                else ('#1565c0' if m >= result['top_multiplier'] * 0.9 else '#2e7d32')
                for m in history_df['multiplier']
            ]
            fig_mult = go.Figure()
            fig_mult.add_trace(go.Bar(x=history_df['date'], y=history_df['multiplier'],
                                      name='矩阵倍数', marker_color=bar_colors, yaxis='y1', opacity=0.8))
            fig_mult.add_trace(go.Scatter(x=history_df['date'], y=history_df['price'],
                                          name='价格', line=dict(color='#FFA726', width=2), yaxis='y2'))
            fig_mult.update_layout(
                height=350,
                yaxis=dict(title='定投倍数', side='left'),
                yaxis2=dict(title=f'价格 ({cur})', side='right', overlaying='y'),
                hovermode='x unified',
                legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
                margin=dict(t=40, b=40),
            )
            st.plotly_chart(fig_mult, use_container_width=True)

            # ─── Section 4: 暂停占比饼图 + 明细表 ──────────────
            pie_col, tbl_col = st.columns([1, 2])
            with pie_col:
                st.subheader("资金利用效率")
                pause_n  = int((history_df['multiplier'] == 0).sum())
                invest_n = int((history_df['multiplier'] > 0).sum())
                fig_pie = go.Figure(go.Pie(
                    labels=['定投期', '暂停期'],
                    values=[invest_n, pause_n],
                    marker_colors=['#2e7d32', '#d32f2f'],
                    hole=0.4, textinfo='label+percent',
                ))
                fig_pie.update_layout(height=260, margin=dict(t=20, b=20))
                st.plotly_chart(fig_pie, use_container_width=True)

            with tbl_col:
                st.subheader("逐期明细")
                _vol_label = {
                    'csi300': 'QVIX', 'csi_a500': 'QVIX',
                    'ndx100': 'VXN',
                    'sp500': 'VIX', 'gold': 'VIX',
                }.get(result['target'], 'VIX/QVIX')
                show_df = history_df[[
                    'date', 'price', 'pe_or_bias', 'vol', 'raw_mult',
                    'matrix_amount', 'matrix_cum_cost', 'matrix_cum_value',
                ]].rename(columns={
                    'date': '日期', 'price': '价格',
                    'pe_or_bias': 'PE/乖离率', 'vol': _vol_label,
                    'raw_mult': '矩阵倍数',
                    'matrix_amount': '矩阵投入', 'matrix_cum_cost': '矩阵累计成本',
                    'matrix_cum_value': '矩阵累计市值',
                })
                st.dataframe(show_df, use_container_width=True, height=260, hide_index=True)

            pe_note = '纳指100使用标普500 PE作为历史代理信号，存在系统性低估风险。 | ' if result['target'] == 'ndx100' else ''
            st.caption(
                f"⚠️ {pe_note}仅供参考，不构成投资建议。"
                "历史回测不代表未来收益。XIRR 为资金加权年化收益率。"
            )

            # ─── 策略有效性散点图（单标的）──────────────────────────
            st.divider()
            st.subheader("策略有效性定位")
            _xe = (matrix['xirr'] - fixed['xirr']) if (matrix['xirr'] and fixed['xirr']) else None
            _ye = (matrix['profit_loss'] - fixed['profit_loss']) if (matrix['profit_loss'] is not None and fixed['profit_loss'] is not None) else None
            if _xe is not None and _ye is not None:
                _scatter_fig = _make_effectiveness_scatter(
                    [{'label': _TARGET_NAMES[result['target']], 'xirr_excess': _xe, 'pl_excess': _ye}],
                    cur
                )
                st.plotly_chart(_scatter_fig, use_container_width=True)
                st.caption(f"当前标的：{_TARGET_NAMES[result['target']]}，回测区间 {result['start_date']} ~ {result['end_date']}")

        # ─── 全标的对比散点图 ────────────────────────────────────
        _all_results = st.session_state.get('bt_all_results')
        if _all_results:
            st.divider()
            st.subheader("全标的策略有效性对比")
            _pts = [r for r in _all_results if r['xirr_excess'] is not None and r['pl_excess'] is not None]
            _errs = [r for r in _all_results if r.get('error')]
            if _pts:
                _cur_all = '¥'  # 全标的统一用 CNY 口径（已在回测内部换算）
                _scatter_all = _make_effectiveness_scatter(_pts, _cur_all)
                st.plotly_chart(_scatter_all, use_container_width=True)
                # Caption：各标的实际起始日期
                # 去重：黄金两条只显示一次日期
                _seen = set()
                _date_parts = []
                for r in _all_results:
                    if not r.get('error'):
                        key = (r['target'], r['actual_start'])
                        if key not in _seen:
                            _seen.add(key)
                            _date_parts.append(f"{_TARGET_NAMES.get(r['target'], r['target'])} {r['actual_start']}")
                _date_notes = ' · '.join(_date_parts)
                st.caption(f"各标的实际回测起始：{_date_notes}　截止：{bt_end.strftime('%Y-%m-%d')}　基准金额：¥{bt_base_amount:,.0f}/期　黄金显示两个点（原始/对冲矩阵）")
            if _errs:
                for r in _errs:
                    st.warning(f"⚠️ {r['label']} 回测失败：{r['error']}")

# ═══════════════════════════════════════════════════════════
# Tab 6: Quarterly
# ═══════════════════════════════════════════════════════════

if tab_quarterly.open:
    with tab_quarterly:
        st.header("Quarterly Report")
        st.caption("家庭全量资产负债表 · QoQ 净资产对比 · 财务比率")

        try:
            from quarterly_engine import (
                load_balance_sheet, available_quarters, compute_net_worth,
                compute_qoq, generate_balance_sheet_table, generate_waterfall_data,
                CATEGORY_DISPLAY,
            )
            bs_df = load_balance_sheet()
            quarters = available_quarters(bs_df)
        except Exception as e:
            st.error(f"加载 balance_sheet.csv 失败: {e}")
            st.stop()

        if not quarters:
            st.info("balance_sheet.csv 暂无数据")
        else:
            ctrl1, ctrl2 = st.columns(2)
            with ctrl1:
                q_curr = st.selectbox("当前季度", options=quarters[::-1], key='qr_curr')
            with ctrl2:
                prev_options = [q for q in quarters[::-1] if q < q_curr]
                q_prev = st.selectbox("对比季度",
                                      options=prev_options if prev_options else ['—'],
                                      key='qr_prev')
                if q_prev == '—':
                    q_prev = None

            curr = compute_net_worth(bs_df, q_curr)

            # KPI
            st.subheader("核心指标")

            # 预计算 prev 数据用于所有 KPI 的 QoQ delta
            prev_kpi = None
            if q_prev:
                try:
                    prev_kpi = compute_net_worth(bs_df, q_prev)
                except Exception:
                    prev_kpi = None

            def _fmt_money_delta(curr_v, prev_v, pct=False):
                """格式化金额型 delta 字符串。pct=True 时附加百分比。

            注意:Streamlit metric 的 delta 必须以 +/- 开头才能识别正负,
            因此不能用 ¥ 前缀。改为 "+/-1,234 元" 形式,既保留单位又能识别方向。
            """
                if prev_v is None or prev_v == 0:
                    return None
                d = curr_v - prev_v
                if pct:
                    pct_v = d / prev_v * 100
                    return f"{d:+,.0f} 元 ({pct_v:+.2f}%)"
                return f"{d:+,.0f} 元"

            def _fmt_pct_delta(curr_v, prev_v):
                """格式化百分点型 delta（适用于占比类指标）。
            同样要求以 +/- 开头。"""
                if prev_v is None:
                    return None
                d = curr_v - prev_v
                return f"{d:+.2f}pp"

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("家庭净资产", f"¥{curr['net_worth']:,.0f}",
                      delta=_fmt_money_delta(curr['net_worth'],
                                             prev_kpi['net_worth'] if prev_kpi else None,
                                             pct=True))
            k2.metric("总资产", f"¥{curr['total_assets']:,.0f}",
                      delta=_fmt_money_delta(curr['total_assets'],
                                             prev_kpi['total_assets'] if prev_kpi else None))
            k3.metric("总负债", f"¥{curr['total_liabilities']:,.0f}",
                      delta=_fmt_money_delta(curr['total_liabilities'],
                                             prev_kpi['total_liabilities'] if prev_kpi else None),
                      delta_color="inverse")  # 负债减少是好事,反向配色
            k4.metric("资产负债率", f"{curr['debt_ratio']:.1f}%",
                      delta=_fmt_pct_delta(curr['debt_ratio'],
                                           prev_kpi['debt_ratio'] if prev_kpi else None),
                      delta_color="inverse")

            k5, k6, k7, k8 = st.columns(4)
            k5.metric("金融投资占比", f"{curr['investment_ratio']:.1f}%",
                      delta=_fmt_pct_delta(curr['investment_ratio'],
                                           prev_kpi['investment_ratio'] if prev_kpi else None))
            cr = curr['current_ratio']
            cr_prev = prev_kpi['current_ratio'] if prev_kpi else None
            k6.metric("流动比率", f"{cr:.2f}" if cr else "—",
                      delta=f"{cr - cr_prev:+.2f}" if (cr and cr_prev) else None,
                      help="流动资产/流动负债")
            k7.metric("季度", q_curr)
            if q_prev:
                qoq = compute_qoq(bs_df, q_prev, q_curr)
                k8.metric("QoQ 净资产", f"¥{qoq['net_worth_delta']:+,.0f}",
                          delta=f"{qoq['net_worth_pct']:+.2f}%")

            st.divider()

            # 资产负债表
            st.subheader("资产负债表")
            asset_df, liab_df = generate_balance_sheet_table(bs_df, q_curr)

            if q_prev:
                # QoQ 并排对比模式: Q_prev vs Q_curr,按 (大类,子类,账户/项目) outer merge
                asset_prev_df, liab_prev_df = generate_balance_sheet_table(bs_df, q_prev)

                def _merge_qoq(df_prev, df_curr, prev_label, curr_label):
                    key_cols = ['大类', '子类', '账户/项目']
                    p = df_prev[key_cols + ['金额(CNY)']].rename(columns={'金额(CNY)': prev_label})
                    c = df_curr[key_cols + ['金额(CNY)']].rename(columns={'金额(CNY)': curr_label})
                    merged = pd.merge(p, c, on=key_cols, how='outer')
                    merged[prev_label] = merged[prev_label].fillna(0)
                    merged[curr_label] = merged[curr_label].fillna(0)
                    merged['变化'] = merged[curr_label] - merged[prev_label]
                    # 排序: 大类 > 子类(小计放该大类末尾) > 账户/项目
                    merged['_is_subtotal'] = merged['子类'].eq('── 小计').astype(int)
                    merged = merged.sort_values(
                        ['大类', '_is_subtotal', '子类', '账户/项目']
                    ).drop(columns='_is_subtotal').reset_index(drop=True)
                    return merged

                asset_cmp = _merge_qoq(asset_prev_df, asset_df, q_prev, q_curr)
                liab_cmp = _merge_qoq(liab_prev_df, liab_df, q_prev, q_curr)

                st.caption(f"📊 QoQ 并排对比：{q_prev} vs {q_curr}。'—' 表示该项当季不存在；新增/消失项一目了然。")

                tbl1, tbl2 = st.columns(2)

                def _fmt_cny(v):
                    return '—' if v == 0 else f"¥{v:,.0f}"

                with tbl1:
                    st.markdown("**资产端**")
                    # 显示用副本(0 替换为 '—',变化保留数字)
                    display_a = asset_cmp.copy()
                    display_a[q_prev] = display_a[q_prev].apply(_fmt_cny)
                    display_a[q_curr] = display_a[q_curr].apply(_fmt_cny)
                    st.dataframe(
                        display_a, use_container_width=True, hide_index=True,
                        column_config={
                            '变化': st.column_config.NumberColumn(format="¥%+,.0f"),
                        },
                    )
                    prev_ta = compute_net_worth(bs_df, q_prev)['total_assets']
                    curr_ta = curr['total_assets']
                    st.markdown(
                        f"**总资产: ¥{prev_ta:,.0f} → ¥{curr_ta:,.0f} "
                        f"(变化 {curr_ta - prev_ta:+,.0f})**"
                    )

                with tbl2:
                    st.markdown("**负债端**")
                    display_l = liab_cmp.copy()
                    display_l[q_prev] = display_l[q_prev].apply(_fmt_cny)
                    display_l[q_curr] = display_l[q_curr].apply(_fmt_cny)
                    st.dataframe(
                        display_l, use_container_width=True, hide_index=True,
                        column_config={
                            '变化': st.column_config.NumberColumn(format="¥%+,.0f"),
                        },
                    )
                    prev_tl = compute_net_worth(bs_df, q_prev)['total_liabilities']
                    curr_tl = curr['total_liabilities']
                    prev_nw_val = compute_net_worth(bs_df, q_prev)['net_worth']
                    curr_nw_val = curr['net_worth']
                    st.markdown(
                        f"**总负债: ¥{prev_tl:,.0f} → ¥{curr_tl:,.0f} "
                        f"(变化 {curr_tl - prev_tl:+,.0f})**"
                    )
                    st.markdown(
                        f"**净资产: ¥{prev_nw_val:,.0f} → ¥{curr_nw_val:,.0f} "
                        f"(变化 {curr_nw_val - prev_nw_val:+,.0f})**"
                    )
            else:
                # 单季模式(没有上一季可对比时)
                tbl1, tbl2 = st.columns(2)
                with tbl1:
                    st.markdown("**资产端**")
                    st.dataframe(asset_df.drop(columns=['Notes']), use_container_width=True,
                                 hide_index=True,
                                 column_config={'金额(CNY)': st.column_config.NumberColumn(format="¥%.0f")})
                    st.markdown(f"**总资产: ¥{curr['total_assets']:,.0f}**")
                with tbl2:
                    st.markdown("**负债端**")
                    st.dataframe(liab_df.drop(columns=['Notes']), use_container_width=True,
                                 hide_index=True,
                                 column_config={'金额(CNY)': st.column_config.NumberColumn(format="¥%.0f")})
                    st.markdown(f"**总负债: ¥{curr['total_liabilities']:,.0f}**")
                    st.markdown(f"**净资产: ¥{curr['net_worth']:,.0f}**")

            st.divider()

            # 瀑布图 + QoQ 对比
            if q_prev:
                st.subheader(f"净资产变化 ({q_prev} → {q_curr})")
                waterfall = generate_waterfall_data(qoq)
                fig_wf = go.Figure(go.Waterfall(
                    orientation='v',
                    measure=[d['type'] for d in waterfall],
                    x=[d['label'] for d in waterfall],
                    y=[d['value'] for d in waterfall],
                    connector={'line': {'color': '#888'}},
                    increasing={'marker': {'color': '#2e7d32'}},
                    decreasing={'marker': {'color': '#d32f2f'}},
                    totals={'marker': {'color': '#1565c0'}},
                    texttemplate='¥%{y:,.0f}',
                    textposition='outside',
                ))
                fig_wf.update_layout(height=420, margin=dict(t=40, b=60), yaxis_title='金额 (¥)')
                st.plotly_chart(fig_wf, use_container_width=True)

                st.subheader("资产结构对比")
                prev_nw = compute_net_worth(bs_df, q_prev)
                compare_rows = []
                all_cats = sorted(set(list(curr['asset_breakdown']) + list(prev_nw['asset_breakdown'])))
                for cat in all_cats:
                    compare_rows.append({
                        '大类':  CATEGORY_DISPLAY.get(cat, cat),
                        q_prev:  prev_nw['asset_breakdown'].get(cat, 0),
                        q_curr:  curr['asset_breakdown'].get(cat, 0),
                        '变化':  curr['asset_breakdown'].get(cat, 0) - prev_nw['asset_breakdown'].get(cat, 0),
                    })
                compare_df = pd.DataFrame(compare_rows)
                fig_cmp = go.Figure()
                fig_cmp.add_trace(go.Bar(name=q_prev, x=compare_df['大类'], y=compare_df[q_prev],
                                         marker_color='#90CAF9'))
                fig_cmp.add_trace(go.Bar(name=q_curr, x=compare_df['大类'], y=compare_df[q_curr],
                                         marker_color='#1565c0'))
                fig_cmp.update_layout(barmode='group', height=360,
                                       yaxis_title='金额 (¥)', margin=dict(t=40, b=40))
                st.plotly_chart(fig_cmp, use_container_width=True)

            st.caption("⚠️ 房产/车辆为估算公允价值，非精确市场价。损益表分解从 2026Q2 起可用（需 portfolio.csv 投资收益数据）。")

            # ─── 现金流分析（Q2起，需要鲨鱼记账数据）────────────
            st.divider()
            st.subheader("现金流分析")
            st.caption(f"基于鲨鱼记账 {q_curr}.csv + cashflow_log.csv 特殊现金流。债务还本按双轨制处理:净储蓄剔除本金,自由现金流保留。")

            try:
                from cashflow_engine import (
                    load_quarter_shark, compute_cashflow_summary,
                    aggregate_by_category, build_sankey_data,
                    compute_net_worth_reconciliation,
                )
                from quarterly_engine import load_cashflow_log

                data_dir = os.path.dirname(csv_path)
                shark_df = load_quarter_shark(data_dir, q_curr)

                if shark_df is None:
                    st.info(f"未找到鲨鱼记账数据：`$FAMILYFUND_DATA/鲨鱼记账/{q_curr}.csv`。"
                           f" 请从鲨鱼记账 APP 导出 {q_curr} 明细放入该路径。")
                else:
                    cf_summary = compute_cashflow_summary(shark_df)

                    # ── 核心 KPI ───────────────────────────────
                    kpi1, kpi2, kpi3, kpi4 = st.columns(4)
                    _div = cf_summary.get('investment_dividend', 0)
                    kpi1.metric("总收入", f"¥{cf_summary['income_total']:,.0f}",
                                help="生活现金流收入(工资/房租等),**不含投资分红**。"
                                     f"本季投资分红 ¥{_div:,.0f} 单独统计(见下方),"
                                     "因分红是投资体系内回报,已在 portfolio.csv 市值里体现。")
                    kpi2.metric("净储蓄率", f"{cf_summary['savings_rate']*100:.1f}%",
                                help="净储蓄 ÷ 总收入。净储蓄=收入-支出+债务还本(本金不算消耗)。")
                    kpi3.metric("自由现金流", f"¥{cf_summary['free_cashflow']:,.0f}",
                                help="收入 - 总支出(含债务还本)。反映真实可支配现金。")
                    kpi4.metric("必需支出占比",
                                f"{cf_summary['necessary_ratio']*100:.1f}%",
                                help="必需支出 ÷ (必需+可选支出)。反映消费弹性,失业时可压缩空间。")

                    # 次要指标
                    col_a, col_b, col_c = st.columns(3)
                    col_a.metric("总支出(含债务)", f"¥{cf_summary['expense_total']:,.0f}")
                    col_b.metric("债务还本", f"¥{cf_summary['debt_principal']:,.0f}",
                                 help="本金部分。利息计入支出。")
                    col_c.metric("净储蓄(净资产视角)", f"¥{cf_summary['net_savings']:,.0f}")

                    if _div > 0:
                        st.caption(
                            f"💰 本季投资分红 ¥{_div:,.0f}（券商账户内现金分红，"
                            "已含在 portfolio.csv 持仓/Cash 里，不计入上方生活现金流收入与储蓄率）。"
                        )

                    # ── 支出明细 ───────────────────────────────
                    st.markdown("##### 支出明细（按一级分类）")
                    exp_agg = aggregate_by_category(shark_df, '支出')
                    if not exp_agg.empty:
                        exp_display = exp_agg.copy()
                        exp_display['金额'] = exp_display['Amount'].apply(lambda x: f"¥{x:,.2f}")
                        exp_display['笔数'] = exp_display['Count']
                        exp_display = exp_display[['Bucket', 'Category', '金额', '笔数']]
                        exp_display.columns = ['类型', '分类', '金额', '笔数']
                        st.dataframe(exp_display, hide_index=True, use_container_width=True)

                    # ── 桑基图 ────────────────────────────────
                    st.markdown("##### 资金流向（桑基图）")
                    sankey = build_sankey_data(shark_df)
                    if sankey['values']:
                        import plotly.graph_objects as go

                        # 配色: 收益方向(净储蓄/债务还本)统一冷色柔和系,消耗方向(支出)暖色
                        def _node_color(name):
                            if '收入' in name:
                                return '#A5D6A7'  # 浅绿:收入
                            if name == '总流入':
                                return '#CFD8DC'  # 浅灰:汇聚
                            if name == '净储蓄':
                                return '#81D4FA'  # 浅蓝:储蓄(净资产+)
                            if name == '债务还本':
                                return '#80CBC4'  # 浅青:本金还款(净资产+)
                            if name == '必需支出':
                                return '#FFB74D'  # 中橙:必需消耗
                            if name == '可选支出':
                                return '#EF9A9A'  # 浅红:可选消耗
                            if name == '净支出(超支)':
                                return '#FFAB91'  # 浅橙红:超支
                            return '#E0E0E0'

                        def _link_color(target_name):
                            c = _node_color(target_name)
                            return f"rgba({int(c[1:3],16)},{int(c[3:5],16)},{int(c[5:7],16)},0.35)"

                        # 节点 label 加金额: "工资 收入<br>¥X万"
                        def _fmt_amount(v):
                            if v >= 10000:
                                return f"¥{v/10000:.1f}万"
                            return f"¥{v:,.0f}"

                        # 累加每个节点上的总流量,作为 label
                        node_totals = {}
                        for s, t, v in zip(sankey['sources'], sankey['targets'], sankey['values']):
                            node_totals[s] = node_totals.get(s, 0) + v
                            node_totals[t] = node_totals.get(t, 0) + v
                        # 中间节点的总流量被双倍计入(进+出),修正
                        hub_idx_local = sankey['nodes'].index('总流入') if '总流入' in sankey['nodes'] else None
                        if hub_idx_local is not None:
                            node_totals[hub_idx_local] = node_totals[hub_idx_local] / 2

                        node_labels = [
                            f"{name}<br>{_fmt_amount(node_totals.get(i, 0))}"
                            for i, name in enumerate(sankey['nodes'])
                        ]

                        link_colors = [_link_color(sankey['nodes'][t])
                                       for t in sankey['targets']]
                        # link label: 显示金额(常显,而非 hover)
                        link_labels = [_fmt_amount(v) for v in sankey['values']]

                        fig_sankey = go.Figure(data=[go.Sankey(
                            arrangement='snap',
                            node=dict(
                                pad=22, thickness=22,
                                line=dict(color='#37474F', width=0.5),
                                label=node_labels,
                                color=[_node_color(n) for n in sankey['nodes']],
                                hovertemplate='%{label}<extra></extra>',
                            ),
                            link=dict(
                                source=sankey['sources'],
                                target=sankey['targets'],
                                value=sankey['values'],
                                color=link_colors,
                                label=link_labels,
                                hovertemplate='%{source.label} → %{target.label}<br>¥%{value:,.0f}<extra></extra>',
                            ),
                            textfont=dict(size=13, color='#212121', family='PingFang SC, sans-serif'),
                        )])
                        fig_sankey.update_layout(
                            height=520,
                            margin=dict(t=20, b=20, l=10, r=10),
                            font=dict(size=13, color='#212121'),
                            paper_bgcolor='white',
                        )
                        st.plotly_chart(fig_sankey, use_container_width=True)
                        st.caption("绿=收入 / 灰=汇聚 / 橙=必需支出 / 红=可选支出 / 青=债务还本(净资产+) / 蓝=净储蓄(净资产+) · hover 流条可看精确金额")

                    # ── 净资产核对 ─────────────────────────────
                    if q_prev:
                        cfl_df = load_cashflow_log()
                        prev_nw_data = compute_net_worth(bs_df, q_prev)

                        # 计算季末日期(用于 portfolio 区间过滤)
                        def _q_end(q):
                            y = int(q[:4]); n = int(q[5])
                            m = n * 3
                            return pd.Timestamp(year=y, month=m, day=1) + pd.offsets.MonthEnd(0)
                        q_prev_end = _q_end(q_prev).strftime('%Y-%m-%d')
                        q_curr_end = _q_end(q_curr).strftime('%Y-%m-%d')

                        # 加载 portfolio(用于提取 Q 内 Company_Stock NCF)
                        try:
                            portfolio_df = pd.read_csv(csv_path)
                        except Exception:
                            portfolio_df = None

                        rec = compute_net_worth_reconciliation(
                            shark_df,
                            nw_prev=prev_nw_data['net_worth'],
                            nw_curr=curr['net_worth'],
                            cashflow_log=cfl_df,
                            quarter=q_curr,
                            portfolio_df=portfolio_df,
                            q_prev_end=q_prev_end,
                            q_curr_end=q_curr_end,
                        )
                        st.markdown("##### 大额现金流核对")
                        st.caption(
                            "公式：期末净资产 ≈ 期初 + 鲨鱼收入 - 鲨鱼支出（剔债务还本）"
                            " + 经营性现金流 + **SAP 归属薪酬(ESPP+RSU)** ± 资产估值变化（残差）"
                            "。**资本性流（卖车/资产置换等）单独展示但不参与预测**——它只是资产形态转换。"
                        )
                        st.caption(
                            "⚠️ **定位与局限**：这是**大额漏记的粗筛器 + 强制对账仪式**，不是精确预测。"
                            "残差是「数据漏记 + 资产估值波动」的混合体，而估值噪声量级很大"
                            "（房产 ±5% 就是几十万），**小额漏记（如一笔分红）会被噪声淹没，抓不到**。"
                            "它能抓的是「量级接近估值噪声的大额错误」（如漏记卖车 20 万），"
                            "以及「连续多季残差同向偏移」暴露的系统性漏记。单季残差绝对值不必细究。"
                        )

                        # 主表:只含经营性,直接参与预测计算
                        main_rows = [
                            ('鲨鱼收入',           f"+¥{rec['shark_income']:,.2f}"),
                            ('鲨鱼支出(剔债务还本)', f"-¥{rec['shark_expense_ex_debt']:,.2f}"),
                        ]
                        if rec['operating_inflow'] > 0:
                            main_rows.append(
                                ('鲨鱼外经营性流入(补贴/分红等)', f"+¥{rec['operating_inflow']:,.2f}")
                            )
                        if rec['operating_outflow'] > 0:
                            main_rows.append(
                                ('鲨鱼外经营性流出(大额特殊支出)', f"-¥{rec['operating_outflow']:,.2f}")
                            )
                        if rec.get('sap_vesting', 0) != 0:
                            main_rows.append(
                                ('SAP 归属薪酬(ESPP Cost_CNY + RSU FMV)',
                                 f"+¥{rec['sap_vesting']:,.2f}")
                            )
                        main_rows.extend([
                            ('—— 预测净资产变化 ——', f"¥{rec['predicted_change']:+,.2f}"),
                            ('—— 实际净资产变化 ——', f"¥{rec['nw_change']:+,.2f}"),
                            ('★ 残差(资产估值变化)',
                             f"¥{rec['residual']:+,.2f}"
                             f"  ({rec['residual_pct']*100:.2f}% 期初净资产)"),
                        ])
                        rec_table = pd.DataFrame(main_rows, columns=['项目', '金额'])
                        st.dataframe(rec_table, hide_index=True, use_container_width=True)

                        # 资本性现金流单独展示(如有)
                        if rec['capital_inflow'] > 0 or rec['capital_outflow'] > 0:
                            with st.expander(
                                f"📌 资本性现金流 (资产置换,不影响净资产)  净额 ¥{rec['capital_net']:+,.2f}",
                                expanded=False
                            ):
                                cap_rows = []
                                if rec['capital_inflow'] > 0:
                                    cap_rows.append(('资本性流入(资产变现)', f"+¥{rec['capital_inflow']:,.2f}"))
                                if rec['capital_outflow'] > 0:
                                    cap_rows.append(('资本性流出(资产购置)', f"-¥{rec['capital_outflow']:,.2f}"))
                                cap_df = pd.DataFrame(cap_rows, columns=['项目', '金额'])
                                st.dataframe(cap_df, hide_index=True, use_container_width=True)
                                st.caption(
                                    "例:卖车¥20.7万 → 资产从「车辆」转移到「现金」,"
                                    "净资产**不变**,所以不计入预测。但残差会受此影响为0,因为"
                                    "balance_sheet 已经反映了资产端的此次转移。"
                                )

                        if abs(rec['residual_pct']) < 0.02:
                            st.success(f"✅ 残差 {rec['residual_pct']*100:.2f}% < 2%，对账正常（金融资产估值波动在合理范围）")
                        elif abs(rec['residual_pct']) < 0.05:
                            st.warning(f"⚠️ 残差 {rec['residual_pct']*100:.2f}% 偏大，可能因 SAP/黄金等持仓估值大幅变化")
                        else:
                            st.error(f"❌ 残差 {rec['residual_pct']*100:.2f}% 过大，请检查数据是否完整（鲨鱼记账 / cashflow_log / balance_sheet）")

            except Exception as e:
                st.warning(f"现金流分析失败：{e}")
                import traceback
                with st.expander("错误详情"):
                    st.code(traceback.format_exc())

            # ─── PDF 导出 ────────────────────────────────────────
            st.divider()

            def _generate_quarterly_html(q_curr, curr, q_prev, qoq, asset_df, liab_df, compare_df=None):
                """季度财报 HTML 报告生成。"""
                import plotly.graph_objects as go
                import plotly.io as pio

                # ── KPI ──
                net_worth   = curr['net_worth']
                total_assets = curr['total_assets']
                total_liab   = curr['total_liabilities']
                qoq_nw = qoq['net_worth_delta'] if qoq else None
                qoq_pct = qoq['net_worth_pct'] if qoq else None

                kpi_html = f"""
            <div class="kpi-row">
              <div class="kpi"><div class="kpi-label">净资产</div>
                <div class="kpi-value">¥{net_worth:,.0f}</div>
                {'<div class="kpi-delta ' + ('pos' if qoq_nw>=0 else 'neg') + '">' + ('+' if qoq_nw>=0 else '') + f'¥{qoq_nw:,.0f} ({qoq_pct:+.1f}%)</div>' if qoq_nw is not None else ''}</div>
              <div class="kpi"><div class="kpi-label">总资产</div><div class="kpi-value">¥{total_assets:,.0f}</div></div>
              <div class="kpi"><div class="kpi-label">总负债</div><div class="kpi-value">¥{total_liab:,.0f}</div></div>
              <div class="kpi"><div class="kpi-label">资产负债率</div>
                <div class="kpi-value">{total_liab/total_assets*100:.1f}%</div></div>
            </div>"""

                # ── 资产负债表 ──
                def _df_to_html(df, title):
                    rows = ''
                    for _, row in df.iterrows():
                        vals = ''.join(f'<td>{v}</td>' for v in row.values)
                        cls = ' class="subtotal"' if '小计' in str(row.iloc[0]) else ''
                        rows += f'<tr{cls}>{vals}</tr>'
                    cols = ''.join(f'<th>{c}</th>' for c in df.columns)
                    return f'<h3>{title}</h3><table class="data-table"><thead><tr>{cols}</tr></thead><tbody>{rows}</tbody></table>'

                bs_html = _df_to_html(asset_df, '资产明细') + _df_to_html(liab_df, '负债明细')

                # ── 瀑布图（基于 qoq 数值）──
                waterfall_html = ''
                if qoq:
                    nw_prev = qoq.get('net_worth_prev', 0)
                    nw_curr = qoq.get('net_worth_curr', 0)
                    # asset_delta / liability_delta 是按类别拆分的 dict，需要求和
                    _ad = qoq.get('asset_delta', 0)
                    _ld = qoq.get('liability_delta', 0)
                    asset_d = sum(_ad.values()) if isinstance(_ad, dict) else _ad
                    liab_d  = sum(_ld.values()) if isinstance(_ld, dict) else _ld
                    fig_wf = go.Figure(go.Waterfall(
                        name='净资产变动',
                        orientation='v',
                        measure=['absolute', 'relative', 'relative', 'total'],
                        x=[q_prev, '资产变动', '负债变动', q_curr],
                        y=[nw_prev, asset_d, -liab_d, nw_curr],
                        text=[f'¥{v:,.0f}' for v in [nw_prev, asset_d, -liab_d, nw_curr]],
                        textposition='outside',
                        connector=dict(line=dict(color='#888')),
                    ))
                    fig_wf.update_layout(
                        title=f'净资产 QoQ 变动瀑布图（{q_prev} → {q_curr}）',
                        height=380, showlegend=False, margin=dict(t=50, b=40),
                    )
                    waterfall_html = f'<h2>净资产变动分析</h2>{pio.to_html(fig_wf, full_html=False, include_plotlyjs=False)}'

                # ── 资产结构对比（如果有 compare_df）──
                compare_html = ''
                if compare_df is not None and not compare_df.empty:
                    try:
                        categories = compare_df.iloc[:, 0].tolist()
                        curr_vals  = compare_df.iloc[:, 1].tolist()
                        prev_vals  = compare_df.iloc[:, 2].tolist() if compare_df.shape[1] > 2 else None
                        fig_bar = go.Figure()
                        fig_bar.add_trace(go.Bar(name=q_curr, x=categories, y=curr_vals, marker_color='#1565c0'))
                        if prev_vals:
                            fig_bar.add_trace(go.Bar(name=q_prev, x=categories, y=prev_vals, marker_color='#90caf9'))
                        fig_bar.update_layout(
                            title='资产结构对比', barmode='group', height=350,
                            margin=dict(t=50, b=40),
                        )
                        compare_html = f'<h2>资产结构对比</h2>{pio.to_html(fig_bar, full_html=False, include_plotlyjs=False)}'
                    except Exception:
                        pass

                # plotly JS
                import plotly
                plotly_js_path = os.path.join(os.path.dirname(plotly.__file__), 'package_data', 'plotly.min.js')
                if os.path.exists(plotly_js_path):
                    with open(plotly_js_path) as f_js:
                        plotly_js = f'<script>{f_js.read()}</script>'
                else:
                    plotly_js = '<script src="https://cdn.plot.ly/plotly-latest.min.js"></script>'

                html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<title>FamilyFund 季度财报 {q_curr}</title>
{plotly_js}
<style>
  body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
        max-width:1100px;margin:0 auto;padding:24px 40px;color:#333}}
  h1{{color:#1a237e;border-bottom:3px solid #1565c0;padding-bottom:10px}}
  h2{{color:#1565c0;margin-top:32px}}
  h3{{color:#444;margin-top:20px}}
  .kpi-row{{display:flex;gap:16px;margin:20px 0;flex-wrap:wrap}}
  .kpi{{background:#f5f5f5;border-radius:8px;padding:16px 20px;flex:1;min-width:160px}}
  .kpi-label{{font-size:12px;color:#888;margin-bottom:4px}}
  .kpi-value{{font-size:22px;font-weight:bold;color:#1a237e}}
  .kpi-delta.pos{{color:#2e7d32;font-size:13px}}
  .kpi-delta.neg{{color:#c62828;font-size:13px}}
  .data-table{{width:100%;border-collapse:collapse;font-size:13px;margin:8px 0 20px}}
  .data-table th{{background:#1565c0;color:white;padding:8px 10px;text-align:left}}
  .data-table td{{padding:6px 10px;border-bottom:1px solid #f0f0f0}}
  .data-table tr.subtotal td{{background:#e3f2fd;font-weight:bold}}
  .data-table tr:nth-child(even){{background:#fafafa}}
  .footer{{color:#aaa;font-size:12px;text-align:center;margin-top:40px;
            border-top:1px solid #eee;padding-top:16px}}
  @media print{{body{{padding:10px 20px}}h2{{page-break-before:always}}
    h2:first-of-type{{page-break-before:avoid}}}}
</style></head><body>
<h1>📊 FamilyFund 家庭季度财报　{q_curr}</h1>
{kpi_html}
<h2>资产负债表</h2>
{bs_html}
{waterfall_html}
{compare_html}
<div class="footer">FamilyFund　{q_curr}　仅供个人财务管理参考</div>
</body></html>"""
                return html

            col_export, _ = st.columns([1, 3])
            with col_export:
                try:
                    _cd = compare_df if (q_prev and 'compare_df' in dir()) else None
                    _qoq = qoq if q_prev else None
                    html_bytes = _generate_quarterly_html(
                        q_curr, curr, q_prev, _qoq, asset_df, liab_df, _cd
                    ).encode('utf-8')
                    fname_html = f"FamilyFund_Quarterly_{q_curr}.html"
                    st.download_button(
                        label="📄 下载季度报告 HTML",
                        data=html_bytes,
                        file_name=fname_html,
                        mime="text/html",
                        type="primary",
                    )
                    st.caption("用浏览器打开后可打印为 PDF")
                except Exception as e:
                    st.error(f"报告生成失败: {e}")

# ═══════════════════════════════════════════════════════════
# Tab 7: Planning
# ═══════════════════════════════════════════════════════════

if tab_planning.open:
    with tab_planning:
        st.header("Planning")
        st.caption("QDII定投决策 · 人生阶段支出规划 · 财务独立测算 · 储蓄率追踪")

        # ─── Section: QDII额度 + 场内溢价决策 ───
        st.subheader("🌐 QDII额度 & 场内溢价决策")
        st.caption("周内决策辅助：场外额度够不够？不够时场内怎么补？溢价请自行在集思录/东方财富核查。")

        _qdii_data_dir = os.path.dirname(csv_path)

        # ── 限额管理（可展开编辑）────────────────────────────────
        with st.expander("⚙️ 管理场外基金限额", expanded=False):
            import json as _json_qdii

            _quota_path = os.path.join(_qdii_data_dir, 'config', 'qdii_quota.json')

            def _load_quota():
                with open(_quota_path, 'r', encoding='utf-8') as _f:
                    return _json_qdii.load(_f)

            def _save_quota(data):
                import datetime as _dt_qdii
                data['_last_updated'] = _dt_qdii.date.today().isoformat()
                with open(_quota_path, 'w', encoding='utf-8') as _f:
                    _json_qdii.dump(data, _f, ensure_ascii=False, indent=2)

            _quota_cfg = _load_quota()
            _quota_funds = _quota_cfg.get('funds', [])

            st.caption(f"最后更新：{_quota_cfg.get('_last_updated', '未知')}  ·  共 {len(_quota_funds)} 只基金")

            # 列头
            _hcols = st.columns([3, 2, 2, 2, 2, 1])
            for _htxt in ['基金名称', '代码', '指数', '日限额(元)/关闭', '平台', '']:
                _hcols[['基金名称', '代码', '指数', '日限额(元)/关闭', '平台', ''].index(_htxt)].caption(_htxt)

            _INDEX_OPTIONS = ['NDX100', 'SP500']
            _edited_funds = []
            _del_idx = None

            for _qi, _qf in enumerate(_quota_funds):
                _qcols = st.columns([3, 2, 2, 2, 2, 1])
                with _qcols[0]:
                    _qname = st.text_input('名称', value=_qf.get('name', ''), key=f'qname_{_qi}', label_visibility='collapsed')
                with _qcols[1]:
                    _qcode = st.text_input('代码', value=_qf.get('code', ''), key=f'qcode_{_qi}', label_visibility='collapsed')
                with _qcols[2]:
                    _qidx = st.selectbox('指数', _INDEX_OPTIONS,
                        index=_INDEX_OPTIONS.index(_qf.get('index', 'NDX100')) if _qf.get('index') in _INDEX_OPTIONS else 0,
                        key=f'qidx_{_qi}', label_visibility='collapsed')
                with _qcols[3]:
                    _raw_limit = _qf.get('limit_cny_per_day')
                    _limit_str = '关闭' if str(_raw_limit).strip() == '关闭' else ('' if _raw_limit is None else str(int(_raw_limit)))
                    _qlimit = st.text_input('日限额', value=_limit_str, key=f'qlimit_{_qi}', label_visibility='collapsed')
                with _qcols[4]:
                    _qplatform = st.text_input('平台', value=_qf.get('platform', ''), key=f'qplat_{_qi}', label_visibility='collapsed')
                with _qcols[5]:
                    if st.button('🗑️', key=f'qdel_{_qi}', help='删除'):
                        _del_idx = _qi

                _parsed_limit = None
                if _qlimit.strip() == '关闭':
                    _parsed_limit = '关闭'
                elif _qlimit.strip():
                    try:
                        _parsed_limit = float(_qlimit.strip())
                    except ValueError:
                        _parsed_limit = None

                _edited_funds.append({**_qf, 'name': _qname, 'code': _qcode,
                                       'index': _qidx, 'limit_cny_per_day': _parsed_limit,
                                       'platform': _qplatform})

            if _del_idx is not None:
                _edited_funds.pop(_del_idx)

            st.markdown("---")
            st.markdown("**新增基金**")
            _nadd = st.columns([3, 2, 2, 2, 2])
            with _nadd[0]:
                _new_name = st.text_input('基金名称', key='qnew_name', placeholder='南方纳指100 I类')
            with _nadd[1]:
                _new_code = st.text_input('基金代码', key='qnew_code', placeholder='021000')
            with _nadd[2]:
                _new_idx = st.selectbox('指数', _INDEX_OPTIONS, key='qnew_idx')
            with _nadd[3]:
                _new_limit = st.text_input('日限额(元)/关闭', key='qnew_limit', placeholder='1000')
            with _nadd[4]:
                _new_platform = st.text_input('平台(可选)', key='qnew_platform', placeholder='南方基金APP')

            _save_col, _add_col, _ = st.columns([1, 1, 2])
            with _add_col:
                if st.button('➕ 添加', key='qadd_fund'):
                    if _new_name and _new_code:
                        _pl = None
                        if _new_limit.strip() == '关闭':
                            _pl = '关闭'
                        elif _new_limit.strip():
                            try:
                                _pl = float(_new_limit.strip())
                            except ValueError:
                                _pl = None
                        _edited_funds.append({
                            'name': _new_name, 'code': _new_code,
                            'index': _new_idx, 'limit_cny_per_day': _pl,
                            'platform': _new_platform, 'note': '',
                        })
                        st.rerun()
                    else:
                        st.warning('名称和代码不能为空')
            with _save_col:
                if st.button('💾 保存', key='qsave_quota', type='primary'):
                    _quota_cfg['funds'] = _edited_funds
                    _save_quota(_quota_cfg)
                    st.success('已保存')
                    st.rerun()

        # ── 决策主界面（Tab 加载时自动计算）────────────────────────
        from qdii_quota_engine import compute_qdii_quota_report, PREMIUM_THRESHOLD as _PT

        def _calc_qdii():
            _md = get_market_data()
            _pe_sp  = ((_md.get('pe_sp500')  or {}).get('manual_override')
                       or (_md.get('pe_sp500')  or {}).get('value'))
            _pe_ndx = ((_md.get('pe_ndx100') or {}).get('manual_override')
                       or (_md.get('pe_ndx100') or {}).get('value'))
            _vix = (_md.get('vix') or {}).get('price')
            _vxn = (_md.get('vxn') or {}).get('price')
            _ms  = lookup_multiplier(_pe_sp,  _vix, 'sp500')
            _mn  = lookup_multiplier(_pe_ndx, _vxn, 'ndx100')
            try:
                _ms = float(str(_ms).replace('x', '').replace('顶格', '2.0').replace('暂停', '0').replace('—', '1.0'))
            except (TypeError, ValueError):
                _ms = 1.0
            try:
                _mn = float(str(_mn).replace('x', '').replace('顶格', '2.0').replace('暂停', '0').replace('—', '1.0'))
            except (TypeError, ValueError):
                _mn = 1.0
            _rpt = compute_qdii_quota_report(_qdii_data_dir, _mn, _ms)
            st.session_state['qdii_report'] = _rpt
            st.session_state['qdii_mult_ndx'] = _mn
            st.session_state['qdii_mult_sp']  = _ms

        # 首次加载或强制刷新时计算
        if 'qdii_report' not in st.session_state:
            with st.spinner('计算中…'):
                _calc_qdii()

        _col_btn, _ = st.columns([1, 4])
        if _col_btn.button('🔄 刷新', key='qdii_calc'):
            with st.spinner('计算中…'):
                _calc_qdii()

        _rpt      = st.session_state['qdii_report']
        _mult_ndx = st.session_state.get('qdii_mult_ndx', 1.0)
        _mult_sp  = st.session_state.get('qdii_mult_sp',  1.0)

        for _err in _rpt.errors:
            st.warning(_err)

        st.caption(f"本周矩阵倍数：纳指 **{_mult_ndx:.1f}x** · 标普 **{_mult_sp:.1f}x**  ·  限额表更新日期：{_rpt.quota_last_updated}")

        # ── 纳指 / 标普 并排 ──
        _col_ndx, _col_sp = st.columns(2)

        def _render_index_card(col, result, title):
            with col:
                st.markdown(f"**{title}**")
                _m1, _m2, _m3 = st.columns(3)
                _m1.metric('本周目标', f'¥{result.weekly_target:,.0f}')
                _m2.metric('场外上限', f'¥{result.offmarket_capacity:,.0f}')
                _shortfall_label = f'¥{result.shortfall:,.0f}' if result.shortfall > 0 else '✅ 无缺口'
                _m3.metric('缺口', _shortfall_label)

                _thresh_pct = _PT[result.index] * 100
                st.caption(
                    f"场内 **{result.etf_code}**  ·  溢价阈值 **{_thresh_pct:.0f}%**  ·  "
                    f"请自行核查当前溢价（集思录 / 东方财富）"
                )

                if result.shortfall > 0:
                    if result.suggestion_amount > 0:
                        st.success(result.suggestion)
                    elif result.below_min_trade:
                        st.info(result.suggestion)
                    else:
                        st.warning(result.suggestion)
                else:
                    st.success(result.suggestion)

        _render_index_card(_col_ndx, _rpt.ndx, '📈 纳指100')
        _render_index_card(_col_sp, _rpt.sp, '📊 标普500')

        # ── 合成标普 / 道指追加建议 ──
        if _rpt.synthetic is not None:
            st.markdown("**🔀 合成标普 & 道指建议**")
            _syn = _rpt.synthetic
            _s1, _s2, _s3, _s4 = st.columns(4)
            _s1.metric('纳指超额量', f'¥{_syn.ndx_surplus:,.0f}')
            _s2.metric('可合成覆盖', f'¥{_syn.synthetic_coverage:,.0f}')
            _s3.metric('道指需追加', f'¥{_syn.dow_to_buy:,.0f}',
                       help='纳指超额 N 元需同时买入道指 N 元，合成 2N 元标普敞口')
            _s4.metric('道指溢价阈值', f'{_PT["DOW"]*100:.0f}%  — 请自行核查')
            if _syn.uncovered > 0:
                st.warning(_syn.suggestion)
            elif _syn.ndx_surplus > 0:
                st.info(_syn.suggestion)

        # ── 合成标普计算器 ──────────────────────────────────────────
        st.markdown("**🧮 合成标普计算器**")
        st.caption("输入本周实际投入金额，算出纳指超额量和道指应追加量。")

        try:
            from synthetic_sp import load_prepaid, compute_dow_deduct, estimate_coverage

            _calc_prepaid = load_prepaid(_qdii_data_dir)
            _calc_cfg     = _calc_prepaid['config']
            _calc_balance = _calc_prepaid['dow_prepaid'].get('balance', 0.0)

            _ci1, _ci2 = st.columns(2)
            _calc_sp_actual = _ci1.number_input(
                '本周标普类实际投入（US_Blend_Fund）',
                min_value=0.0, value=0.0, step=100.0, key='calc_sp_actual',
                help='博时/摩根/天弘标普等场外基金合计',
            )
            _calc_ndx_actual = _ci2.number_input(
                '本周纳指类实际投入（US_Growth_Fund）',
                min_value=0.0, value=0.0, step=100.0, key='calc_ndx_actual',
                help='南方/建信/大成/摩根等所有纳指基金合计',
            )

            _dd = compute_dow_deduct(
                get_market_data(), _calc_cfg,
                sp_actual=_calc_sp_actual, ndx_actual=_calc_ndx_actual,
                sp_multiplier=_mult_sp, ndx_multiplier=_mult_ndx,
            )
            _calc_cover = estimate_coverage(_calc_balance, _dd['dow_deduct'])

            _cm1, _cm2, _cm3, _cm4, _cm5 = st.columns(5)
            _cm1.metric('标普目标', f'¥{_dd["sp_target"]:,.0f}',
                        help=f'{_mult_sp:.1f}x × ¥{_calc_cfg.get("sp_target_base",2500):,.0f}')
            _cm2.metric('标普缺口', f'¥{_dd["sp_gap"]:,.0f}')
            _cm3.metric('纳指目标', f'¥{_dd["ndx_target"]:,.0f}',
                        help=f'{_mult_ndx:.1f}x × ¥{_calc_cfg.get("ndx_target_base",2500):,.0f}')
            _cm4.metric('纳指超额', f'¥{_dd["ndx_surplus"]:,.0f}',
                        help='超出纳指目标、可用于合成标普的部分')
            _cm5.metric('道指应追加', f'¥{_dd["dow_deduct"]:,.0f}',
                        help='= 纳指超额中帮标普的部分（1:1镜像）')

            if _dd['dow_deduct'] == 0:
                if _dd['sp_gap'] == 0:
                    st.info('标普已买满，无缺口，道指本周无需追加。')
                elif _dd['ndx_surplus'] == 0:
                    st.info('纳指未超额，道指本周无需追加。')
                else:
                    st.info('纳指有超额但未达到帮标普的门槛，道指本周无需追加。')
            else:
                if _calc_cover <= 0:
                    st.error(f'道指需追加 ¥{_dd["dow_deduct"]:,.0f}，预付池余额 ¥{_calc_balance:,.0f} 已不足，请尽快补仓。')
                elif _calc_cover <= 2:
                    st.warning(f'道指需追加 ¥{_dd["dow_deduct"]:,.0f}，预付池余额可覆盖约 {_calc_cover} 周，建议补仓。')
                else:
                    st.success(f'道指需追加 ¥{_dd["dow_deduct"]:,.0f}，预付池余额 ¥{_calc_balance:,.0f} 可覆盖约 {_calc_cover} 周。')

            if _dd['ndx_extra_surplus'] > 0:
                st.caption(
                    f'纳指超额中有 ¥{_dd["ndx_extra_surplus"]:,.0f} 超过帮标普额度，'
                    '记为纯纳指超配，道指不额外追加。'
                )

            # ── 预付池管理 ──
            st.markdown("**道指预付池管理**")
            _pb1, _pb2 = st.columns(2)
            with _pb1:
                st.metric('当前余额', f'¥{_calc_balance:,.0f}')
                _topup_amt = st.number_input(
                    '补仓金额（券商买入道指ETF后登记）',
                    min_value=0.0, value=5000.0, step=1000.0, key='plan_topup_amt',
                )
                if st.button('🔺 登记道指补仓', key='plan_topup'):
                    from synthetic_sp import topup_prepaid
                    from datetime import date as _dt
                    _r = topup_prepaid(_qdii_data_dir, _dt.today().strftime('%Y-%m-%d'), _topup_amt)
                    st.success(f'预付池已补至 ¥{_r["balance"]:,.0f}')
                    st.rerun()
            with _pb2:
                _consume_amt = st.number_input(
                    '本周道指抵扣金额（确认后从余额扣减）',
                    min_value=0.0, value=float(_dd['dow_deduct']), step=10.0, key='plan_consume_amt',
                )
                if st.button('✅ 确认本周道指抵扣', key='plan_consume',
                             disabled=(_consume_amt <= 0)):
                    from synthetic_sp import consume_prepaid
                    from datetime import date as _dt
                    _r = consume_prepaid(
                        _qdii_data_dir, _dt.today().strftime('%Y-%m-%d'),
                        dow_weekly=_consume_amt, sp_multiplier=_mult_sp,
                    )
                    if _r['need_topup']:
                        st.warning(f'已扣减 ¥{_r["consumed"]:,.0f}，余额 ¥{_r["balance_after"]:,.0f}，预付池将耗尽，请补仓！')
                    else:
                        st.success(f'已扣减 ¥{_r["consumed"]:,.0f}，余额 ¥{_r["balance_after"]:,.0f}')
                    st.rerun()

        except Exception as _calc_e:
            st.warning(f'合成标普计算器加载失败：{_calc_e}')

        st.divider()

        # ─── Section 7: 人生阶段规划 ───
        st.divider()
        st.subheader("人生阶段规划")

        from life_stages_engine import load_life_stages, compute_expense_curve, get_milestone_summary

        _ls_data = load_life_stages(os.path.dirname(csv_path))

        if _ls_data is None:
            st.info("未找到 life_stages.json，请在 iCloud 数据目录手动创建。")
        else:
            _SCENARIO_LABELS = {'pessimistic': '悲观', 'base': '基准', 'optimistic': '乐观'}
            _SCENARIO_COLORS = {
                'pessimistic': '#EF5350',
                'base':        '#42A5F5',
                'optimistic':  '#66BB6A',
            }
            _MS_COLORS = {
                'early_childhood':  '#FF8A65',
                'k12_education':    '#FFB300',
                'higher_education': '#AB47BC',
                'property':         '#26A69A',
                'retirement_self':  '#78909C',
            }
            _MS_NAMES = {
                'early_childhood':  '早期养育',
                'k12_education':    'K12教育',
                'higher_education': '高等教育',
                'property':         '置业',
                'retirement_self':  '退休',
            }

            # 全局情景切换
            _ls_scenario = st.radio(
                '情景', options=['base', 'pessimistic', 'optimistic'],
                format_func=lambda x: _SCENARIO_LABELS[x],
                horizontal=True, key='ls_scenario',
            )

            # 计算三种情景的曲线
            _curve    = compute_expense_curve(_ls_data, _ls_scenario)
            _curve_b  = compute_expense_curve(_ls_data, 'base')
            _curve_p  = compute_expense_curve(_ls_data, 'pessimistic')
            _curve_o  = compute_expense_curve(_ls_data, 'optimistic')

            # 堆叠柱状图（当前情景，展望40年）
            _cur_year = date.today().year
            _years_show = list(range(_cur_year, _cur_year + 41))
            _ms_ids = [ms['id'] for ms in _ls_data.get('milestones', []) if ms.get('enabled', True)]

            _fig_ls = go.Figure()
            for _ms_id in _ms_ids:
                _vals = [_curve.get(y, {}).get('components', {}).get(_ms_id, 0) / 10000 for y in _years_show]
                _fig_ls.add_trace(go.Bar(
                    x=_years_show, y=_vals,
                    name=_MS_NAMES.get(_ms_id, _ms_id),
                    marker_color=_MS_COLORS.get(_ms_id, '#888'),
                ))
            _fig_ls.update_layout(
                barmode='stack', height=380,
                yaxis_title='年支出（万CNY）',
                legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
                margin=dict(t=40, b=40),
                hovermode='x unified',
            )
            st.plotly_chart(_fig_ls, use_container_width=True)

            # 各里程碑配置一览
            with st.expander("各里程碑配置", expanded=False):
                for ms in _ls_data.get('milestones', []):
                    _mc1, _mc2, _mc3 = st.columns([2, 3, 2])
                    with _mc1:
                        st.markdown(f"**{ms['name']}**")
                    with _mc2:
                        st.caption(get_milestone_summary(_ls_data, _ls_scenario, ms['id']))
                    with _mc3:
                        _sc_sel = ms.get('selected', 'base')
                        st.caption(f"当前档位：{_SCENARIO_LABELS.get(_sc_sel, _sc_sel)}")

            # 对 FI 的影响（三种情景对比）
            st.markdown("**对财务独立的影响**")
            from fi_engine import load_fi_config, compute_fi_target, compute_years_to_fi
            import math as _math_ls
            _fi_cfg_ls  = load_fi_config(os.path.dirname(csv_path))
            _cur_assets = float(fund_nav_df.iloc[-1]['Total_Value']) if not fund_nav_df.empty else 0.0
            _monthly_sav_ls = _fi_cfg_ls['monthly_income_cny'] * _fi_cfg_ls['monthly_savings_target_pct']

            _fi_rows = []
            for _sc, _sc_label in _SCENARIO_LABELS.items():
                _sc_curve = {'pessimistic': _curve_p, 'base': _curve_b, 'optimistic': _curve_o}[_sc]
                # 用当前年支出作为 FI 目标支出（含里程碑）
                _this_year_exp = _sc_curve.get(_cur_year, {}).get('total', 0)
                if _this_year_exp <= 0:
                    _this_year_exp = _fi_cfg_ls['annual_expense_target_cny']
                _fi_tgt = compute_fi_target(_this_year_exp, _fi_cfg_ls['withdrawal_rate'])
                _yrs    = compute_years_to_fi(_cur_assets, _fi_tgt, _monthly_sav_ls, _fi_cfg_ls['expected_annual_return'])
                if _yrs == 0:
                    _yr_str = '已达标'
                elif _yrs is None:
                    _yr_str = '100年内不达标'
                else:
                    _yr_str = f"{_cur_year + _math_ls.ceil(_yrs)}年（{_yrs:.1f}年后）"
                _fi_rows.append({
                    '情景':         _sc_label,
                    '当年总支出':   f"¥{_this_year_exp/10000:.1f}万",
                    'FI目标资产':   f"¥{_fi_tgt/10000:.0f}万",
                    '预计达标':     _yr_str,
                })
            st.dataframe(pd.DataFrame(_fi_rows), use_container_width=True, hide_index=True)
            st.caption("FI目标基于当年（含里程碑）总支出计算，随情景变化。里程碑金额已含通胀调整。")

        # ─── Section 8: 财务独立测算 + 储蓄率 ───
        st.divider()
        st.subheader("财务独立 & 储蓄率")

        from fi_engine import (
            load_fi_config, save_fi_config,
            compute_fi_target, compute_years_to_fi, fi_sensitivity,
            compute_monthly_savings, compute_savings_rate,
        )
        import math as _math

        _fi_cfg = load_fi_config(_data_dir if '_data_dir' in dir() else os.path.dirname(csv_path))
        _fi_data_dir = os.path.dirname(csv_path)

        # ── 配置区 ──
        with st.expander("⚙ 配置参数", expanded=False):
            _fc1, _fc2, _fc3 = st.columns(3)
            with _fc1:
                _fi_income   = st.number_input(
                    '税后月收入（CNY）',
                    value=int(_fi_cfg['monthly_income_cny']), min_value=0, step=1000, key='fi_income',
                    help="广义总收入年化平摊：(固定工资×12 + 年终奖 + RSU年度归属市值) ÷ 12。用于计算实际储蓄率分母。",
                )
                _fi_expense  = st.number_input('年度生活支出目标（CNY）', value=int(_fi_cfg['annual_expense_target_cny']), min_value=0, step=10000, key='fi_expense')
            with _fc2:
                _fi_return   = st.number_input(
                    '预期年化收益率（%）',
                    value=float(_fi_cfg['expected_annual_return']*100),
                    min_value=0.0, max_value=20.0, step=0.5, key='fi_return',
                    help=(
                        "建议填**实际收益率**（名义收益率 - 你预期的长期通胀），而非名义收益率。\n\n"
                        "示例：若预期组合名义年化 7%，长期通胀 3%，则填 4%。\n\n"
                        "参考：中国 M2 长期增速约 8-10%，CPI 约 2-3%，资产收益率需高于 M2 增速才能跑赢货币稀释。"
                    ),
                )
                _fi_withdraw = st.number_input(
                    '安全提款率（%）',
                    value=float(_fi_cfg['withdrawal_rate']*100),
                    min_value=1.0, max_value=10.0, step=0.5, key='fi_withdraw',
                    help=(
                        "4% 法则来自 Trinity Study（1998），基于美国股债60/40组合、30年退休期。\n\n"
                        "**对中国投资者的调整建议：**\n"
                        "- 退休期 >30 年（如40岁退休）→ 用 3% 或 3.5%\n"
                        "- M2 超发 / 人民币长期贬值风险 → 偏保守用 3%\n"
                        "- 有房租、养老金等其他收入来源 → 可适当放宽\n\n"
                        "实质含义：3% → 需33倍年支出；3.5% → 28倍；4% → 25倍。"
                    ),
                )
            with _fc3:
                _fi_sav_tgt = st.number_input(
                    '目标储蓄率（%）',
                    value=float(_fi_cfg['monthly_savings_target_pct']*100),
                    min_value=0.0, max_value=100.0, step=5.0, key='fi_sav_tgt',
                    help="每月储蓄目标占月收入的比例。用于储蓄率柱状图的目标虚线，同时自动推算 FI 测算的月供（月收入 × 目标储蓄率）。",
                )
                # 自动计算，展示给用户确认
                _fi_monthly_sav_auto = int(_fi_income * _fi_sav_tgt / 100)
                st.metric('月储蓄额（自动）', f"¥{_fi_monthly_sav_auto:,}", help="= 税后月收入 × 目标储蓄率，用于 FI 测算")

            if st.button('💾 保存配置', key='fi_save'):
                save_fi_config(_fi_data_dir, {
                    'monthly_income_cny':         _fi_income,
                    'monthly_savings_target_pct': _fi_sav_tgt / 100,
                    'annual_expense_target_cny':  _fi_expense,
                    'withdrawal_rate':            _fi_withdraw / 100,
                    'expected_annual_return':     _fi_return / 100,
                })
                st.success('已保存')
                st.rerun()

        # ── 财务独立测算 ──
        _fi_target      = compute_fi_target(_fi_cfg['annual_expense_target_cny'], _fi_cfg['withdrawal_rate'])
        _current_assets = float(fund_nav_df.iloc[-1]['Total_Value']) if not fund_nav_df.empty else 0.0
        _monthly_sav_fi = _fi_cfg['monthly_income_cny'] * _fi_cfg['monthly_savings_target_pct']

        # 其他资产 toggle
        _tog1, _tog2 = st.columns([1, 3])
        with _tog1:
            _show_other = st.toggle('含其他资产', value=False, key='fi_show_other',
                                    help="叠加未纳入基金的资产（房产、公积金等）查看完整 FI 进度")
        with _tog2:
            _other_assets = st.number_input(
                '其他资产估值（CNY）', value=int(_fi_cfg.get('other_assets_cny', 0)),
                min_value=0, step=100000, key='fi_other_assets',
                label_visibility='visible',
            ) if _show_other else 0

        _total_assets   = _current_assets + (_other_assets if _show_other else 0)
        _fi_progress    = min(_current_assets / _fi_target, 1.0) if _fi_target > 0 else 0.0
        _fi_progress_total = min(_total_assets / _fi_target, 1.0) if _fi_target > 0 else 0.0
        _years          = compute_years_to_fi(_current_assets, _fi_target, _monthly_sav_fi, _fi_cfg['expected_annual_return'])
        _years_total    = compute_years_to_fi(_total_assets,   _fi_target, _monthly_sav_fi, _fi_cfg['expected_annual_return'])

        def _year_str(y):
            if y == 0:   return '已达标 🎉'
            if y is None: return '100年内不达标'
            return f"{date.today().year + _math.ceil(y)}年（{y:.1f}年后）"

        _kc1, _kc2, _kc3 = st.columns(3)
        with _kc1: st.metric('FI 目标资产', f"¥{_fi_target:,.0f}")
        with _kc2: st.metric('基金资产',    f"¥{_current_assets:,.0f}")
        with _kc3:
            if _show_other:
                st.metric('含其他资产合计', f"¥{_total_assets:,.0f}",
                          delta=f"+¥{_other_assets:,.0f} 其他资产")
            else:
                st.metric('完成进度', f"{_fi_progress*100:.1f}%")

        # 进度条
        st.caption("基金资产进度")
        st.progress(_fi_progress)
        if _show_other:
            st.caption(f"含其他资产进度（{_fi_progress_total*100:.1f}%）")
            st.progress(_fi_progress_total)

        _ya1, _ya2 = st.columns(2)
        with _ya1: st.metric('预计达标（仅基金）',   _year_str(_years))
        if _show_other:
            with _ya2: st.metric('预计达标（含其他）', _year_str(_years_total))

        st.caption(
            f"FI目标 = 年支出 ÷ 提款率 = ¥{_fi_cfg['annual_expense_target_cny']:,.0f} ÷ {_fi_cfg['withdrawal_rate']*100:.1f}% = ¥{_fi_target:,.0f}。"
            f" 预期收益率 {_fi_cfg['expected_annual_return']*100:.1f}% 为**实际收益率**（已扣通胀），"
            f"名义收益率请在此基础上加上你预期的长期通胀（参考：M2长期增速约8-10%，CPI约2-3%）。"
        )

        # 敏感性分析（以当前有效资产为基准）
        _sens = fi_sensitivity(_total_assets, _fi_target, _monthly_sav_fi, _fi_cfg['expected_annual_return'])
        _sens_rows = []
        for s in _sens:
            _sens_rows.append({
                '情景':     s['label'],
                '年化收益': f"{s['annual_return']*100:.1f}%",
                '月储蓄':   f"¥{s['monthly_savings']:,.0f}",
                '所需年数': f"{s['years']:.1f}年" if s['years'] is not None else '100年+',
                '达标年份': str(s['target_year']) if s['target_year'] else '—',
            })
        st.dataframe(pd.DataFrame(_sens_rows), use_container_width=True, hide_index=True)

        # ── 储蓄率追踪 ──
        st.divider()
        st.subheader("储蓄率追踪")

        _monthly_savings_map = compute_monthly_savings(raw_df)
        _savings_rate_map    = compute_savings_rate(_monthly_savings_map, _fi_cfg['monthly_income_cny'])
        _sav_target          = _fi_cfg['monthly_savings_target_pct']

        if _savings_rate_map:
            _months = sorted(_savings_rate_map.keys())[-12:]  # 最近12个月
            _rates  = [_savings_rate_map[m] * 100 for m in _months]
            _amounts = [_monthly_savings_map.get(m, 0) for m in _months]
            _avg_rate = sum(_rates) / len(_rates) if _rates else 0

            _sc1, _sc2, _sc3 = st.columns(3)
            with _sc1: st.metric('滚动平均储蓄率', f"{_avg_rate:.1f}%")
            with _sc2: st.metric('目标储蓄率',     f"{_sav_target*100:.0f}%")
            with _sc3: st.metric('达标月数',       f"{sum(1 for r in _rates if r >= _sav_target*100)}/{len(_rates)} 个月")

            # 柱状图
            _bar_colors = ['#2e7d32' if r >= _sav_target * 100 else '#d32f2f' for r in _rates]
            _fig_sav = go.Figure()
            _fig_sav.add_trace(go.Bar(
                x=_months, y=_rates,
                marker_color=_bar_colors,
                name='储蓄率',
                text=[f'¥{a:,.0f}' for a in _amounts],
                textposition='outside',
            ))
            _fig_sav.add_hline(
                y=_sav_target * 100,
                line_dash='dash', line_color='#FFA726',
                annotation_text=f'目标 {_sav_target*100:.0f}%',
            )
            _fig_sav.update_layout(
                height=320, yaxis_title='储蓄率 (%)',
                yaxis=dict(range=[0, max(max(_rates) * 1.2, _sav_target * 120)]),
                margin=dict(t=30, b=40),
            )
            st.plotly_chart(_fig_sav, use_container_width=True)
            st.caption("储蓄率 = Cash 行正 NCF / 税后月收入。绿色 = 达标，红色 = 未达标。ESPP/RSU 不计入。")
        else:
            st.info("暂无 Cash 入金记录，储蓄率将在首次外部入金后自动计算。")


# ═══════════════════════════════════════════════════════════
# Tab 9 — Research
# ═══════════════════════════════════════════════════════════

if tab_research.open:
    with tab_research:
        _rl_data_dir = os.path.dirname(csv_path)
        _rl_reports_dir = get_reports_dir(_rl_data_dir)

        if not os.path.isdir(_rl_reports_dir):
            st.warning(f"未找到研报库目录：{_rl_reports_dir}\n\n请设置环境变量 `FINANCE_REPORTS_DIR` 或确认 `Finance Reports/` 目录与 data/ 同级。")
        else:
            # 手动刷新按钮（清除文件系统缓存，立即看到新增/修改的研报）
            if st.button("🔄 刷新研报库", key='rl_refresh', help='清除缓存，扫描最新文件'):
                _rl_load_ticker_map.clear()
                _rl_list_tickers.clear()
                _rl_list_files.clear()
                _rl_read_md.clear()
                _rl_load_decisions.clear()
                st.rerun()

            _rl_tickers = _rl_list_tickers(_rl_reports_dir)

            # ── 顶部：决策与仓位汇总表 ──
            _rl_summary = get_position_summary(_rl_reports_dir, raw_df=raw_df)

            # 个股池占用统计（仅 tier ∈ {核心, 卫星} 的已持仓）
            _pool_used_cny = sum(
                (r['current_position_cny'] or 0) for r in _rl_summary
                if r.get('tier') in ('核心', '卫星') and r.get('current_position_cny')
            )
            _pool_target_cny = 350_000.0  # P6 (2026-05-23 调整：30万→35万)
            _pool_remaining = _pool_target_cny - _pool_used_cny

            # 池占用进度条头
            st.markdown(
                f"### 📊 个股池占用：**¥{_pool_used_cny:,.0f}** / ¥{_pool_target_cny:,.0f}　"
                f"（{_pool_used_cny/_pool_target_cny*100:.1f}%，剩余弹药 ¥{_pool_remaining:,.0f}）"
            )
            st.progress(min(_pool_used_cny / _pool_target_cny, 1.0))

            with st.expander(f"📋 决策与仓位汇总表（{len(_rl_summary)} 个标的）", expanded=True):
                import pandas as _pd
                _rl_table_rows = []
                for _r in _rl_summary:
                    if not _r['evaluated']:
                        _rl_decision_str = "❓ 未评估"
                    else:
                        _rl_decision_str = format_decision_badge(_r)
                    _cur_pct = _r.get('current_position_pct')
                    _cur_cny = _r.get('current_position_cny')
                    _pool_pct = _r.get('pool_pct')

                    if _cur_cny is not None:
                        _cur_str = f"¥{_cur_cny/10000:.1f}万"
                    else:
                        _cur_str = "—"

                    if _pool_pct is not None:
                        _pool_str = f"{_pool_pct*100:.1f}%"
                    else:
                        _pool_str = "—"

                    # 拉取位置数据（PB/PE 5 年分位 / 价格分位）— 缓存 7 天
                    _pos = None
                    _yf_sym = _r.get('yf_symbol', '')
                    if _yf_sym:
                        try:
                            _pos = get_position_data(_yf_sym, force_refresh=False)
                        except Exception:
                            _pos = None

                    # 格式化位置列
                    if _pos is None:
                        _pe_str, _pb_str, _pos_str = "—", "—", "—"
                        _pe_pct_val, _pb_pct_val = None, None
                        _long_ref_vs_med = None
                    elif _pos['market'] == 'A':
                        _pe = _pos.get('current_pe_ttm')
                        _pb = _pos.get('current_pb')
                        _pe_pct = _pos.get('pe_pct_5y')
                        _pb_pct = _pos.get('pb_pct_5y')
                        _pe_str = f"{_pe:.1f} ({_pe_pct:.0f}%)" if _pe and _pe_pct is not None else "—"
                        _pb_str = f"{_pb:.2f} ({_pb_pct:.0f}%)" if _pb and _pb_pct is not None else "—"
                        _pos_str = ""  # A 股用 PE/PB 分位足够
                        _pe_pct_val, _pb_pct_val = _pe_pct, _pb_pct
                        _long_ref_vs_med = None  # A 股不用 eniu
                    else:  # HK
                        _pe = _pos.get('current_pe_ttm')
                        _pb = _pos.get('current_pb')
                        _price_pct = _pos.get('price_pct_5y')
                        _from_high = _pos.get('pct_from_high')
                        _pe_str = f"{_pe:.1f}" if _pe else "—"
                        _pb_str = f"{_pb:.2f}" if _pb else "—"
                        _pos_str = f"{_price_pct:.0f}% (距高 {_from_high:.0f}%)" if _price_pct is not None and _from_high is not None else "—"
                        # 长期参考偏离值（用于颜色高亮）
                        _eniu_pb_med = _pos.get('eniu_pb_median')
                        if _pb and _eniu_pb_med:
                            _long_ref_vs_med = (_pb / _eniu_pb_med - 1) * 100
                        else:
                            _long_ref_vs_med = None
                        _pe_pct_val = _price_pct  # 港股用价格分位代理
                        _pb_pct_val = _price_pct

                    _rl_table_rows.append({
                        "标的": _r['folder'],
                        "档位": _r.get('tier', '') or "—",
                        "决策": _rl_decision_str,
                        "目标仓位": _r['target_position'] or "—",
                        "当前持仓": _cur_str,
                        "占池比": _pool_str,
                        "PE (分位)": _pe_str,
                        "PB (分位)": _pb_str,
                        # 隐藏字段（用于 styler 颜色判断；数据帧不显示但 styler 能用）
                        "_pe_pct": _pe_pct_val,
                        "_pb_pct": _pb_pct_val,
                        "_long_vs_med": _long_ref_vs_med,
                    })
                _rl_summary_df = _pd.DataFrame(_rl_table_rows)

                # 极端值高亮：基于隐藏列 _pe_pct / _pb_pct / _long_vs_med
                def _color_pct(row):
                    """根据分位返回每个单元格的样式列表（与 row 列对齐）。"""
                    styles = [''] * len(row)
                    cols = list(row.index)
                    # PE 分位
                    pp = row.get('_pe_pct')
                    if pp is not None and 'PE (分位)' in cols:
                        idx = cols.index('PE (分位)')
                        if pp >= 90:
                            styles[idx] = 'background-color: #ffcdd2'  # 红
                        elif pp >= 70:
                            styles[idx] = 'background-color: #fff9c4'  # 黄
                        elif pp <= 30:
                            styles[idx] = 'background-color: #c8e6c9'  # 绿
                    pp = row.get('_pb_pct')
                    if pp is not None and 'PB (分位)' in cols:
                        idx = cols.index('PB (分位)')
                        if pp >= 90:
                            styles[idx] = 'background-color: #ffcdd2'
                        elif pp >= 70:
                            styles[idx] = 'background-color: #fff9c4'
                        elif pp <= 30:
                            styles[idx] = 'background-color: #c8e6c9'
                    return styles

                # 隐藏 _xxx 列再渲染
                _display_df = _rl_summary_df.drop(columns=[c for c in _rl_summary_df.columns if c.startswith('_')])
                _styled = _rl_summary_df.style.apply(_color_pct, axis=1).hide(
                    axis='columns', subset=[c for c in _rl_summary_df.columns if c.startswith('_')]
                )
                st.dataframe(
                    _styled,
                    hide_index=True,
                    use_container_width=True,
                    column_config={
                        "标的": st.column_config.TextColumn(width="medium"),
                        "档位": st.column_config.TextColumn(width="small"),
                        "决策": st.column_config.TextColumn(width="small"),
                        "目标仓位": st.column_config.TextColumn(width="small"),
                        "当前持仓": st.column_config.TextColumn(width="small"),
                        "占池比": st.column_config.TextColumn(width="small"),
                        "PE (分位)": st.column_config.TextColumn(width="small", help="A 股：当前 PE(TTM) + 5 年分位（颜色：🔴≥90% 🟡≥70% 🟢≤30%）；港股：仅当前 PE"),
                        "PB (分位)": st.column_config.TextColumn(width="small", help="A 股：当前 PB + 5 年分位（颜色规则同上）；港股：仅当前 PB（详细位置见右侧芒格信号面板）"),
                    },
                )
                st.caption(
                    "ℹ️ **目标仓位**为绝对金额（万元）；"
                    "**占池比** = 当前持仓 / 个股池总额度（35 万）；"
                    "**档位**：核心仓 5-7 万 × 2-3 个 + 卫星仓 2-4 万 × 3-5 个；"
                    "**分位颜色**：🟢≤30% 机会；🟡≥70% 偏高；🔴≥90% 极高；"
                    "**详细位置/触发条件/芒格信号** → 在左下选标的，右侧顶部信号面板查看；"
                    "**数据缓存 7 天**。"
                )

            # ── E1：待行动清单 + 偏差柱状图 ──
            _rl_actions = get_pool_action_list(_rl_reports_dir, raw_df=raw_df)
            if _rl_actions:
                with st.expander(f"🎯 待行动清单（{len(_rl_actions)} 个池内标的）", expanded=False):
                    # 偏差柱状图（横向，每个标的一条）
                    import plotly.graph_objects as _go
                    _names = [a['folder'] for a in _rl_actions]
                    _curs = [a['current_cny']/10000 for a in _rl_actions]
                    _targets_mid = [(a['target_low']+a['target_high'])/2/10000 for a in _rl_actions]
                    _gaps = [(a['gap_low']+a['gap_high'])/2/10000 for a in _rl_actions]

                    _fig = _go.Figure()
                    _fig.add_trace(_go.Bar(
                        name='当前持仓', y=_names, x=_curs, orientation='h',
                        marker_color='#1f77b4', text=[f"{v:.2f}万" for v in _curs],
                        textposition='inside',
                    ))
                    _fig.add_trace(_go.Bar(
                        name='差距（待加/超配）', y=_names, x=_gaps, orientation='h',
                        marker_color=['#2ca02c' if g > 0 else '#d62728' for g in _gaps],
                        text=[f"{v:+.2f}万" for v in _gaps],
                        textposition='inside',
                    ))
                    _fig.update_layout(
                        barmode='stack', height=max(280, len(_rl_actions)*55),
                        xaxis_title='万元', yaxis_title='', showlegend=True,
                        margin=dict(l=10, r=10, t=30, b=30),
                        title='当前持仓 vs 目标 — 绿色=待加仓，红色=超配',
                    )
                    st.plotly_chart(_fig, use_container_width=True)

                    # 行动清单表
                    _action_rows = []
                    for a in _rl_actions:
                        if a['target_low'] == a['target_high']:
                            _tgt_str = f"{a['target_low']/10000:.0f}万"
                        else:
                            _tgt_str = f"{a['target_low']/10000:.0f}-{a['target_high']/10000:.0f}万"
                        if a['gap_low'] == a['gap_high']:
                            _gap_str = f"{a['gap_low']/10000:+.2f}万"
                        else:
                            _gap_str = f"{a['gap_low']/10000:+.2f} ~ {a['gap_high']/10000:+.2f}万"
                        _status_emoji = {'待加仓': '🟢', '已达标': '✅', '超配': '⚠️'}.get(a['status'], '')
                        _action_rows.append({
                            '标的': a['folder'],
                            '档位': a['tier'],
                            '目标': _tgt_str,
                            '当前': f"{a['current_cny']/10000:.2f}万",
                            '差距': _gap_str,
                            '状态': f"{_status_emoji} {a['status']}",
                            '节奏': a['pace'],
                        })
                    _action_df = _pd.DataFrame(_action_rows)
                    st.dataframe(
                        _action_df, hide_index=True, use_container_width=True,
                        column_config={
                            '标的': st.column_config.TextColumn(width="medium"),
                            '档位': st.column_config.TextColumn(width="small"),
                            '目标': st.column_config.TextColumn(width="small"),
                            '当前': st.column_config.TextColumn(width="small"),
                            '差距': st.column_config.TextColumn(width="medium"),
                            '状态': st.column_config.TextColumn(width="small"),
                            '节奏': st.column_config.TextColumn(width="large"),
                        },
                    )

            # ── E2-A：风格暴露聚合 ──
            _rl_style_exp = get_style_exposure(_rl_reports_dir, raw_df=raw_df)
            if _rl_style_exp['pool_by_style_target']:
                with st.expander("🎨 风格暴露（个股池内，不穿透 ETF）", expanded=False):
                    # 当前 vs 目标 对比柱状图
                    _styles_all = sorted(set(
                        list(_rl_style_exp['pool_by_style'].keys()) +
                        list(_rl_style_exp['pool_by_style_target'].keys())
                    ))
                    _cur_v = [_rl_style_exp['pool_by_style'].get(s, 0) / 10000 for s in _styles_all]
                    _tgt_v = [_rl_style_exp['pool_by_style_target'].get(s, 0) / 10000 for s in _styles_all]

                    import plotly.graph_objects as _go
                    _fig2 = _go.Figure()
                    _fig2.add_trace(_go.Bar(
                        name='当前', x=_styles_all, y=_cur_v,
                        marker_color='#1f77b4', text=[f"{v:.1f}万" for v in _cur_v],
                    ))
                    _fig2.add_trace(_go.Bar(
                        name='目标', x=_styles_all, y=_tgt_v,
                        marker_color='#ff7f0e', text=[f"{v:.1f}万" for v in _tgt_v],
                    ))
                    _fig2.update_layout(
                        barmode='group', height=380, xaxis_title='风格', yaxis_title='万元',
                        margin=dict(l=10, r=10, t=30, b=30),
                        title='个股池风格暴露 — 当前 vs 目标',
                    )
                    st.plotly_chart(_fig2, use_container_width=True)

                    # 风格预警（按总资产 5% 阈值，A5 软约束）
                    _total_assets = raw_df[raw_df['Date'] == raw_df['Date'].max()]['Total_Value'].sum()
                    _warn_threshold = _total_assets * 0.05
                    _warnings = []
                    for s, v in _rl_style_exp['pool_by_style_target'].items():
                        if v > _warn_threshold:
                            _warnings.append(
                                f"⚠️ **{s}** 目标暴露 ¥{v/10000:.1f}万 "
                                f"({v/_total_assets*100:.1f}% 总资产) > 5% 阈值"
                            )
                    if _warnings:
                        for w in _warnings:
                            st.warning(w)
                    else:
                        st.success("✅ 所有风格暴露均在 5% 总资产阈值内")

                    st.caption(
                        "ℹ️ **轻量版（E2-A）**：仅按 decisions.json 的 style 字段聚合个股池内暴露。"
                        "红利低波 ETF 等风格 ETF 不在此视图内（需 ETF 穿透分析，未来可扩展为 E2-B）。"
                        "**预警阈值**：单一风格目标暴露 > 5% 总资产 → ⚠️"
                    )

            # ── 布局：左 30% 标的列表 | 右 70% 文档区 ──
            _rl_col_left, _rl_col_right = st.columns([3, 7])

            # 一次性加载决策映射，左/右列共用
            _rl_decisions_data = _rl_load_decisions(_rl_reports_dir)

            with _rl_col_left:
                st.markdown("#### 🔴 持仓中")
                for _rl_folder in _rl_tickers.get('持仓', []):
                    _rl_d = _rl_decisions_data.get(_rl_folder, {}).get('current')
                    _rl_label = f"{_rl_folder}　{format_decision_badge(_rl_d)}"
                    if st.button(_rl_label, key=f'rl_h_{_rl_folder}', use_container_width=True):
                        st.session_state['rl_selected'] = _rl_folder

                st.markdown("#### 👁 观察中")
                for _rl_folder in _rl_tickers.get('观察', []):
                    _rl_d = _rl_decisions_data.get(_rl_folder, {}).get('current')
                    _rl_label = f"{_rl_folder}　{format_decision_badge(_rl_d)}"
                    if st.button(_rl_label, key=f'rl_w_{_rl_folder}', use_container_width=True):
                        st.session_state['rl_selected'] = _rl_folder

            with _rl_col_right:
                # 处理持仓 Tab 联动跳转
                if 'research_target' in st.session_state:
                    st.session_state['rl_selected'] = st.session_state.pop('research_target')
                _rl_selected = st.session_state.get('rl_selected')

                if not _rl_selected:
                    st.info("← 从左侧选择标的查看研报")
                else:
                    st.markdown(f"## {_rl_selected}")

                    # ── 决策横幅 ──
                    _rl_entry = _rl_decisions_data.get(_rl_selected, {})
                    _rl_cur = _rl_entry.get('current')
                    _rl_history = sorted(_rl_entry.get('history', []), key=lambda x: x.get('date', ''), reverse=True)

                    if _rl_cur:
                        _rl_badge = format_decision_badge(_rl_cur)
                        _rl_summary_text = _rl_cur.get('summary', '')
                        _rl_date = _rl_cur.get('date', '')
                        _rl_src = _rl_cur.get('source_doc', '')
                        _rl_src_html = f"　·　来源：{_rl_src}" if _rl_src else ""
                        st.markdown(
                            f"""<div style='border:1px solid #ddd; border-radius:8px; padding:12px 16px; margin-bottom:12px; background:#fafafa;'>
<div style='font-size:1.1em; font-weight:bold;'>{_rl_badge}　|　{_rl_date}</div>
<div style='margin-top:6px; color:#444;'>{_rl_summary_text}</div>
<div style='margin-top:4px; color:#888; font-size:0.85em;'>{_rl_src_html}</div>
</div>""",
                            unsafe_allow_html=True,
                        )

                        if _rl_history:
                            with st.expander(f"📜 决策历史（{len(_rl_history)} 条）", expanded=False):
                                for _h in _rl_history:
                                    st.markdown(
                                        f"- **{_h.get('date', '')}** · {format_decision_badge(_h)} · {_h.get('summary', '')}"
                                    )
                    else:
                        st.info(f"❓ 该标的尚未评估")

                    # ── 🦉 芒格信号面板（4 区） ──
                    _rl_sel_summary = next(
                        (s for s in _rl_summary if s['folder'] == _rl_selected),
                        None,
                    )
                    _rl_panel_refresh = st.session_state.pop('_rl_panel_refresh', False)
                    _rl_sel_pos = None
                    if _rl_sel_summary and _rl_sel_summary.get('yf_symbol'):
                        try:
                            _rl_sel_pos = get_position_data(
                                _rl_sel_summary['yf_symbol'], force_refresh=_rl_panel_refresh
                            )
                        except Exception:
                            _rl_sel_pos = None

                    if _rl_sel_summary and (_rl_sel_pos or _rl_sel_summary.get('evaluated')):
                        # 刷新按钮(强制重拉 yfinance,绕过 7 天缓存)
                        _rl_btn_col1, _rl_btn_col2 = st.columns([8, 1])
                        with _rl_btn_col2:
                            if st.button('🔄', key=f'rl_panel_refresh_{_rl_selected}', help='强制刷新当前股价 / PE / PB(绕过 7 天缓存)'):
                                st.session_state['_rl_panel_refresh'] = True
                                st.rerun()
                        _d = _rl_cur or {}
                        _p = _rl_sel_pos or {}
                        _market = _p.get('market', '?')

                        # 估值区 — 全部统一从 fundamentals._cache 拉(yfinance,覆盖所有市场)
                        _val_price = _val_pe = _val_pb = None
                        _val_fwd_pe = _val_fwd_eps = _val_eps_ttm = None
                        _val_currency = ''
                        try:
                            from fundamentals import get_fundamentals_by_yf_symbol as _gfb
                            _yf_sym_for_val = _rl_sel_summary.get('yf_symbol', '')
                            if _yf_sym_for_val:
                                _val_cache = _gfb(os.path.dirname(csv_path), _yf_sym_for_val,
                                                  force_refresh=_rl_panel_refresh) or {}
                                _val_price = _val_cache.get('currentPrice')
                                _val_pe = _val_cache.get('trailingPE')
                                _val_pb = _val_cache.get('priceToBook')
                                _val_fwd_pe = _val_cache.get('forwardPE')
                                _val_fwd_eps = _val_cache.get('forwardEps')
                                _val_eps_ttm = _val_cache.get('trailingEps')
                        except Exception:
                            pass

                        # 货币兜底(yfinance info 偶尔不返回 currency)
                        _val_currency = ('CNY' if _market == 'A' else 'HKD' if _market == 'HK' else 'USD')

                        # 多维位置区
                        if _market == 'A':
                            _pe_pct = _p.get('pe_pct_5y')
                            _pb_pct = _p.get('pb_pct_5y')
                            _pos_lines = []
                            if _pe_pct is not None:
                                _emoji = '🔴' if _pe_pct >= 90 else '🟡' if _pe_pct >= 70 else '🟢' if _pe_pct <= 30 else '⚪'
                                _pos_lines.append(f"PE 5y 分位: <b>{_pe_pct:.0f}%</b> {_emoji}")
                            if _pb_pct is not None:
                                _emoji = '🔴' if _pb_pct >= 90 else '🟡' if _pb_pct >= 70 else '🟢' if _pb_pct <= 30 else '⚪'
                                _pos_lines.append(f"PB 5y 分位: <b>{_pb_pct:.0f}%</b> {_emoji}")
                            _pos_block = '<br>'.join(_pos_lines) if _pos_lines else '—'
                        elif _market == 'HK':
                            _pos_lines = []
                            _ppct = _p.get('price_pct_5y')
                            _fhi = _p.get('pct_from_high')
                            if _ppct is not None:
                                _emoji = '🔴' if _ppct >= 90 else '🟡' if _ppct >= 70 else '🟢' if _ppct <= 30 else '⚪'
                                _pos_lines.append(f"价格 5y 分位: <b>{_ppct:.0f}%</b> {_emoji}")
                            if _fhi is not None:
                                _pos_lines.append(f"距 52w 高: <b>{_fhi:+.0f}%</b>")
                            # 长期 eniu
                            _emed = _p.get('eniu_pb_median')
                            _emin = _p.get('eniu_pb_min')
                            _emax = _p.get('eniu_pb_max')
                            _eend = _p.get('eniu_data_end', '')[:7]
                            if _val_pb and _emed:
                                _vs = (_val_pb / _emed - 1) * 100
                                _emoji = '🔴' if _vs >= 50 else '🟡' if _vs >= 20 else '🟢' if _vs <= -20 else '⚪'
                                _pos_lines.append(
                                    f"长期 PB vs 中位: <b>{_vs:+.0f}%</b> {_emoji}<br>"
                                    f"<span style='color:#888;font-size:0.85em'>eniu {_emin:.1f}-{_emax:.1f} (中位 {_emed:.1f}) → {_eend}</span>"
                                )
                            _pos_block = '<br>'.join(_pos_lines) if _pos_lines else '—'
                        else:
                            _pos_block = '—（未识别市场）'

                        # 质量信号区
                        _val_lines = []
                        if _val_price is not None:
                            _val_lines.append(f"当前价: <b>{_val_price:.2f} {_val_currency}</b>")
                        if _val_pe is not None:
                            _val_lines.append(f"PE: <b>{_val_pe:.1f}</b>")
                        if _val_fwd_pe is not None:
                            _val_lines.append(f"Forward PE: <b>{_val_fwd_pe:.1f}</b>")
                        if _val_pb is not None:
                            _val_lines.append(f"PB: <b>{_val_pb:.2f}</b>")
                        if _val_eps_ttm is not None:
                            _val_lines.append(f"EPS (TTM): <b>{_val_eps_ttm:.2f}</b>")
                        if _val_fwd_eps is not None:
                            _val_lines.append(f"Forward EPS: <b>{_val_fwd_eps:.2f}</b>")
                        if _val_lines:
                            _val_block = '<br>'.join(_val_lines)
                        else:
                            _val_block = '—'

                        _qual_lines = []
                        # ROE / 增长率：优先 fundamentals_history（港股+SAP+宽基 ETF），
                        # fallback 到 yf_symbols.json _cache（A 股从 yfinance 实时拉，每日缓存）
                        try:
                            from fundamentals import (
                                get_fundamentals_history,
                                get_fundamentals_by_yf_symbol,
                                FIELDS as _FUND_FIELDS,
                            )
                            _fund_data_dir = os.path.dirname(csv_path)
                            _yf_sym_for_fund = _rl_sel_summary.get('yf_symbol', '')
                            _hist = get_fundamentals_history(_fund_data_dir, _yf_sym_for_fund)

                            # 字段名映射（history 用简短键，_cache 用 yfinance 原始键）
                            _roe = _rev_g = _earn_g = _div = None
                            if _hist:
                                _latest = _hist[-1]
                                _roe   = _latest.get('roe')
                                _rev_g = _latest.get('rev_growth')
                                _earn_g = _latest.get('earn_growth')
                                _div   = _latest.get('div_yield')
                            else:
                                # fallback：从 yf_symbols.json _cache 读（含 A 股）
                                _cache_data = get_fundamentals_by_yf_symbol(_fund_data_dir, _yf_sym_for_fund) or {}
                                _roe   = _cache_data.get('returnOnEquity')
                                _rev_g = _cache_data.get('revenueGrowth')
                                _earn_g = _cache_data.get('earningsGrowth')
                                _div   = _cache_data.get('dividendYield')

                            if _roe is not None:
                                _emoji = '⭐' if _roe >= 0.15 else '⚪' if _roe >= 0.08 else '⚠️'
                                _qual_lines.append(f"ROE: <b>{_roe*100:.1f}%</b> {_emoji}")
                            if _rev_g is not None:
                                _qual_lines.append(f"营收增长: <b>{_rev_g*100:+.1f}%</b>")
                            if _earn_g is not None:
                                _qual_lines.append(f"利润增长: <b>{_earn_g*100:+.1f}%</b>")
                            if _div is not None:
                                # yfinance dividendYield 已经是 %（如 1.2 表示 1.2%），fundamentals_history 也存为 %
                                _qual_lines.append(f"股息率: <b>{_div:.2f}%</b>")
                        except Exception:
                            pass
                        _qual_block = '<br>'.join(_qual_lines) if _qual_lines else '—（无基本面数据）'

                        # 决策状态区
                        _dec_lines = []
                        _tier = _d.get('tier', '')
                        _style = _d.get('style', '')
                        _pace = _d.get('pace', '')
                        _add = _d.get('add_trigger', '')
                        _trim = _d.get('trim_trigger', '')
                        _target = _d.get('target_position', '')
                        _cur_cny = _rl_sel_summary.get('current_position_cny')
                        _pool_pct = _rl_sel_summary.get('pool_pct')

                        if _tier:
                            _dec_lines.append(f"档位: <b>{_tier}</b>")
                        if _style:
                            _dec_lines.append(f"风格: {_style}")
                        if _target:
                            _hold_str = f"已 ¥{_cur_cny/10000:.1f}万" if _cur_cny else "未建仓"
                            _pool_str = f" ({_pool_pct*100:.0f}% 池)" if _pool_pct else ""
                            _dec_lines.append(f"目标: <b>{_target}</b> · {_hold_str}{_pool_str}")
                        if _pace:
                            _dec_lines.append(f"节奏: {_pace}")
                        if _add and _add != '—':
                            _dec_lines.append(f"<span style='color:#2e7d32'>⬆ 加仓: {_add}</span>")
                        if _trim and _trim != '—':
                            _dec_lines.append(f"<span style='color:#c62828'>⬇ 减仓: {_trim}</span>")
                        _dec_block = '<br>'.join(_dec_lines) if _dec_lines else '—'

                        # 渲染 4 区面板
                        st.markdown(
                            f"""<div style='border:1px solid #ccc; border-radius:8px; padding:0; margin:12px 0; overflow:hidden;'>
<div style='background:#1f4e8c; color:white; padding:8px 16px; font-weight:bold;'>🦉 芒格信号面板（{_market} 股）</div>
<table style='width:100%; border-collapse:collapse;'>
<tr>
  <td style='width:50%; padding:12px 16px; border-right:1px solid #eee; border-bottom:1px solid #eee; vertical-align:top;'>
    <div style='font-size:0.85em; color:#666; margin-bottom:6px;'>📊 估值</div>
    <div style='line-height:1.6;'>{_val_block}</div>
  </td>
  <td style='width:50%; padding:12px 16px; border-bottom:1px solid #eee; vertical-align:top;'>
    <div style='font-size:0.85em; color:#666; margin-bottom:6px;'>📈 多维位置</div>
    <div style='line-height:1.6;'>{_pos_block}</div>
  </td>
</tr>
<tr>
  <td style='padding:12px 16px; border-right:1px solid #eee; vertical-align:top;'>
    <div style='font-size:0.85em; color:#666; margin-bottom:6px;'>💎 质量信号</div>
    <div style='line-height:1.6;'>{_qual_block}</div>
  </td>
  <td style='padding:12px 16px; vertical-align:top;'>
    <div style='font-size:0.85em; color:#666; margin-bottom:6px;'>🎯 决策状态</div>
    <div style='line-height:1.6;'>{_dec_block}</div>
  </td>
</tr>
</table>
</div>""",
                            unsafe_allow_html=True,
                        )

                    _rl_files = _rl_list_files(_rl_reports_dir, _rl_selected)

                    # ── 分析文档 ──
                    st.markdown("### 📄 分析文档")
                    if not _rl_files['analysis']:
                        st.caption("暂无分析文档")
                    else:
                        _rl_auto_expand = st.session_state.pop('rl_auto_expand', None)
                        for _rl_md_name in _rl_files['analysis']:
                            _rl_expanded = (_rl_md_name == _rl_auto_expand)
                            with st.expander(_rl_md_name.removesuffix('.md'), expanded=_rl_expanded):
                                _rl_md_text = _rl_read_md(_rl_reports_dir, _rl_selected, _rl_md_name)
                                if _rl_md_text:
                                    st.markdown(_rl_md_text)
                                else:
                                    st.warning("文档读取失败")

                    # ── 原始财报 ──
                    st.markdown("### 📋 原始财报")
                    if not _rl_files['reports']:
                        st.caption("暂无财报文件")
                    else:
                        for _rl_pdf_name in _rl_files['reports']:
                            _rl_pdf_path = get_report_path(_rl_reports_dir, _rl_selected, _rl_pdf_name)
                            if os.path.exists(_rl_pdf_path):
                                # 构造 http://localhost:5175/... 链接，浏览器直接渲染 PDF
                                # 路径相对于 /app/data/Finance Reports（静态服务根目录）
                                _rl_rel = os.path.relpath(_rl_pdf_path, _rl_reports_dir)
                                from urllib.parse import quote
                                _rl_http_url = 'http://localhost:5175/' + quote(_rl_rel)
                                st.markdown(f"📄 [{_rl_pdf_name}]({_rl_http_url})")

# ═══════════════════════════════════════════════════════════
# 子基金 Tab
# ═══════════════════════════════════════════════════════════
if tab_son.open:
    with tab_son:
        import math as _math_son
        from son_bookkeeping import (normalize_cash, apply_buys, apply_deposit, frame_signature,
                                     prepare_snapshot, save_update, today_beijing, default_snapshot_date,
                                     confirm_quote_dates)

        SON_DATA_DIR = os.environ.get('FAMILYFUND_SON_DATA', os.path.join(os.path.dirname(csv_path), 'son'))
        SON_CSV = os.path.join(SON_DATA_DIR, 'portfolio.csv')
        SON_TX_CSV = os.path.join(SON_DATA_DIR, 'transaction.csv')

        # 儿子信息
        SON_BIRTH = '2022-09-25'
        SON_UNIVERSITY_AGE = 18
        SON_SETTLE_AGE = 25
        _son_birth_dt = pd.Timestamp(SON_BIRTH)
        _today = pd.Timestamp.now()
        _son_age_years = (_today - _son_birth_dt).days / 365.25
        _son_age_display = f"{int(_son_age_years)}岁{int((_son_age_years % 1) * 12)}个月"
        _years_to_univ = max(0, SON_UNIVERSITY_AGE - _son_age_years)
        _years_to_settle = max(0, SON_SETTLE_AGE - _son_age_years)

        # 阶段判断
        if _son_age_years < 13:
            _phase = '积累期'
            _phase_color = '🟢'
            _phase_msg = f'全仓纳指定投中，距过渡期还有 **{13 - _son_age_years:.1f}年**'
        elif _son_age_years < 18:
            _phase = '过渡期'
            _phase_color = '🟡'
            _phase_msg = f'建议每年迁移 20% 至固收，距上大学还有 **{_years_to_univ:.1f}年**'
        elif _son_age_years < 22:
            _phase = '使用期 I（高等教育）'
            _phase_color = '🟠'
            _phase_msg = '按需取用学费/生活费'
        else:
            _phase = '使用期 II（安家积累）'
            _phase_color = '🔵'
            _phase_msg = f'距安家目标还有 **{_years_to_settle:.1f}年**'

        st.header("Son Fund — 教育/安家基金")
        st.caption(f"儿子当前 {_son_age_display} | 阶段：{_phase_color} {_phase} | {_phase_msg}")

        # 倒计时 KPI
        kpi1, kpi2, kpi3 = st.columns(3)
        kpi1.metric("距上大学", f"{_years_to_univ:.1f}年", f"{int(_years_to_univ * 12)}个月")
        kpi2.metric("距安家", f"{_years_to_settle:.1f}年", f"{int(_years_to_settle * 12)}个月")
        kpi3.metric("年度定投计划", "¥76,000", "月3000+生日10000+过年30000")

        st.divider()

        # 预计终值区间（基于历史回测）
        with st.expander("📊 预计终值区间（基于QQQ历史回测，仅供参考）", expanded=False):
            st.caption("基于QQQ 2000-2026年真实月度收益率，年投76000元，基准汇率CNY年贬0.5%")
            _forecast_data = {
                '投资年限': ['15年（儿子19岁）', '20年（儿子24岁）', '25年（儿子29岁）'],
                '总投入（万）': [114, 152, 190],
                '最差情景（万）': [297, 659, 1773],
                'P10悲观（万）': [328, 840, 1895],
                '中位数（万）': [482, 1107, 2232],
                'P90乐观（万）': [630, 1357, 2542],
                '中位数IRR': ['17.3%', '17.3%', '16.6%'],
            }
            st.dataframe(pd.DataFrame(_forecast_data), use_container_width=True, hide_index=True)
            st.caption("⚠️ 历史收益不代表未来，汇率波动±1%/年会使25年终值相差约1000万")

        st.divider()

        # ── 加载子基金数据 ──
        @st.cache_data(ttl=60)
        def load_son_data(csv_path):
            if not os.path.exists(csv_path):
                return None, None, None, None
            try:
                df = load_portfolio(csv_path)
                if df is None or df.empty:
                    return None, None, None, None
                fund_nav = compute_fund_nav(df)
                cost_basis = compute_cost_basis(df)
                allocation = compute_allocation(df)
                return df, fund_nav, cost_basis, allocation
            except Exception:
                return None, None, None, None

        son_df, son_nav_df, son_cost_df, son_alloc_df = load_son_data(SON_CSV)

        if son_df is None or son_df.empty:
            st.info("子基金尚未建仓。在下方「Weekly Update」完成第一次快照后，数据将显示在这里。")
        else:
            # 基金 KPI
            _son_latest = son_df[son_df['Date'] == son_df['Date'].max()]
            _son_tv = _son_latest['Total_Value'].sum()
            _son_nav_row = son_nav_df.iloc[-1] if not son_nav_df.empty else None
            _son_nav = float(_son_nav_row['NAV']) if _son_nav_row is not None else 1.0
            _son_ret = (_son_nav - 1.0) * 100

            c1, c2, c3 = st.columns(3)
            c1.metric("总资产", f"¥{_son_tv:,.0f}")
            c2.metric("单位净值", f"{_son_nav:.4f}")
            c3.metric("累计收益率", f"{_son_ret:+.2f}%")
            render_asset_groups(son_df, 'son')

            # 净值走势
            if len(son_nav_df) > 1:
                fig_son = px.line(son_nav_df, x='Date', y='NAV', title='子基金净值走势')
                fig_son.add_hline(y=1.0, line_dash='dash', line_color='gray', opacity=0.5)
                st.plotly_chart(fig_son, use_container_width=True)

            # 持仓明细
            if not _son_latest.empty:
                st.subheader("持仓明细")
                _son_display = _son_latest[['Asset_Class','Name','Code','Shares','Current_Price','Total_Value']].copy()
                _son_display['Asset_Class'] = _son_display['Asset_Class'].map(CLASS_DISPLAY_NAMES).fillna(_son_display['Asset_Class'])
                st.dataframe(_son_display, use_container_width=True, hide_index=True)

            # 盈亏分析
            if son_cost_df is not None and not son_cost_df.empty:
                _son_pl = son_cost_df[
                    (son_cost_df['Asset_Class'] != 'Cash') &
                    (son_cost_df['Market_Value'] > 0)
                ].copy()
                if not _son_pl.empty:
                    st.subheader("盈亏分析")
                    _son_total_cost = _son_pl['Cost_Basis'].sum()
                    _son_total_mv = _son_pl['Market_Value'].sum()
                    _son_pl_total = _son_total_mv - _son_total_cost
                    p1, p2 = st.columns(2)
                    p1.metric("总成本", f"¥{_son_total_cost:,.0f}")
                    p2.metric("总盈亏", f"¥{_son_pl_total:+,.0f}",
                              f"{_son_pl_total/_son_total_cost*100:+.2f}%" if _son_total_cost > 0 else "—")

        st.divider()

        # ── 子基金 Weekly Update ──
        st.subheader("📅 子基金 Weekly Update")

        # 初始化 session state
        if 'son_update_template' not in st.session_state:
            st.session_state.pop('_son_refresh_summary', None)
            if son_df is not None and not son_df.empty:
                _son_last_date = son_df['Date'].max()
                _son_template = son_df[son_df['Date'] == _son_last_date].drop(columns=['Date']).reset_index(drop=True)
                _son_template['Net_Cash_Flow'] = 0.0
            else:
                _son_template = pd.DataFrame(columns=[
                    'Asset_Class','Platform','Name','Code','Currency',
                    'Exchange_Rate','Shares','Current_Price','Total_Value','Net_Cash_Flow'
                ])
            st.session_state['son_update_template'] = normalize_cash(_son_template)
            st.session_state['son_base_signature'] = frame_signature(son_df if son_df is not None else pd.DataFrame())

        # 默认当周周五；允许节假日前提前做账，手动选择后保留。
        _son_last_snapshot = son_df['Date'].max() if son_df is not None and not son_df.empty else '（无快照）'
        st.caption(f"上次快照：{_son_last_snapshot}")
        _today = today_beijing()
        _son_friday = default_snapshot_date(_today)
        if not st.session_state.get('son_date_manual', False):
            st.session_state['son_new_date'] = _son_friday
        def _son_date_changed():
            st.session_state['son_date_manual'] = True
        _son_new_date = st.date_input("本次快照日期",
            key="son_new_date", on_change=_son_date_changed,
            help="默认当周周五，周末归刚结束的一周。可手动改选，也可在节假日前提前做账。")
        _son_new_date_str = str(_son_new_date)

        # 文本和短信各自解析、各自应用，任一种有效即可进入保存流程。
        with st.expander("📋 步骤一：导入定投记录", expanded=False):
            st.caption("格式与主基金一致：code: <代码>，后接每笔金额,份额,净值；多标的用空行分隔。只支持当前持仓，文本与短信任选，勿重复录入同一笔交易。")
            _son_dca_text = st.text_area("定投记录", height=160, key="son_dca_input",
                placeholder="code: 021000\n200,88.47,2.2607\n200,91.51,2.1856\n200,92.74,2.1566\n200,92.14,2.1707\n200,91.30,2.1907")
            if st.button("🔍 解析定投记录", key="son_dca_parse"):
                from dca_text_parser import parse_dca_text
                _entries, _errors = parse_dca_text(_son_dca_text, st.session_state['son_update_template'])
                st.session_state['son_dca_parsed'] = dict(entries=_entries, errors=_errors)
                st.rerun()
            if 'son_dca_parsed' in st.session_state:
                _son_dca = st.session_state['son_dca_parsed']
                for _err in _son_dca['errors']:
                    st.warning(_err)
                if _son_dca['entries']:
                    st.dataframe([dict(代码=e['asset_code'],名称=e['asset_name'],金额=e['amount'],
                        份额=e['shares'],净值=e['price']) for e in _son_dca['entries']],
                        hide_index=True,use_container_width=True)
                    st.caption("文本未提供逐笔日期，按所选快照日期记账，流水注明来源。")
                    if st.button("✅ 应用定投记录", key="son_dca_apply", type="primary"):
                        _purchases = [dict(code=e['asset_code'],name=e['asset_name'],amount=e['amount'],
                            shares=e['shares'],nav=e['price'],trade_date=_son_new_date_str,
                            note='定投文本导入；未提供逐笔日期，按快照日期记账') for e in _son_dca['entries']]
                        try:
                            _draft, _transactions = apply_buys(st.session_state['son_update_template'],
                                _purchases, _son_new_date_str)
                            st.session_state['son_update_template'] = _draft
                            st.session_state.setdefault('son_pending_transactions', []).extend(_transactions)
                            st.session_state['son_editor_version'] = st.session_state.get('son_editor_version', 0) + 1
                            del st.session_state['son_dca_parsed']
                            st.session_state['_son_dca_applied'] = len(_transactions)
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                else:
                    st.info("没有可导入的记录；可以改用短信解析或手动登记。")
                if st.button("清除定投解析结果", key="son_dca_clear"):
                    del st.session_state['son_dca_parsed']
                    st.rerun()
        if st.session_state.get('_son_dca_applied') is not None:
            st.success(f"✅ 定投记录已应用 {st.session_state.pop('_son_dca_applied')} 条")

        # 步骤一：短信解析
        with st.expander("📱 步骤一：短信解析", expanded=False):
            _son_sms_text = st.text_area("粘贴定投确认短信（多条用空行分隔）", height=120, key="son_sms_input")
            if st.button("🔍 解析短信", key="son_sms_parse"):
                if _son_sms_text.strip():
                    from sms_parser import parse_sms
                    _son_holdings = []
                    if son_df is not None and not son_df.empty:
                        _son_latest2 = son_df[son_df['Date'] == son_df['Date'].max()]
                        _son_holdings = [{'code': str(r['Code']), 'name': r['Name']}
                                         for _, r in _son_latest2.iterrows() if pd.notna(r['Name'])]
                    st.session_state['son_sms_parsed'] = parse_sms(
                        _son_sms_text, _son_holdings, data_dir=SON_DATA_DIR,
                        fallback_data_dir=os.path.dirname(csv_path))
                    st.rerun()

            if 'son_sms_parsed' in st.session_state:
                _son_parsed = st.session_state['son_sms_parsed']
                for i, r in enumerate(_son_parsed):
                    if r.get('parse_error'):
                        st.error(f"第{i+1}条无法解析")
                        continue
                    _match = f"{r['matched_code']} ({r['matched_name']})" if r['matched_code'] else "❓未匹配"
                    st.markdown(f"**{i+1}.** {r['confirm_date']} · {r['fund_name']} → {_match} · ¥{r['amount']:,.0f} · {r['shares']}份")

                if st.button("✅ 应用解析结果", key="son_sms_apply", type="primary"):
                    _son_template = st.session_state['son_update_template'].copy()
                    # 建立 code→asset_class 查询表：dca_config 优先，快照兜底
                    _son_code2class = {}
                    if son_df is not None and not son_df.empty:
                        _latest = son_df[son_df['Date'] == son_df['Date'].max()]
                        _son_code2class = {str(r['Code']): r['Asset_Class']
                                           for _, r in _latest.iterrows() if pd.notna(r['Code'])}
                    try:
                        from dca_manager import load_dca_config as _load_dca
                        _son_dca_plans = _load_dca(SON_DATA_DIR).get('plans', [])
                        for _p in _son_dca_plans:
                            if _p.get('code') and _p.get('asset_class'):
                                _son_code2class[str(_p['code'])] = _p['asset_class']
                    except Exception:
                        pass
                    purchases=[dict(code=str(r['matched_code']),name=r['matched_name'],
                        shares=r['shares'],amount=r['amount'],nav=r['nav'],trade_date=r['confirm_date'],
                        asset_class=_son_code2class.get(str(r['matched_code']),'US_Growth_Fund'),note='短信确认')
                        for r in _son_parsed if not r.get('parse_error') and r.get('matched_code')]
                    try:
                        if not purchases: raise ValueError('没有可应用的已匹配交易')
                        _son_template,transactions=apply_buys(_son_template,purchases,_son_new_date_str)
                        st.session_state['son_update_template']=_son_template
                        st.session_state.setdefault('son_pending_transactions',[]).extend(transactions)
                        st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
                        del st.session_state['son_sms_parsed']
                        st.session_state['_son_sms_applied']=len(transactions)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

        if st.session_state.get('_son_sms_applied') is not None:
            st.success(f"✅ 短信解析已应用 {st.session_state.pop('_son_sms_applied')} 条")

        # 步骤二：手动登记买入 + 外部入金
        with st.expander("⚖️ 步骤二：手动登记", expanded=False):
            st.caption("子基金只有定投买入，无需复杂调仓。")

            # ── 外部入金 ──
            st.markdown("**💰 外部入金**")
            _son_deposit = st.number_input("本周打入专属账户金额（¥）", min_value=0.0, value=0.0,
                                            step=1000.0, key="son_deposit_amount")
            if st.button("✅ 登记入金", key="son_apply_deposit") and _son_deposit > 0:
                try:
                    _son_template,transactions=apply_deposit(st.session_state['son_update_template'],
                        _son_deposit,_son_new_date_str,trade_date=str(_today))
                    st.session_state['son_update_template']=_son_template
                    st.session_state.setdefault('son_pending_transactions',[]).extend(transactions)
                    st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
                    st.session_state['_son_deposit_applied']=_son_deposit
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

            if st.session_state.get('_son_deposit_applied') is not None:
                st.success(f"✅ 已登记入金 ¥{st.session_state.pop('_son_deposit_applied'):,.0f}")

            st.divider()

            # ── 手动买入 ──
            st.markdown("**📥 手动登记买入**")
            if st.button("＋ 买入", key="son_add_buy"):
                if 'son_buy_entries' not in st.session_state:
                    st.session_state['son_buy_entries'] = []
                st.session_state['son_buy_entries'].append(
                    {'code': '', 'name': '', 'asset_class': 'US_Growth_Fund',
                     'platform': '纳指场外', 'amount': 0.0, 'shares': 0.0, 'nav': 0.0, 'trade_date':str(_today)})
                st.rerun()

            _son_entries = st.session_state.get('son_buy_entries', [])
            for i, e in enumerate(_son_entries):
                ec1, ec2, ec3, ec4, ec5 = st.columns([2, 2, 2, 2, 1])
                e['code']   = ec1.text_input("Code", value=e['code'], key=f"son_e_code_{i}")
                e['name']   = ec2.text_input("Name", value=e['name'], key=f"son_e_name_{i}")
                e['amount'] = ec3.number_input("金额(¥)", value=e['amount'], min_value=0.0, key=f"son_e_amt_{i}")
                e['shares'] = ec4.number_input("份额", value=e['shares'], min_value=0.0, key=f"son_e_shares_{i}")
                e['trade_date']=str(st.date_input('成交确认日期',value=pd.Timestamp(e.get('trade_date',_today)).date(),
                                                  max_value=_today,key=f'son_e_date_{i}'))
                if ec5.button("✕", key=f"son_e_del_{i}"):
                    st.session_state['son_buy_entries'].pop(i)
                    st.rerun()

            if _son_entries and st.button("✅ 应用买入", key="son_apply_buy", type="primary"):
                try:
                    _son_template,transactions=apply_buys(st.session_state['son_update_template'],_son_entries,_son_new_date_str)
                    st.session_state['son_update_template']=_son_template
                    st.session_state.setdefault('son_pending_transactions',[]).extend(transactions)
                    st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
                    st.session_state['son_buy_entries']=[]
                    st.session_state['_son_buy_applied']=True
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

            if st.session_state.pop('_son_buy_applied', False):
                st.success("✅ 买入已应用")

        # 步骤三：刷新净值 + 编辑表格
        st.subheader("步骤三：确认持仓数据")
        if st.button("🔄 刷新净值", key="son_refresh", help="整轮最多等待约20秒，失败项保留原值，可在下方表格手动填写"):
            st.session_state['_son_refresh'] = True
            st.rerun()

        if st.session_state.pop('_son_refresh', False):
            from price_fetcher import fetch_latest_prices
            from time import monotonic
            import math as _mson
            _son_raw = load_portfolio(SON_CSV) if os.path.exists(SON_CSV) and os.path.getsize(SON_CSV) > 0 else pd.DataFrame()
            _son_refresh_started = monotonic()
            with st.spinner("拉取净值..."):
                _son_prices = fetch_latest_prices(
                    son_df if son_df is not None and not son_df.empty else _son_raw,
                    SON_DATA_DIR)
            _son_elapsed = monotonic() - _son_refresh_started
            _son_tmpl = st.session_state['son_update_template'].copy()
            _son_ok = 0
            for i, row in _son_tmpl.iterrows():
                code = str(row.get('Code', ''))
                res = _son_prices.get(code)
                if res and res['status'] == 'ok':
                    try:
                        if res.get('price') is not None and _mson.isfinite(float(res['price'])) and float(res['price']) > 0:
                            _son_tmpl.at[i, 'Current_Price'] = res['price']
                            if res.get('currency') and res.get('fx_rate'):
                                _son_tmpl.at[i, 'Currency'] = res['currency']
                                _son_tmpl.at[i, 'Exchange_Rate'] = res['fx_rate']
                            _son_ok += 1
                        else:
                            res['status'] = 'error'
                            res['msg'] = '返回无效报价，请手动填写。'
                    except Exception:
                        res['status'] = 'error'
                        res['msg'] = '返回无效报价，请手动填写。'
            from price_fetcher import stamp_quote_dates
            _son_tmpl = stamp_quote_dates(_son_tmpl, _son_prices)
            st.session_state['son_update_template'] = normalize_cash(_son_tmpl)
            st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
            st.session_state['_son_refresh_summary'] = {'ok': _son_ok, 'results': _son_prices,
                'manual': sum(r['status'] == 'manual' for r in _son_prices.values()),
                'err': sum(r['status'] != 'manual' and (r['status'] != 'ok' or not r.get('price')
                    or not _mson.isfinite(float(r['price'])) or float(r['price']) <= 0)
                    for r in _son_prices.values()), 'elapsed': _son_elapsed}
            st.rerun()

        if '_son_refresh_summary' in st.session_state:
            _son_summary = st.session_state['_son_refresh_summary']
            _son_message = (f"已刷新 {_son_summary['ok']} 个  |  {_son_summary['manual']} 个需手动确认"
                            f"  |  {_son_summary['err']} 个失败")
            if _son_summary['err']:
                st.warning(_son_message)
            else:
                st.success(_son_message)
            st.caption(f"本轮用时 {_son_summary['elapsed']:.1f} 秒；失败项保留原值，在下方表格填写并确认报价日期。")
            with st.expander('刷新详情', expanded=bool(_son_summary['err'])):
                _son_names = dict(zip(st.session_state['son_update_template'].Code.astype(str),
                                     st.session_state['son_update_template'].Name.astype(str)))
                for _son_code, _son_result in _son_summary['results'].items():
                    _son_label = f"{_son_names.get(_son_code, _son_code)}（{_son_code}）"
                    if _son_result['status'] == 'ok':
                        st.caption(f"✅ {_son_label}：{_son_result.get('price')}（{_son_result.get('date') or '日期未提供'}）")
                    else:
                        st.caption(f"⚠️ {_son_label}：{_son_result.get('msg', '请手动填写')}")

        _son_edited = st.data_editor(
            st.session_state['son_update_template'],
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            column_order=['Asset_Class','Platform','Name','Code','Currency','Exchange_Rate','Shares','Current_Price','Total_Value','Net_Cash_Flow'],
            key=f"son_weekly_editor_{st.session_state.get('son_editor_version',0)}",
            column_config={
                "Asset_Class": st.column_config.SelectboxColumn("Asset_Class", options=sorted(VALID_ASSET_CLASSES)),
                "Currency": st.column_config.SelectboxColumn("Currency", options=["CNY","HKD","EUR","USD"]),
                "Exchange_Rate": st.column_config.NumberColumn("Exchange_Rate", default=1.0),
                "Shares": st.column_config.NumberColumn("Shares"),
                "Current_Price": st.column_config.NumberColumn("Current_Price"),
                "Total_Value": st.column_config.NumberColumn("Total_Value"),
                "Net_Cash_Flow": st.column_config.NumberColumn("Net_Cash_Flow", default=0.0),
            },
        )

        with st.expander('确认手动报价日期', expanded=False):
            st.caption('手填净值不会自动证明报价日期。请按基金App显示的净值日期确认；QDII最新净值可能早于周五。')
            _son_date_names = dict(zip(_son_edited.Code.astype(str), _son_edited.Name.astype(str)))
            _son_date_codes = st.multiselect('需要确认的标的',
                _son_edited.loc[_son_edited.Code.astype(str)!='CASH','Code'].astype(str).tolist(),
                format_func=lambda code:f'{_son_date_names[code]}（{code}）', key='son_quote_codes')
            _son_quote_limit = min(_son_new_date, _today)
            if st.session_state.get('son_quote_day', _son_quote_limit)>_son_quote_limit:
                st.session_state['son_quote_day'] = _son_quote_limit
            _son_price_day = st.date_input('实际净值／收盘日期',
                value=_son_quote_limit, max_value=_son_quote_limit, key='son_quote_day')
            if st.button('确认所选标的报价日期', key='son_quote_confirm'):
                try:
                    st.session_state['son_update_template'] = confirm_quote_dates(
                        _son_edited, _son_date_codes, _son_price_day, _son_new_date)
                    st.session_state['son_editor_version'] = st.session_state.get('son_editor_version',0)+1
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        # 重算市值
        if st.button("🔄 重算市值", key="son_recalc", type="secondary"):
            try:
                _son_r = _son_edited.copy()
                for i, row in _son_r.iterrows():
                    if str(row.get('Code', '')) != 'CASH':
                        _son_r.at[i, 'Total_Value'] = round(
                            float(row.get('Shares') or 0) * float(row.get('Current_Price') or 0) * float(row.get('Exchange_Rate') or 1), 2)
                st.session_state['son_update_template'] = normalize_cash(_son_r)
                st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
                st.rerun()

            except (ValueError,TypeError) as exc:
                st.error(f'请核对持仓和现金数据：{exc}')

        # 保存前预览与对账：现金余额不会从旧Shares恢复。
        _pending=st.session_state.get('son_pending_transactions',[])
        if _pending:
            st.caption(f'本期有{len(_pending)}条流水待保存；应用后仍未落盘。')
            st.dataframe(pd.DataFrame([dict(成交日期=t['Trade_Date'],方向=t['Type'],标的=t['Name'],
                金额=t['Amount_CNY'],份额=t['Shares']) for t in _pending]),hide_index=True,use_container_width=True)
        else:
            st.caption('本期暂无待保存流水。新增交易请使用定投文本、短信解析或手动登记，直接改表格不会生成逐笔流水。')
        if son_df is not None and not son_df.empty:
            _last=son_df[son_df.Date==son_df.Date.max()]
            _old_cash=float(_last.loc[_last.Code=='CASH','Total_Value'].sum())
            _deposits=sum(t['Amount_CNY'] for t in _pending if t['Type']=='入金')
            _buys=sum(t['Amount_CNY'] for t in _pending if t['Type']=='买入')
            _actual_cash=float(_son_edited.loc[_son_edited.Code=='CASH','Total_Value'].sum())
            st.caption(f'现金核对：上期 ¥{_old_cash:,.2f}＋本期入金 ¥{_deposits:,.2f}－买入 ¥{_buys:,.2f}＝¥{_old_cash+_deposits-_buys:,.2f}；表内余额 ¥{_actual_cash:,.2f}')
            if abs(_actual_cash-(_old_cash+_deposits-_buys))>.01:
                st.warning('现金余额与本期登记记录不一致，请核对是否漏记或重复操作。')
        _son_error=None
        try:
            prepare_snapshot(_son_edited,_son_new_date_str,son_df if son_df is not None else pd.DataFrame(),_pending)
        except ValueError as exc:
            _son_error=str(exc); st.error(_son_error)
        st.divider()
        if st.button('重置子基金本期草稿',key='son_reset'):
            for key in ['son_update_template','son_base_signature','son_pending_transactions','son_buy_entries','son_sms_parsed','son_dca_parsed','son_confirm','_son_refresh_summary']:
                st.session_state.pop(key,None)
            st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
            st.session_state['son_date_manual'] = False
            load_son_data.clear()
            st.rerun()
        _son_confirm=st.checkbox('确认子基金数据无误',key='son_confirm')
        if st.button('💾 保存子基金快照',type='primary',disabled=not _son_confirm or bool(_son_error),key='son_save'):
            try:
                _son_to_save=_son_edited.copy()
                _son_to_save['Quote_Metadata_Version']=1
                save_update(SON_DATA_DIR,_son_to_save,_son_new_date_str,_pending,
                            st.session_state['son_base_signature'])
            except (ValueError,OSError) as exc:
                st.error(f'保存失败，草稿已保留：{exc}')
            else:
                st.session_state['son_pending_transactions']=[]
                try:
                    from weekly_report import generate_weekly_report
                    _son_report=generate_weekly_report(data_dir=SON_DATA_DIR,this_week=_son_new_date_str)
                except Exception:
                    pass
                st.session_state['son_date_manual'] = False
                st.session_state.pop('son_dca_parsed', None)
                st.session_state.pop('son_sms_parsed', None)
                del st.session_state['son_update_template']
                st.session_state.pop('son_base_signature',None)
                st.session_state['son_editor_version']=st.session_state.get('son_editor_version',0)+1
                load_son_data.clear()
                st.success(f'✅ 子基金快照与流水已保存（{_son_new_date_str}）')
                st.rerun()

finish_tab_render(st.session_state[TAB_STATE_KEY], _global_widget_ids)
