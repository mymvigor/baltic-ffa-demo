import hashlib
import html
import logging
import time
from datetime import timedelta

import pandas as pd
import streamlit as st

from ffa.analytics import frame
from ffa.demo import data as demo_data
from ffa.history import read_history, read_manifest
from ffa.model import VESSELS
from ffa.preferences import calendar, choice, multi, persist_preferences, restore_preferences, reset_preferences, toggle
from ffa.refresh import refresh_conclusion, start_refresh
from ffa.store import connect, market
from ffa.correlation import correlation_view
from ffa.auto_correlation import automatic_correlation_view
from ffa.explorer import explorer
from ffa.ui import TENORS, curve_changes, curves, section
from ffa.spot import seasonality, spot_analysis
from ffa.workspace import MarketWorkspace
from ffa.predictive_ui import predictive_view
from ffa.forecast_ui import unified_forecast
from ffa.quote_views import window, recent_bfa
from ffa.position_ui import position_management

st.set_page_config(page_title="Baltic FFA | Market Monitor", layout="wide", initial_sidebar_state="auto")

BENCHMARKS = {
    "CAPE": ("C5TC (182)", "C5TC"),
    "PMX": ("P5TC",),
    "SMX": ("S11TC", "S10TC"),
    "HDY": ("HS7TC", "H7TC"),
}

STYLE = """
<style>
[data-testid="stMainBlockContainer"] {max-width: 100%; padding: 2rem clamp(1.25rem, 3.25vw, 3.5rem) 4rem;}
@media (min-width: 768px) {
    [data-testid="stSidebar"][aria-expanded="true"] { width: 216px !important; min-width: 216px !important; }
}
[data-testid="stPlotlyChart"] {background:#fff; border:0; border-radius:13px;
    padding:0; box-shadow:0 0 0 1px #dfe7ef, 0 2px 10px rgba(19, 41, 65, .04);}
/* Keep Plotly's native double-ended drag behaviour without a miniature chart. */
[data-testid="stPlotlyChart"] .rangeslider-rangeplot {visibility:hidden;}
[data-testid="stSidebarContent"] {border-right: 1px solid #e2e9ef;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {color: #516478;}
[data-testid="stMetricValue"] {font-size:clamp(1rem,2.1vw,1.8rem);}
.ffa-hero {background: linear-gradient(112deg,#101c30,#17354a); border:1px solid #263e53;
    border-radius: 16px; color: #f6fbff; padding: 18px 26px; margin-bottom: .65rem;
    box-shadow: 0 8px 20px rgba(15, 34, 54, .12);}
.ffa-kicker {color:#a8d2d6; font:600 .73rem monospace; text-transform:uppercase; letter-spacing:.16em;}
.ffa-title {font-size:clamp(1.7rem, 2.7vw, 2.2rem); font-weight:730; letter-spacing:-.035em; line-height:1.15; margin:.25rem 0 .35rem; padding:0 !important;}
.ffa-meta {color:#d1e0ec; font-size:.91rem;}
.ffa-section {padding-top:1.15rem; border-top: 1px solid #dce5ed; margin-top:.4rem; scroll-margin-top:4rem;}
.ffa-section h2 {font-size:1.55rem; letter-spacing:-.025em; margin:0; padding:.1rem 0 .25rem;}
.ffa-section p {font-size:.89rem; color:#4f6478; margin:0 0 .2rem;}
.ffa-number {font:600 .73rem monospace; color:#216d72; letter-spacing:.1em; margin-right:.7rem;}
</style>
"""


@st.cache_data(ttl=120, show_spinner=False)
def read_live(repo, credential_id, _token):
    with connect(repo, _token) as storage:
        data, revision = storage.load()
        fixed, rolling, status = market(data)
        return frame(fixed), frame(rolling), status, revision


@st.cache_data(max_entries=2, show_spinner=False)
def read_demo():
    fixed, rolling, status = demo_data()
    return frame(fixed), frame(rolling), status, "demo-v1"


def default_product(data, vessel):
    preferred = BENCHMARKS[vessel]
    bfa = data[data.kind.eq("BFA")]
    if not bfa.empty:
        latest = bfa[bfa.quote_day.eq(bfa.quote_day.max())]
        for name in preferred:
            if name in set(latest["product"]):
                return name
        return sorted(latest["product"])[0]
    return data.sort_values("quote_day", ascending=False).iloc[0]["product"]


