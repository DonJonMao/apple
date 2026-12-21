"""Widget adapter and compatibility imports for workspace preferences."""
from healthzip.preferences import load_preferences as load_preferences
from healthzip.preferences import save_preferences as save_preferences


def persist_widget(database, widget_key, preference_key):
    import streamlit as st
    save_preferences(database, **{preference_key: st.session_state[widget_key]})
