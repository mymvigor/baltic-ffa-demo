import json
import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from ffa.explorer import difference_reference
from ffa.statistical import difference


def test_fixed_references_use_only_finite_paired_observations_inside_selection():
    days=pd.date_range('2026-01-01',periods=8)
    a=pd.DataFrame({'price':[999,10,20,np.nan,40,50,np.inf,999],'segment':1},index=days)
    b=a.assign(price=[0,1,np.nan,3,4,5,6,0])
    spread=difference(a,b)
    refs=difference_reference(spread,(days[1],days[-2]))
    valid=[9,36,45] # missing either leg and infinity are excluded; outer 999s are outside
    assert refs['samples']==3
    for name,q in [('upper',.95),('lower',.05),('median',.5)]:
        assert refs[name]==pytest.approx(np.quantile(valid,q))
    assert difference_reference(spread,(days[2],days[3])) is None


def test_each_mode_renders_one_chart_and_difference_references_follow_range():
    app=AppTest.from_string('''
import pandas as pd
from test_basis_correlation import fixture
from ffa.analytics import options
from ffa.workspace import MarketView
from ffa.explorer import explorer
f=fixture();f.loc[f.identity.eq('2027-01-01') & f.quote_day.eq(pd.Timestamp('2026-10-01')),'price']=float('nan')
v=MarketView(f,f.iloc[:0],pd.DatetimeIndex(sorted(f.quote_day.unique())),options(f,f.iloc[:0]))
explorer(lambda *args,**kwargs:v,(f.quote_day.min(),f.quote_day.max()),f.quote_day.min().date(),f.quote_day.max().date(),'modes')
''',default_timeout=30).run()
    series=next(w for w in app.multiselect if w.label=='Series')
    # Choose two contemporaneous, same-unit fixed contracts.
    from test_basis_correlation import fixture
    from ffa.analytics import options
    f=fixture();legs=[k for k in options(f,f.iloc[:0]) if k[6]=='Fixed' and k[7] in ('2026-12-01','2027-01-01')]
    series.set_value(legs).run()
    for mode in ('Absolute','Normalized','Ratio','Basis','Basis %','Difference','Absolute'):
        next(w for w in app.get('segmented_control') if w.label=='Compare Mode').set_value(mode).run()
        assert not app.exception
        plots=app.get('plotly_chart');assert len(plots)==1
        spec=json.loads(plots[0].proto.spec)
        fixed=[t for t in spec['data'] if any(word in t['name'] for word in ('Upper (95%)','Median (50%)','Lower (5%)'))]
        assert len(fixed)==(3 if mode=='Difference' else 0)
        assert not any(w.label in ('Interval','Statistical bands') for w in app.selectbox)
        if mode=='Difference':
            assert all(t['y'][0]==t['y'][1] and len(t['x'])==2 for t in fixed)
            assert len(spec['data'])==4 # one A-B curve and exactly three fixed references
    next(w for w in app.get('segmented_control') if w.label=='Compare Mode').set_value('Difference').run()
    next(w for w in app.get('segmented_control') if w.label=='Time range').set_value('Custom').run()
    next(w for w in app.date_input if w.label=='From').set_value(pd.Timestamp('2026-09-01').date()).run()
    next(w for w in app.date_input if w.label=='To').set_value(pd.Timestamp('2026-10-05').date()).run()
    rows=f[f.identity.isin(['2026-12-01','2027-01-01'])].pivot(index='quote_day',columns='identity',values='price')
    rows.loc[pd.Timestamp('2026-10-01'),'2027-01-01']=np.nan
    expected=(rows['2026-12-01']-rows['2027-01-01']).loc['2026-09-01':'2026-10-05'].dropna()
    spec=json.loads(app.get('plotly_chart')[0].proto.spec)
    for name,q in [('Upper (95%)',.95),('Median (50%)',.5),('Lower (5%)',.05)]:
        trace=next(t for t in spec['data'] if name in t['name'])
        assert trace['y']==pytest.approx([expected.quantile(q)]*2)
    assert any(f'Valid paired samples: {len(expected)}' in c.value for c in app.caption)


def test_different_years_have_no_actual_spread_but_have_labelled_seasonal_spread():
    from test_bugfixes import explorer_app,explorer_fixture
    from ffa.analytics import options
    app=explorer_app();f=explorer_fixture()
    legs=[k for k in options(f,f.iloc[:0]) if k[-1] in ('2025-12-01','2026-12-01')]
    next(w for w in app.multiselect if w.label=='Series').set_value(legs).run()
    next(w for w in app.get('segmented_control') if w.label=='Compare Mode').set_value('Difference').run()
    assert not app.exception and not app.get('plotly_chart')
    assert any('No same-date valid observations' in w.value for w in app.info)
    next(w for w in app.get('segmented_control') if w.label=='Time Axis').set_value('Calendar Overlay').run()
    assert not app.exception and len(app.get('plotly_chart'))==1
    spec=json.loads(app.get('plotly_chart')[0].proto.spec)
    assert len(spec['data'])==4
    assert all(t['y']==[-1.,-1.] for t in spec['data'][1:])
    assert any('Valid paired samples: 3' in w.value for w in app.caption)
    assert any('not a same-day executable spread' in w.value for w in app.caption)