def assessment_window(first, last, key, research=False):
    periods = ({"1Y": 365, "3Y": 1095, "All": None, "Custom": None} if research else
               {"1M": 30, "3M": 90, "6M": 180, "1Y": 365, "All": None, "Custom": None})
    with st.popover("Date range"):
        preset = choice("Range", periods, key + "_window", "3Y" if research else "3M", control="segmented_control")
        if preset != "Custom":
            duration = periods[preset]
            return (max(first, last - timedelta(days=duration)) if duration else first, last)
        left, right = st.columns(2)
        start = calendar("From", key + "_start", max(first, last - timedelta(days=90)), first, last, container=left)
        end = calendar("To", key + "_end", last, first, last, container=right)
        return start, end


def show_status(status, vessel, live, fallback):
    row = next((item for item in status if item["vessel"] == vessel), {})
    for kind,check in row.get('assessments',{}).items():
        st.sidebar.caption(f"{kind} · {check.get('latest_day') or 'No quote'} · {check.get('status','Unknown')}")
        if check.get('succeeded_at'):st.sidebar.caption(f"{kind} last sync · {pd.Timestamp(check['succeeded_at']):%d %b %H:%M} UTC")
    state = {"ok": "Up to date", "partial": "Partial update", "failed": "Sync failed",
             "pending": "Awaiting sync"}.get(row.get("status"), "Awaiting sync" if live else "Demo")
    checks=list(row.get('assessments',{}).values())
    if checks and all(c.get('status')=='Current' for c in checks):
        state='Quotes current'
        if row.get('status')=='failed':st.sidebar.caption('Last collection attempt failed; saved quote dates are current.')
    if row.get('status')=='failed' and row.get('error'):st.sidebar.caption('Collection error: '+row['error'])
    if fallback:
        state = "Using last loaded data"
    attempted = row.get("attempted_at")
    successful = row.get("succeeded_at")
    st.sidebar.markdown(f"**{state}**")
    if row.get("latest_day"):
        st.sidebar.caption(f"Latest assessment · {row['latest_day']}")
    if attempted:
        st.sidebar.caption(f"Last checked · {pd.Timestamp(attempted):%d %b %H:%M} UTC")
    if successful:
        st.sidebar.caption(f"Last synced · {pd.Timestamp(successful):%d %b %H:%M} UTC")


def invalidate_market_views():
    read_live.clear();read_manifest.clear()
    for key in list(st.session_state):
        if key=='_market_workspace' or key.startswith('_panel_workspace_'):st.session_state.pop(key,None)


def refresh_control(repo, token=None):
    pending = st.session_state.get("_baltic_refresh")
    if pending is None:
        if st.button("Update market data",key='global_market_update',help="Reload all saved quotes and, when configured, collect Baltic data and recover missing dates."):
            if not token:
                invalidate_market_views()
                st.session_state['_baltic_result']='Saved quotes reloaded. Baltic collection requires github_actions_token with private repository Actions read/write access.'
                st.session_state.pop('_baltic_error',None)
                st.rerun()
            try:
                with st.spinner('Starting Baltic collection…'):
                    run = start_refresh(repo, token)
            except Exception as exc:
                logging.warning("Baltic refresh dispatch unavailable: %s", type(exc).__name__)
                st.session_state['_baltic_result']='Collection could not start; saved quotes reloaded. '+(str(exc) if isinstance(exc,RuntimeError) else 'Check private repository Actions access.')
                st.session_state['_baltic_error']=True
                invalidate_market_views()
                st.rerun()
            st.session_state["_baltic_refresh"] = run, time.monotonic()
            st.session_state.pop("_baltic_result", None)
            st.session_state.pop('_baltic_error',None)
            st.rerun()
        result = st.session_state.get("_baltic_result")
        if result:
            (st.warning if st.session_state.get('_baltic_error') else st.caption)(result)
        return

    @st.fragment(run_every="15s")
    def progress():
        run, started = pending
        st.button("Update market data", disabled=True, key="refresh_in_progress")
        st.caption("Waiting for Baltic sync…")
        try:
            result = refresh_conclusion(repo, token, run)
        except Exception:
            st.caption('Collection status could not be checked. Existing quotes remain available.')
            result = None
        if result or time.monotonic() - started > 1800:
            st.session_state.pop("_baltic_refresh", None)
            st.session_state["_baltic_result"] = {
                "success": "Baltic sync finished. See the assessment date below.",
                None: "Baltic sync could not be confirmed. Showing saved assessments.",
            }.get(result, "Baltic sync reported a failure. Available assessments have been reloaded.")
            invalidate_market_views()
            st.rerun()

    progress()


