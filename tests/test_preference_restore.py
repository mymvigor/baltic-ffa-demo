from hashlib import blake2s
from types import SimpleNamespace
from streamlit.testing.v1 import AppTest
import ffa.preferences as preferences


def test_browser_saved_choices_override_loading_defaults_but_modules_stay_independent(monkeypatch):
    def browser(**kwargs):
        import streamlit as st
        saved={blake2s(b'spot_range',digest_size=6).hexdigest():'6M'} if st.session_state.get('browser_ready') else None
        return SimpleNamespace(saved=saved)
    monkeypatch.setattr(preferences,'_browser_memory',browser)
    app=AppTest.from_string('''
from ffa.preferences import restore_preferences,choice,reset_preferences
restore_preferences()
reset_preferences()
choice('Spot range',['3M','6M'],'spot_range','3M')
choice('Forward range',['3M','6M'],'forward_range','3M')
''').run()
    assert [w.value for w in app.selectbox]==['3M','3M']
    app.session_state['browser_ready']=True;app.run()
    assert not app.exception and [w.value for w in app.selectbox]==['6M','3M']
    app.selectbox[1].set_value('6M').run()
    assert [w.value for w in app.selectbox]==['6M','6M']
    app.sidebar.button[0].click().run()
    assert not app.exception and [w.value for w in app.selectbox]==['3M','3M']
