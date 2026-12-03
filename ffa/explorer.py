"""One chart for outright prices, seasonal overlays and paired comparisons."""
import pandas as pd
import streamlit as st

from .analytics import monthly_spot, options, period_means, seasonal, timeline, unit_label
from .preferences import choice, multi, toggle
from .quote_views import window, changes, bars
from .series import inventory,select_series,source_frame,basis_frame,calendar_index,calendar_axis,reference_year
from .ui import FREQUENCIES, chart, date_axis, display, draw_segments, mark_rolls, rolling_leg, series_name


def compare_prices(series, mode, base):
    """Align exact assessment dates before deriving prices or rebasing."""
    dates = series[0].index
    for item in series[1:]:
        dates = dates.union(item.index)
    raw = pd.concat([item.price.reindex(dates) for item in series], axis=1, ignore_index=True)
    common = raw.dropna()
    if mode == "Normalized":
        common = common.loc[common.ne(0).all(axis=1)]
        if common.empty:
            return [], None
        start = common.index[0]
    else:
        start = None
    output = []
    for index, item in enumerate(series):
        if mode in ("Difference", "Ratio") and index == base:
            continue
        result = item.reindex(dates).copy()
        if mode == "Normalized":
            result["price"] = (100 * raw[index] / raw.loc[start, index]).where(raw.notna().all(axis=1))
            result = result.loc[start:]
        elif mode in ("Difference", "Ratio"):
            result["price"] = (raw[index] - raw[base] if mode == "Difference" else
                               raw[index] / raw[base].where(raw[base].abs().gt(1e-12)))
            # Either leg's delivery change breaks a paired series.
            reference = series[base].reindex(dates)
            if "Observed" in reference:
                result["Reference observed"] = reference.Observed
            segments = pd.concat([result.segment.ffill(), reference.segment.ffill()], axis=1)
            result["segment"] = segments.ne(segments.shift()).any(axis=1).cumsum()
            result["kind"] = "Derived"
            roll = reference.roll_from.notna() & result.roll_from.isna()
            result.loc[roll, ["roll_from", "roll_to"]] = reference.loc[roll, ["roll_from", "roll_to"]]
        output.append((index, result))
    return output, start


def _monthly(data, bounds):
    means = period_means(data, "price", "M", bounds)
    if means.empty:
        return means.set_index("date")
    result = means.set_index("date")
    months = pd.Series(result.index.to_period("M").asi8, index=result.index)
    result["segment"] = months.diff().gt(1).cumsum()
    return result


def _aggregate(data, frequency, bounds):
    if frequency == "Daily":
        return data
    result = period_means(data, "price", FREQUENCIES[frequency], bounds).set_index("date")
    if not result.empty:
        periods = result.index.to_period(FREQUENCIES[frequency]).asi8
        gaps = pd.Series(periods, index=result.index).diff().gt(1)
        result["segment"] = (result.segment.ne(result.segment.shift()) | gaps).cumsum()
    return result


