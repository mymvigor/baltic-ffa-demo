from copy import deepcopy
from datetime import datetime,timezone,date
import base64,json,statistics
import numpy as np
import pandas as pd
import pytest
from ffa.freshness import expected_date,audit
from ffa.statistical import difference,intervals
from ffa.positions import calculate,empty_book,validate_trade
from ffa.position_pnl import contract_histories,current_cycle
from ffa.position_store import load,save,PATH
from ffa.position_sync import contract_catalog
from ffa.auto_correlation import change_transform
from test_positions import ledger,quotes,trade
from test_position_sync import Response


def test_distinct_calendars_weekend_and_unverified_year():
    def at(text):return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
    assert expected_date('Spot',at('2026-12-30T00:00'))==date(2026,12,24)
    assert expected_date('BFA',at('2026-12-30T00:00'))==date(2026,12,29)
    assert expected_date('Spot',at('2026-11-29T00:00'))==date(2026,11,27)
    assert expected_date('BFA',at('2027-01-02T00:00'))==date(2026,12,31)
    assert expected_date('Spot',at('2028-05-02T00:00')) is None


def test_spot_and_bfa_missing_independently_and_main_contract_coverage():
    instant=datetime(2026,11,26,tzinfo=timezone.utc)
    rows=[dict(vessel='PMX',product='P5TC',kind=k,currency='USD',unit='day',quote_day=d,tenor='month' if k=='BFA' else 'spot',delivery_end='2026-12-31',delivery_start='2026-12-01') for k,d in [('Spot','2026-11-24'),('BFA','2026-11-25')]]
    payload={'quotes':dict(enumerate(rows))}
    result=audit(payload,'PMX',instant)
    assert result['Spot']['status']=='Delayed' and result['BFA']['status']=='Current'
    rows[0]['quote_day']='2026-11-25';rows[1]['quote_day']='2026-11-24'
    result=audit(payload,'PMX',instant,failed=True)
    assert result['Spot']['status']=='Current' and result['BFA']['status']=='Failed'
    assert result['BFA']['missing_contracts']
    rows[1]['quote_day']='2026-11-25'
    assert all(r['status']=='Current' for r in audit(payload,'PMX',instant).values())


def test_difference_trailing_bands_independently_and_no_roll_leakage():
    days=pd.bdate_range('2026-01-02',periods=125)
    a=pd.DataFrame({'price':np.arange(125.)+200,'segment':1},index=days)
    b=a.assign(price=100.)
    d=difference(a,b);r=intervals(d)
    assert d.price.iloc[0]==100 and r['mean'].iloc[:59].isna().all()
    sample=list(range(100,160));assert r['mean'].iloc[59]==statistics.mean(sample)
    assert r.upper.iloc[59]==pytest.approx(statistics.mean(sample)+2*statistics.pstdev(sample))
    changed=d.copy();changed.loc[days[90]:,'price']+=1e6
    pd.testing.assert_frame_equal(intervals(changed).iloc[:90],r.iloc[:90])
    d.loc[days[61]:,'segment']=2
    assert intervals(d)['mean'].iloc[61:120].isna().all()
    quantile=intervals(difference(a,b),method='Quantiles')
    assert quantile.lower.iloc[59]==pytest.approx(np.quantile(sample,.05))
    b.loc[days[10],'price']=np.nan
    assert pd.isna(difference(a,b).price.iloc[10])


def test_cycle_reversal_fee_split_and_account_daily_components():
    _,h,detail=calculate(ledger()[:4],quotes(),'2026-11-05')
    path=contract_histories(detail)['dec'];cycle=current_cycle(path)
    assert cycle.Date.min()==pd.Timestamp('2026-11-05')
    assert cycle['Realized P&L'].iloc[-1]==pytest.approx(-.75)
    assert cycle['Total P&L'].iloc[-1]==pytest.approx(49.25)
    assert h['Total P&L'].iloc[-1]==-160
    np.testing.assert_allclose(h['Daily P&L'],h['Daily Realized P&L']+h['Daily Unrealized P&L'])
    reopened=ledger()+[trade(7,'Buy',2,70,1)]
    _,h,detail=calculate(reopened,quotes(),'2026-11-08')
    cycle=current_cycle(contract_histories(detail)['dec'])
    assert cycle.Date.min()==pd.Timestamp('2026-11-08') and cycle['Realized P&L'].iloc[-1]==-1
    assert h['Realized P&L'].iloc[-1]==-141


class Accounts:
    def __init__(self,legacy):self.files={PATH:deepcopy(legacy)};self.puts=0
    def request(self,method,path='',**kw):
        if path.startswith('/git/ref/'):return Response(200,{})
        name=path.removeprefix('/contents/')
        if method=='GET':
            if name not in self.files:return Response(404,{})
            return Response(200,{'sha':name,'encoding':'base64','content':base64.b64encode(json.dumps(self.files[name]).encode()).decode()})
        assert method=='PUT';self.puts+=1
        if name in self.files:assert kw['json']['sha']==name
        else:assert 'sha' not in kw['json']
        self.files[name]=json.loads(base64.b64decode(kw['json']['content']))
        return Response(201,{'content':{'sha':name}})


def test_accounts_legacy_simulation_only_and_same_contract_cannot_net():
    legacy=empty_book();legacy['trades']=[trade(1,'Buy',5,100)]
    storage=Accounts(legacy)
    sim,sha=load(storage,account='simulation');live,_=load(storage,account='live')
    assert len(sim['trades'])==1 and sha is None and not live['trades'] and storage.puts==0
    candidate=deepcopy(live);candidate['trades']=[trade(1,'Sell',5,100)]
    save(storage,live,candidate,account='live')
    sim,_=load(storage,account='simulation');live,_=load(storage,account='live')
    assert calculate(sim['trades'],quotes(),'2026-11-03')[0]['Net Position'].iloc[0]==5
    assert calculate(live['trades'],quotes(),'2026-11-03')[0]['Net Position'].iloc[0]==-5
    assert storage.files[PATH]==legacy
    updated=deepcopy(sim);updated['settings']['loss_limit']=12345
    save(storage,sim,updated,account='simulation')
    assert load(storage,account='live')[0]['settings']['loss_limit']==25000


def test_tonnes_are_actual_exposure_and_changes_do_not_cross_roll():
    t={**trade(1,'Buy',100,20),'unit':'tonne','quantity_unit':'tonnes','multiplier':1}
    fixed=quotes().assign(unit='tonne',price=22.)
    assert calculate([t],fixed,'2026-11-03')[0]['Unrealized P&L'].iloc[0]==200
    catalog=contract_catalog(fixed);assert catalog['dec']['quantity_unit']=='tonnes'
    with pytest.raises(ValueError):validate_trade({**t,'quantity_unit':'days'})
    data=pd.DataFrame({'price':np.arange(30.)+100,'segment':[1]*15+[2]*15},index=pd.bdate_range('2026-01-01',periods=30))
    changed=change_transform(data,'Changes 5D')
    assert changed.price.iloc[15:20].isna().all() and changed.price.iloc[20]==5
