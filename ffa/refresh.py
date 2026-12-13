"""Explicit collection dispatch; accept GitHub 200 and legacy 204 responses."""
import time
from datetime import datetime,timezone
from threading import Lock

import streamlit as st

from .store import connect


@st.cache_resource
def refresh_gate(repo):
    return Lock(), {}


def start_refresh(repo, token):
    lock, shared = refresh_gate(repo)
    with lock:
        if shared.get('run') and time.monotonic()-shared['started']<1800:
            if refresh_conclusion(repo,token,shared['run']) is None:return shared['run']
        with connect(repo, token) as storage:
            metadata=storage.request('GET')
            if metadata.status_code!=200:raise RuntimeError('Cannot read the private data repository.')
            branch=metadata.json().get('default_branch')
            if not branch:raise RuntimeError('The private repository default branch is unavailable.')
            workflow=storage.request('GET','/actions/workflows/collect.yml')
            if workflow.status_code==404:raise RuntimeError('Install collect.yml in the private repository default branch first.')
            if workflow.status_code!=200:raise RuntimeError('Cannot access collection. Check Actions read/write permission.')
            if workflow.json().get('state')!='active':raise RuntimeError('Enable Baltic Latest in the private repository Actions settings.')
            before=storage.request('GET','/actions/workflows/collect.yml/runs',params={'event':'workflow_dispatch','branch':branch,'per_page':20})
            if before.status_code!=200:raise RuntimeError('Actions read/write permission is required to track collection.')
            previous=[r['id'] for r in before.json().get('workflow_runs',[])]
            since=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            response = storage.request(
                "POST", "/actions/workflows/collect.yml/dispatches",
                headers={"X-GitHub-Api-Version": "2026-03-10"},
                json={"ref": branch, "inputs": {"force": "true"}, "return_run_details": True},
            )
            if response.status_code not in (200,204):
                raise RuntimeError(f"Cannot start collection (HTTP {response.status_code}); check Actions write permission and workflow installation.")
            value=response.json() if response.status_code==200 else {}
            run={'id':value.get('workflow_run_id'),'branch':branch,'since':since,'previous_ids':previous}
        shared.update(run=run, started=time.monotonic())
        return run


def refresh_conclusion(repo, token, run):
    with connect(repo, token) as storage:
        identity=run.get('id') if isinstance(run,dict) else run
        if identity is None:
            response=storage.request('GET','/actions/workflows/collect.yml/runs',params={'event':'workflow_dispatch','branch':run['branch'],'per_page':20})
            if response.status_code!=200:raise RuntimeError('Cannot read collection status; Actions read permission is required.')
            candidates=[r for r in response.json().get('workflow_runs',[]) if r['id'] not in run['previous_ids'] and r.get('created_at','')>=run['since']]
            if len(candidates)!=1:return None
            identity=run['id']=candidates[0]['id']
        response = storage.request("GET", f"/actions/runs/{identity}")
        if response.status_code != 200:
            raise RuntimeError(f"GitHub run status unavailable (HTTP {response.status_code})")
        result = response.json()
        return result["conclusion"] if result["status"] == "completed" else None
