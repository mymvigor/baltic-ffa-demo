from contextlib import contextmanager
from datetime import datetime,timezone
import pytest
from streamlit.testing.v1 import AppTest
import ffa.refresh as refresh
import ffa.preferences as preferences


class Response:
    def __init__(self,status,value=None):self.status_code=status;self.value=value
    def json(self):return self.value


class Actions:
    def __init__(self,status):self.status=status;self.dispatches=0;self.finished=False
    def request(self,method,path='',**kwargs):
        if path=='':return Response(200,{'default_branch':'production'})
        if path.endswith('/dispatches'):
            assert kwargs['json']['ref']=='production';self.dispatches+=1
            return Response(self.status,{'workflow_run_id':7} if self.status==200 else None)
        if path.endswith('/runs'):
            rows=[{'id':7,'created_at':datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}] if self.dispatches else []
            return Response(200,{'workflow_runs':rows})
        if '/actions/runs/' in path:return Response(200,{'status':'completed' if self.finished else 'in_progress','conclusion':'failure' if self.finished else None})
        return Response(200,{'state':'active'})


@pytest.mark.parametrize('status',[200,204])
def test_dispatch_response_default_branch_and_immediate_retry_after_failure(monkeypatch,status):
    actions=Actions(status)
    @contextmanager
    def connect(*args):yield actions
    monkeypatch.setattr(refresh,'connect',connect);refresh.refresh_gate.clear()
    run=refresh.start_refresh('private/repo','token')
    assert refresh.refresh_conclusion('private/repo','token',run) is None
    refresh.start_refresh('private/repo','token');assert actions.dispatches==1
    actions.finished=True;assert refresh.refresh_conclusion('private/repo','token',run)=='failure'
    refresh.start_refresh('private/repo','token');assert actions.dispatches==2


def test_global_update_remains_available_when_initial_read_fails(monkeypatch):
    monkeypatch.setattr(preferences,'restore_preferences',lambda:None)
    app=AppTest.from_string('''
import streamlit as st
import app as dashboard
def failing(*args):raise RuntimeError('offline')
failing.clear=lambda:None
dashboard.read_live=failing
dashboard.read_manifest=failing
dashboard.main()
''',default_timeout=20)
    app.secrets.update(mode='live',github_repo='private/repo',github_reader_token='reader')
    app.run();assert not app.exception
    assert any(b.label=='Update market data' for b in app.sidebar.button)
    assert any('temporarily unavailable' in e.value for e in app.error)
    next(b for b in app.sidebar.button if b.label=='Update market data').click().run()
    assert not app.exception and any('requires github_actions_token' in c.value for c in app.caption)


def test_unresolved_contract_dates_do_not_crash_freshness_checks():
    import pandas as pd
    from ffa.freshness import audit
    row={'vessel':'PMX','product':'P5TC','currency':'USD','unit':'day','kind':'BFA','tenor':'month',
         'quote_day':pd.Timestamp('2026-11-27'),'delivery_start':pd.NaT,'delivery_end':pd.NaT}
    result=audit({'quotes':{'unresolved':row}},'PMX',datetime(2026,11,28,tzinfo=timezone.utc))
    assert result['BFA']['latest_day']=='2026-11-27'


def test_dispatch_permission_failure_still_reloads_saved_market_views(monkeypatch):
    monkeypatch.setattr(preferences,'restore_preferences',lambda:None)
    app=AppTest.from_string('''
import streamlit as st
import app as dashboard
def failing(*args):raise RuntimeError('offline')
def clear():st.session_state['cleared']=True
failing.clear=clear
dashboard.read_live=dashboard.read_manifest=failing
dashboard.start_refresh=lambda *a:(_ for _ in ()).throw(RuntimeError('Actions write denied'))
dashboard.main()
''',default_timeout=20)
    app.secrets.update(mode='live',github_repo='private/repo',github_reader_token='reader',github_actions_token='actions')
    app.run();next(b for b in app.sidebar.button if b.label=='Update market data').click().run()
    assert not app.exception and app.session_state['cleared']
    assert any('Collection could not start; saved quotes reloaded' in w.value for w in app.warning)


def test_current_quotes_and_failed_attempt_are_reported_separately():
    app=AppTest.from_string('''
from app import show_status
show_status([{'vessel':'PMX','status':'failed','error':'Connection timed out (ConnectTimeout)',
              'assessments':{'Spot':{'status':'Current'},'BFA':{'status':'Current'}}}], 'PMX',True,False)
''',default_timeout=10).run()
    assert not app.exception and any('Quotes current' in w.value for w in app.sidebar.markdown)
    assert not any(w.value=='**Sync failed**' for w in app.sidebar.markdown)
    assert any('Last collection attempt failed' in w.value for w in app.sidebar.caption)
    assert any('ConnectTimeout' in w.value for w in app.sidebar.caption)