def main():
    st.markdown(STYLE, unsafe_allow_html=True)
    restore_preferences()
    reset_preferences()
    try:
        live = st.secrets.get("mode") == "live"
    except FileNotFoundError:
        live = False

    with st.sidebar:
        st.markdown("### Baltic FFA")
        st.caption("DRY FREIGHT RESEARCH")
        destinations={**VESSELS,'POSITIONS':'Position Management'}
        selected_page=choice('Navigation',destinations,'vessel','PMX',control='radio',format_func=destinations.get)
        navigation='Position Management' if selected_page=='POSITIONS' else 'Market Dashboard'
        vessel=st.session_state.get('_last_market_vessel','PMX') if selected_page=='POSITIONS' else selected_page
        if selected_page!='POSITIONS':st.session_state['_last_market_vessel']=vessel
        benchmark_area = st.container()
        if live:
            refresh_control(st.secrets.get('github_repo'),st.secrets.get('github_actions_token'))
            st.caption('Saved quotes are checked automatically. Update market data also recovers missing dates when collection is configured.')

    archive = {}
    repo = credential_id = token = revision = data_revision = None
    fallback = False
    if live:
        try:
            token = st.secrets["github_reader_token"]
            repo = st.secrets["github_repo"]
            credential_id = hashlib.sha256(token.encode()).hexdigest()
            feed = read_live(repo, credential_id, token)
            fixed, rolling, status = feed[:3]
            data_revision = feed[3] if len(feed) > 3 else None
            st.session_state["_last_feed"] = feed
        except Exception as exc:
            logging.warning("FFA live feed unavailable: %s", type(exc).__name__)
            saved = st.session_state.get("_last_feed")
            if saved is None:
                st.error("Market data is temporarily unavailable.")
                failed_at=time.monotonic()
                @st.fragment(run_every='120s')
                def retry_initial_feed():
                    st.caption('Retrying automatically every two minutes. The global update button remains available.')
                    if time.monotonic()-failed_at<100:return
                    try:fresh=read_live(repo,credential_id,token)
                    except Exception:return
                    st.session_state['_last_feed']=fresh
                    st.rerun(scope='app')
                retry_initial_feed()
                return
            fixed, rolling, status = saved[:3]
            data_revision = saved[3] if len(saved) > 3 else None
            fallback = True
        try:
            revision, archive = read_manifest(repo, credential_id, token)
        except Exception as exc:
            logging.warning("FFA archive index unavailable: %s", type(exc).__name__)
            st.warning("Historical assessments are temporarily unavailable. Showing the latest feed.")
    else:
        fixed, rolling, status, data_revision = read_demo()
    if not isinstance(fixed,pd.DataFrame):fixed,rolling=frame(fixed),frame(rolling)
    if live:
        @st.fragment(run_every='120s')
        def watch_market():
            try:
                fresh=read_live(repo,credential_id,token)
                if fresh[3]!=data_revision:
                    st.session_state['_last_feed']=fresh
                    st.rerun(scope='app')
            except Exception:st.caption('Automatic quote check unavailable; last loaded data is retained.')
        watch_market()
    if live:
        from ffa.freshness import audit
        current_status=next((s for s in status if s.get('vessel')==vessel),{})
        evaluated=audit({'quotes':dict(enumerate(fixed.to_dict('records'))),'status':{vessel:current_status}},vessel,failed=current_status.get('status')=='failed')
        status=[dict(s,assessments=evaluated) if s.get('vessel')==vessel else s for s in status]
    show_status(status, vessel, live, fallback)
    if live and any(c.get('status') in ('Delayed','Failed') for c in evaluated.values()):
        count=len(set(d for c in evaluated.values() for d in c.get('missing_dates',[])))
        detail=f'{count} missing publication date(s)' if count else 'latest quotes or historical recovery are not verified'
        st.warning(f'Saved market data is delayed or incomplete ({detail}). Prior quote dates remain visible. Use Update market data to retry collection and gap recovery.')
        recovery_message=current_status.get('recovery',{}).get('message')
        if recovery_message:st.caption('Historical recovery remains incomplete. Check the private Baltic Latest job logs and historical data entitlement.')

    if not isinstance(fixed, pd.DataFrame):
        fixed, rolling = frame(fixed), frame(rolling)
    market_data = fixed[fixed.vessel.eq(vessel)]
    if market_data.empty:
        st.title(VESSELS[vessel])
        st.info("No assessments are available for this vessel class.")
        return

    quote_day = market_data.quote_day.max()
    for kind in ("BFA", "Spot"):
        last = market_data.loc[market_data.kind.eq(kind), "quote_day"].max()
        if pd.notna(last):
            st.sidebar.caption(f"{kind} · {last:%d %b %Y}")
    source = "Baltic Exchange assessments" if live else "Synthetic demonstration data"
    products = sorted(market_data["product"].unique())
    preferred = default_product(market_data, vessel)
    product = choice("Benchmark", products, f"{vessel}_benchmark", preferred, container=benchmark_area) if navigation=='Market Dashboard' else preferred
    if navigation=='Market Dashboard':st.markdown(
        f'<div class="ffa-hero"><div class="ffa-kicker">Market monitor / Dry bulk</div>'
        f'<h1 class="ffa-title">{VESSELS[vessel]} · {html.escape(product)}</h1>'
        f'<div class="ffa-meta">{source} &nbsp;·&nbsp; Latest class quote {quote_day:%d %b %Y}</div></div>',
        unsafe_allow_html=True,
    )
    history_starts = archive.get("first_dates", {}).get(vessel, {})
    global_first = min(fixed.quote_day.min().date(),
                       *(pd.Timestamp(value).date() for value in history_starts.values())) if history_starts else fixed.quote_day.min().date()
    global_first=min([global_first,*[pd.Timestamp(d).date() for values in archive.get('first_dates',{}).values() for d in values.values()]])
    observed_days = market_data.loc[market_data["product"].eq(product), "quote_day"]
    first = min(observed_days.min().date(), pd.Timestamp(history_starts.get(product, observed_days.min())).date())
    last = observed_days.max().date()
    stamp = (repo, credential_id, data_revision, revision)
    workspace = st.session_state.get("_market_workspace")
    if not isinstance(workspace, MarketWorkspace) or workspace.revision != stamp or data_revision is None:
        workspace = MarketWorkspace(fixed, rolling, stamp, revision, max_views=12)
        st.session_state["_market_workspace"] = workspace

    def tenor_choice(key):
        present = market_data[market_data["product"].eq(product) & market_data.kind.eq("BFA")].tenor
        available = [tenor for tenor in TENORS if tenor in set(present)]
        return choice("Delivery", available, key, control="radio", horizontal=True,
                      format_func=TENORS.get) if available else None

    def latest_forward(tenor):
        source=module_workspace("forward").fixed
        observed=source[source.vessel.eq(vessel)&source["product"].eq(product)&source.kind.eq("BFA")&source.tenor.eq(tenor)]
        return observed.quote_day.max().date() if not observed.empty else last

    def load_window(start, end, scope_vessel, scope_product):
        if not archive:
            return frame([])
        warmup = (start - timedelta(days=60)).replace(month=1, day=1)
        years = tuple(year for year in archive["years"] if warmup.year <= int(year) <= end.year)
        if not years:
            return frame([])
        try:
            history=read_history(repo, credential_id, revision, years, warmup, end, token,
                                 vessel=scope_vessel, product=scope_product)
            if history.attrs.get('missing_years'):
                st.caption('Some archive years are unavailable: '+', '.join(map(str,history.attrs['missing_years']))+'. Available observations are retained; missing quotes are not filled.')
            return history
        except Exception:
            st.warning("Historical assessments are temporarily unavailable. Showing the latest feed.")
            missing = frame([])
            missing.attrs["history_unavailable"] = True
            return missing

    def module_workspace(module):
        saved=st.session_state.get("_panel_workspace_"+module)
        return saved[1] if saved and saved[0]==stamp else workspace

    def panel_refresh(module):
        counter="_panel_refresh_"+module
        if st.button("Refresh",key=module+"_local_refresh",help="Reload saved quotes and recompute this module only. No collection task is started."):
            try:
                with st.spinner("Reloading saved quotes…"):
                    if live:
                        read_live.clear(repo,credential_id,token)
                        fresh=read_live(repo,credential_id,token)
                    else:
                        fresh=read_demo()
                count=st.session_state.get(counter,0)+1
                st.session_state[counter]=count
                scoped=MarketWorkspace(fresh[0],fresh[1],(stamp,count),revision,max_views=12)
                st.session_state["_panel_workspace_"+module]=(stamp,scoped)
            except Exception:
                st.warning("Could not reload saved quotes. Current data and selections are retained.")
        return st.session_state.get(counter,0)

    def panel_last(module):
        rows=module_workspace(module).fixed
        rows=rows[rows.vessel.eq(vessel)&rows["product"].eq(product)]
        return rows.quote_day.max().date() if not rows.empty else last

    def inputs(start,end,*,wide=False,seasonal=False,module=None):
        source=module_workspace(module) if module else workspace
        return source.view(vessel,product,start,end,load_window,wide=wide,seasonal=seasonal)

    if navigation=='Position Management':
        @st.fragment
        def account_panel():
            def account_loader(start,end):
                all_starts=[pd.Timestamp(d).date() for products0 in archive.get('first_dates',{}).values() for d in products0.values()]
                initial=min([fixed.quote_day.min().date(),*all_starts]) if start is None else start
                return inputs(initial,end,wide=True,module='positions').fixed
            position_management(account_loader,lambda:module_workspace('positions').fixed.quote_day.max().date(),panel_refresh,
                                lambda:module_workspace('positions').revision,synthetic=not live)
        account_panel()
        persist_preferences('global')
        return

    @st.fragment
    def spot_panel():
        section(2, "Spot Market", "Spot trends and seasonal comparisons.")
        key = f"{vessel}_spot_{product}"
        panel_refresh("spot")
        current_last=panel_last("spot")
        spot_product='S11TC' if vessel=='SMX' and 'S11TC' in products else product
        key=f'{vessel}_spot_{spot_product}'
        scope=module_workspace('spot').fixed
        actual=scope[scope.vessel.eq(vessel)&scope['product'].eq(spot_product)&scope.kind.eq('Spot')]
        if actual.empty:st.info('No Spot observations for this exact benchmark.');return
        current_last=actual.quote_day.max().date()
        spot_first=min(actual.quote_day.min().date(),pd.Timestamp(history_starts.get(spot_product,actual.quote_day.min())).date())
        bounds=tuple(d.date() for d in window(spot_first,current_last,key))
        if bounds[0]>bounds[1]:st.info('Choose a start date before the end date.');return
        view=module_workspace('spot').view(vessel,spot_product,spot_first,current_last,load_window,seasonal=True)
        spot_analysis(view.local,view.days,tuple(pd.Timestamp(d) for d in bounds),key)
        spot_rows=view.fixed[view.fixed.vessel.eq(vessel)&view.fixed['product'].eq(spot_product)&view.fixed.kind.eq('Spot')&view.fixed.price.notna()]
        available=sorted(spot_rows.quote_day.dt.year.unique().tolist(),reverse=True)
        years=multi('Compare years',available,key+'_years',available[:5],len(available)) if available else []
        st.markdown('**Spot Seasonality**')
        seasonality({leg:source for leg,source in view.local.items() if leg[2]=='Spot'},view.days,years,key,spot_only=True)
        persist_preferences(key)

    @st.fragment
    def curve_panel():
        st.markdown("**Forward curve · delivery snapshot**")
        key = f"{vessel}_curve_{product}"
        tenor = tenor_choice(key + "_tenor")
        latest = latest_forward(tenor)
        offset = choice("Snapshots", ["7D", "30D", "Custom"], key + "_snapshots", control="segmented_control")
        targets = [latest, latest - timedelta(days=7 if offset == "7D" else 30)]
        if offset == "Custom":
            with st.popover("Assessment dates"):
                count = choice("Snapshots", [1, 2, 3, 4], key + "_count", 2, control="segmented_control")
                targets = [calendar(f"Assessment {i + 1}", key + f"_date_{i}",
                                    max(global_first, latest - timedelta(days=7 * i)), global_first, latest)
                           for i in range(count)]
        view = inputs(min(targets),max(targets),wide=True,module="forward")
        current = view.fixed[view.fixed.vessel.eq(vessel) & view.fixed["product"].eq(product)]
        curves(current, view.fixed, tenor, [pd.Timestamp(day) for day in targets], key)
        persist_preferences(key)

    @st.fragment
    def changes_panel():
        st.markdown("**Curve changes · matched deliveries**")
        key = f"{vessel}_changes_{product}"
        tenor = tenor_choice(key + "_tenor")
        latest = latest_forward(tenor)
        mode = choice("Analysis", ["Repricing", "Heatmap"], key + "_view", control="segmented_control",
                      label_visibility="collapsed")
        targets, lookback = [latest, latest - timedelta(days=7)], 20
        if mode == "Heatmap":
            lookback = choice("Assessments", [20, 60, 120], key + "_lookback", control="segmented_control",
                              format_func=lambda count: f"{count}D")
        else:
            with st.popover("Repricing dates"):
                custom = choice("Dates", ["Latest vs 7D ago", "Custom"], key + "_dates", control="segmented_control")
                if custom == "Custom":
                    targets = [calendar("To", key + "_to", latest, global_first, latest),
                               calendar("From", key + "_from", max(global_first, targets[1]), global_first, latest)]
        view = inputs(min(*targets,latest-timedelta(days=lookback*2+20)),max(targets),module="forward")
        curve_changes(view.fixed, tenor, mode, [pd.Timestamp(day) for day in targets], lookback, key)
        persist_preferences(key)

    @st.fragment
    def forward_panel():
        section(3, "Forward Market", "Compare prices, spreads and forward curves.")
        key = f"{vessel}_forward_{product}"
        panel_refresh("forward")
        curve_panel()
        st.markdown('**Price Explorer**')
        loader=lambda *args,**kwargs:inputs(*args,module='forward',**kwargs)
        explorer(loader,(pd.Timestamp(global_first),pd.Timestamp(panel_last('forward'))),global_first,panel_last('forward'),key)
        quotes=inputs(max(global_first,panel_last('forward')-timedelta(days=150)),panel_last('forward'),wide=True,module='forward')
        recent_bfa(quotes.fixed[quotes.fixed.vessel.eq(vessel)],panel_last('forward'),key)
        with st.expander('Repricing'):
            if toggle('Show repricing',key+'_repricing'):changes_panel()
        persist_preferences(key)

    @st.fragment
    def forecast_panel():
        section(1, "Forecast", "Spot and fixed-contract BFA forecasts, replay and prospective review.")
        refresh_version=panel_refresh("forecast")
        current_last=panel_last("forecast")
        target=choice("Forecast target",["Spot Forecast","BFA Forecast"],f"{vessel}_{product}_forecast_target",control="segmented_control")
        kind="Spot" if target=="Spot Forecast" else "BFA"
        key=f"{vessel}_bfa_path_{product}" if kind=="BFA" else f"{vessel}_spot_forecast_{product}"
        start=first
        with st.spinner("Loading forecast data…"):
            view=inputs(start,current_last,seasonal=True,module="forecast")
        unified_forecast(view.fixed,(stamp,refresh_version),vessel,product,key,kind,synthetic=not live,repo=repo,credential_id=credential_id,token=token)
        persist_preferences(key)

    @st.fragment
    def research_panel():
        section(4, "Market Research", "Market relationships, seasonal analogies and potential leading signals.")
        key = f"{vessel}_correlation_{product}"
        refresh_version=panel_refresh("correlation")
        current_last=panel_last("correlation")
        loader=lambda start,end,wide=False:inputs(start,end,wide=wide,module="correlation")
        automatic_correlation_view(loader,first,current_last,key,(stamp,refresh_version),vessel,product,BENCHMARKS)
        with st.expander('Custom correlation analysis'):
            if toggle('Enable custom analysis',key+'_custom'):
                custom_loader=lambda start,end,wide=False:inputs(global_first if wide else start,end,wide=wide,module='correlation')
                correlation_view(custom_loader,first,current_last,key+'_custom_view')
        with st.expander('Existing signal validation'):
            if toggle('Show Spot/BFA out-of-sample validation',key+'_backtest'):
                start=max(first,current_last-timedelta(days=365*5))
                view=inputs(max(first,start-timedelta(days=730)),current_last,module='correlation')
                st.caption('Retained Spot/BFA walk-forward research; separate from correlations of the selected factors. No new regression or PCA model is added.')
                predictive_view(view.fixed,(pd.Timestamp(start),pd.Timestamp(current_last)),key+'_predictive','Forecast backtest',(stamp,start,current_last,refresh_version))
        persist_preferences(key)

    forecast_panel()
    spot_panel()
    forward_panel()
    research_panel()
    persist_preferences("global")


if __name__ == "__main__":
    main()