def explorer(load, bounds, first, last, key):
    from .statistical import difference,intervals
    axis=choice('Time Axis',['Actual Date','Calendar Overlay'],key+'_axis',control='segmented_control')
    mode=choice('Compare Mode',['Absolute','Normalized','Difference','Ratio','Basis','Basis %'],key+'_mode',control='segmented_control')
    frequency=choice('Frequency',list(FREQUENCIES),key+'_freq',control='segmented_control')
    overlay=axis=='Calendar Overlay'
    bounds=pd.Timestamp(first),pd.Timestamp(last)
    view=load(*(d.date() for d in bounds),wide=True)
    series=options(view.fixed,view.rolling)
    candidates,labels=inventory(series,bounds)
    if not candidates:st.info('No stored prices in this interval.');return
    preferred=[k for k in view.local if k in candidates and k[2]=='Spot'][:1]
    near=next((k for k in view.local if k in candidates and k[6]=='Rolling' and k[7]=='+1MON'),None)
    if near:preferred.append(near)
    selected=select_series(candidates,labels,key+'_series',last,preferred)
    if not selected:st.caption('Select prices to compare.');return
    if len({k[3:5] for k in selected})>1:
        st.info('These prices have incompatible quote units. Choose a common currency and unit.');return
    base=choice('Base series',selected,key+'_base',selected[0],format_func=labels.get) if len(selected)>2 else selected[0]
    with st.popover('Statistical bands'):
        method=choice('Interval',['Standard deviation','Quantiles'],key+'_bands',control='segmented_control')
        st.caption('60 valid observations within each delivery segment. Standard deviation: mean ± 2σ; Quantiles: trailing 5% / 95%. Descriptive ranges, not price limits.')
    sessions=view.fixed.groupby(['vessel','product']).quote_day.unique()
    sources=[];legs=[];native_sources={}
    def align(data,leg):
        if not overlay:return [(labels[leg],data)]
        if leg[2]=='BFA' and leg[6]=='Fixed':
            start=candidates[leg][1].delivery_start.iloc[0]
            anchor=start.year-int(start.month==1)
            part=data.copy();part.index=calendar_index(part.index,anchor)
            return [(labels[leg],part)]
        if len(leg)==10:
            part=data.copy();part.index=calendar_index(part.index,int(leg[-1]));return [(labels[leg],part)]
        result=[]
        for year,part in list(data.groupby(data.index.year))[-5:]:
            part=part.copy();part.index=calendar_index(part.index,year);result.append((f'{labels[leg]} · {year}',part))
        return result
    for leg in selected:
        native=source_frame(leg,candidates,sorted(sessions.loc[leg[:2]]),bounds)
        native_sources[leg]=native
        for label,data in align(native,leg):sources.append((label,data));legs.append(leg)
    if not sources:return
    xs=[x for _,d in sources for x in d.index]
    limits=window(min(xs),max(xs),key+('_overlay' if overlay else '_actual'))
    if limits[0]>limits[1]:st.info('Choose a start date before the end date.');return
    def render(items,title,unit,statistics=False,suffix=''):
        st.markdown('**'+title+'**');fig=chart(unit,height=380)
        for i,(label,data) in enumerate(items):
            if data.empty:continue
            computed=intervals(data,method=method) if statistics else data
            aggregate=_aggregate(computed,frequency,(computed.index.min(),computed.index.max()))
            if aggregate.empty:continue
            if 'Observed' not in aggregate:
                aggregate['Observed']='Period mean; original assessment dates retained in source' if frequency!='Daily' else aggregate.index.strftime('%d %b %Y')
            fields=['Observed'];hover='%{customdata[0]}<br>%{y:,.2f}'
            if 'Reference observed' in aggregate:
                fields.append('Reference observed');hover='Series A: %{customdata[0]}<br>Series B: %{customdata[1]}<br>%{y:,.2f}'
            draw_segments(fig,aggregate,'price',label,i,hover,fields,level=not overlay and frequency=='Daily')
            if overlay or frequency!='Daily':mark_rolls(fig,data,name=label,index=i,seasonal_axis=overlay)
            if statistics:
                for col,name,dash in [('mean','Rolling mean','dash'),('upper','Upper band','dot'),('lower','Lower band','dot')]:
                    # Statistics use daily valid quotes before any display aggregation.
                    stat=_aggregate(computed.rename(columns={'price':'raw',col:'price'}),frequency,(computed.index.min(),computed.index.max())) if frequency!='Daily' else computed.rename(columns={'price':'raw',col:'price'})
                    draw_segments(fig,stat,'price',f'{label} · {name}',i,'%{x|%d %b}<br>%{y:,.2f}',dash=dash)
                valid=computed.dropna(subset=['price'])
                if len(valid):
                    row=valid.iloc[-1];n=int(row.samples) if pd.notna(row.samples) else 0
                    deviation=f'{row.price-row["mean"]:+,.2f}' if pd.notna(row['mean']) else 'Unavailable'
                    within=('Inside' if row.lower<=row.price<=row.upper else 'Outside') if pd.notna(row.lower) else 'Need 60 valid observations'
                    st.caption(f'{label} · Latest {row.price:+,.2f} · Deviation {deviation} · {within} · N {n}')
        if not fig.data:st.info('No same-date valid observations. Missing quotes are not filled.');return
        if statistics:fig.add_hline(y=0,line_color='#aab8c4',line_width=1)
        (calendar_axis if overlay else date_axis)(fig,limits)
        fig.update_xaxes(range=list(limits))
        display(fig,key+'_'+suffix)
    data=[d for _,d in sources];base_index=next((i for i,k in enumerate(legs) if k==base),0)
    actual_mode=mode if mode in ('Normalized','Ratio') else 'Absolute'
    if actual_mode in ('Normalized','Ratio') and len(data)<2:st.info('Select at least two prices.');return
    if actual_mode in ('Normalized','Ratio'):
        derived,_=compare_prices(data,actual_mode,base_index)
        main=[(sources[i][0]+(' ÷ '+sources[base_index][0] if actual_mode=='Ratio' else ''),d) for i,d in derived]
    else:main=sources
    render(main,'Price Comparison'+(' · '+actual_mode if actual_mode!='Absolute' else ''),'Index · base 100' if actual_mode=='Normalized' else 'Ratio' if actual_mode=='Ratio' else unit_label(*selected[0][3:5]),suffix='main')
    ambiguous=overlay and any(len(k)==8 and (k[2]=='Spot' or k[6]=='Rolling') for k in selected)
    if len(sources)>=2 and not ambiguous:
        pairs=[(0,1)] if len(sources)==2 else [(i,base_index) for i in range(len(sources)) if i!=base_index]
        spread=[(sources[a][0]+' − '+sources[b][0],difference(sources[a][1],sources[b][1])) for a,b in pairs]
        render(spread,'Seasonal Difference' if overlay else 'Difference',unit_label(*selected[0][3:5]),True,'difference')
        if overlay:st.caption('Different years aligned by calendar position; Seasonal Difference is not a same-day executable spread.')
    elif ambiguous:st.caption('Select year-specific Spot or Rolling entries for a Seasonal Difference; unqualified multi-year prices remain visible above.')
    if overlay:st.caption('Calendar reference: delivery year; January-start contracts use the preceding year. Spot / Rolling year entries use their quote year. Hover retains original dates.')
    basis=[];basis_pct=[]
    for leg in selected:
        if leg[2]!='BFA':continue
        spot_leg=next((k for k in series if k[:2]==leg[:2] and k[2]=='Spot' and k[3:5]==leg[3:5]),None)
        if spot_leg is None:
            st.caption(f'{labels[leg]}: matching Spot index unavailable. No cross-index basis is calculated.');continue
        native=native_sources[leg]
        spot=timeline(series[spot_leg][1],native.index)
        from .basis import basis_summary
        basis_summary(view.fixed,view.rolling,leg,candidates[leg][1],basis_frame(native,spot),False)
        for percent,output in [(False,basis),(True,basis_pct)]:
            output.extend(align(basis_frame(native,spot,percent),leg))
    if basis:
        render(basis,'Basis · BFA − Matching Spot',unit_label(*selected[0][3:5]),True,'basis')
        render(basis_pct,'Basis %','% of Matching Spot',True,'basis_pct')
        st.caption('Positive basis = forward premium; negative = discount. Neither establishes mispricing or convergence to daily Spot. Forecast settlement − BFA is a separate Valuation Gap.')
