"""Spot and calendar-seasonal views using the existing dashboard chart system."""
import pandas as pd
import streamlit as st

from .analytics import indicators, monthly_spot, seasonal, timeline, unit_label
from .preferences import choice, toggle
from .quote_views import changes, bars, recent_spot, UP, DOWN, FLAT
from .ui import COLORS, VALUE_HOVER, bollinger_history, chart, date_axis, display, draw_segments, mark_rolls, series_name


def monthly_overlay(fig, source, bounds):
    values = monthly_spot(source).loc[bounds[0]:bounds[1]].copy()
    values["Month"] = values["month"].dt.strftime("%b %Y")
    values["First"] = values.first_day.dt.strftime("%d %b %Y")
    values["Last"] = values.last_day.dt.strftime("%d %b %Y")
    fig.add_scatter(
        x=values.index, y=values.price, name="Spot monthly mean", mode="lines+markers", connectgaps=False,
        line=dict(color=COLORS[4], width=2.5, dash="longdash"), marker=dict(size=6, symbol="square"),
        customdata=values[["Month", "samples", "First", "Last"]],
        hovertemplate="<b>Spot monthly mean · %{customdata[0]}</b><br>%{y:,.3~f}"
                      "<br>%{customdata[1]} assessments<br>%{customdata[2]} – %{customdata[3]}<extra></extra>",
    )


def spot_analysis(local, days, bounds, key):
    choices = [leg for leg in local if leg[2] == "Spot"]
    if not choices:
        st.info("No Spot assessments for this benchmark.")
        return
    leg = choice("Spot quote unit", choices, key + "_unit", format_func=lambda item: unit_label(*item[3:5])) if len(choices) > 1 else choices[0]
    data = indicators(timeline(local[leg][1], days))
    visible = data.loc[bounds[0]:bounds[1]].dropna(subset=["price"])
    if visible.empty:
        st.info("No Spot assessments in the selected dates.")
        return
    observed=changes(data).dropna(subset=['price'])
    last=observed.iloc[-1];five=observed.price.iloc[-1]-observed.price.iloc[-6] if len(observed)>=6 else float('nan')
    five_pct=100*five/observed.price.iloc[-6] if len(observed)>=6 and observed.price.iloc[-6]>0 else float('nan')
    for container,(title,value) in zip(st.columns(5),[('Latest Spot',last.price),('Daily Change',last.change),('Daily Change %',last.change_pct),('5D Change',five),('5D Change %',five_pct)]):
        text=(format(value,',.2f' if title=='Latest Spot' else '+,.2f')+('%' if '%' in title else '')) if pd.notna(value) else '—'
        color='#243b52' if title=='Latest Spot' else UP if pd.notna(value) and value>0 else DOWN if pd.notna(value) and value<0 else FLAT
        container.markdown(f'**{title}**<div style="font-size:1.55rem;color:{color}">{text}</div>',unsafe_allow_html=True)
    unit=unit_label(*leg[3:5])
    st.caption(f'{unit} · Latest assessment {observed.index[-1]:%d %b %Y}. Valid quotes only; no filled prices.')
    st.markdown('**Spot · MA5 / MA20 · Bollinger bands**')
    fig=chart(unit,height=440)
    for column,name,index in [('lower','Lower band',3),('upper','Upper band',3),('price','Spot',0),('ma5','MA5',1),('ma20','MA20',2)]:
        draw_segments(fig,data.loc[bounds[0]:bounds[1]],column,name,index,VALUE_HOVER,dash='dot' if column in ('lower','upper') else None)
    date_axis(fig,bounds);display(fig,key+'_trend')
    st.markdown('**Spot · Daily Change**')
    fig=chart(unit,height=300);bars(fig,observed.loc[bounds[0]:bounds[1]])
    fig.add_hline(y=0,line_color='#abb9c4',line_width=1);date_axis(fig,bounds);display(fig,key+'_daily')
    recent_spot(data,key)


def seasonality(local, days, years, key, spot_only=False):
    choices = [leg for leg in local if leg[2] == "Spot" or (not spot_only and leg[6] == "Rolling")]
    if not choices or not years:
        st.info("Select years with Spot or Rolling assessments.")
        return
    choices.sort(key=lambda leg: (leg[2] != "Spot", leg[5] != "month", local[leg][0]))
    leg = choice("Seasonal series", choices, key + "_series",
                 format_func=lambda item: f"{series_name(item, local)} · {'Spot' if item[2] == 'Spot' else 'Rolling'} · {unit_label(*item[3:5])}") if len(choices) > 1 else choices[0]
    frequency = choice("Seasonal frequency", ["Daily", "Monthly mean"],
                       key + str(leg) + "_frequency", control="segmented_control") if leg[2]=="Spot" else "Daily"
    source = local[leg][1]
    full = timeline(source, days)
    if frequency == "Monthly mean":
        view = monthly_spot(source)
        view["Assessment"] = view.index.strftime("%d %b %Y")
        view.index = pd.DatetimeIndex(view["month"])
        view["segment"] = 1
    else:
        view = full.copy()
        view["Assessment"] = view.index.strftime("%d %b %Y")
    aligned = seasonal(view)
    fig = chart(unit_label(*leg[3:5]), height=345)
    fig.update_xaxes(title="Calendar month / day", tickformat="%b", dtick="M1", tick0="2000-01-01",
                     range=["2000-01-01", "2000-12-31"])
    coverage = []
    for index, year in enumerate(sorted(years, reverse=True)):
        actual = source[source.quote_day.dt.year.eq(year) & source.price.notna()]
        if actual.empty:
            continue
        part = aligned[aligned.year.eq(year)].set_index("season_day")
        coverage_text = f"{actual.quote_day.min():%d %b %Y} – {actual.quote_day.max():%d %b %Y} · {len(actual)} assessments"
        draw_segments(fig, part, "price", str(year), index, "%{customdata[0]}<br><b>%{y:,.3~f}</b><br>%{meta[0]}",
                      ["Assessment"], meta=[coverage_text])
        if leg[6] == "Rolling":
            mark_rolls(fig, part, name=str(year), index=index, seasonal_axis=True)
        coverage.append({"Year": year, "First assessment": f"{actual.quote_day.min():%d %b %Y}",
                         "Last assessment": f"{actual.quote_day.max():%d %b %Y}", "Assessments": len(actual)})
    if fig.data:
        date_axis(fig,(pd.Timestamp("2000-01-01"),pd.Timestamp("2000-12-31")))
        fig.update_xaxes(tickformat="%b",dtick="M1")
        display(fig, key + "_seasonality")
    else:
        st.info("No assessments for this series in the selected years.")
    if len(coverage) < 3:
        st.info("Fewer than three years are available for this series. Compare at least three, preferably five, well-covered years before interpreting seasonality.")
    st.caption("Observed prices only. Partial years are not extrapolated; coverage does not certify a complete trading calendar. "
               "February 29 keeps its own calendar position. " +
               ("Rolling prices are unadjusted, with breaks and dated diamonds at contract rolls." if leg[6] == "Rolling" else
                "Monthly means use stored daily assessments; the latest month is month-to-date." if frequency == "Monthly mean" else ""))
    if coverage:
        newest = coverage[0]
        st.caption(f"{newest['Year']} through {newest['Last assessment']}. Exact yearly coverage and sample counts are shown on hover.")
