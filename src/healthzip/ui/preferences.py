"""Widget adapter and compatibility imports for workspace preferences."""
from pathlib import Path

from healthzip.db import workspace
from healthzip.preferences import load_preferences as load_preferences
from healthzip.preferences import save_preferences as save_preferences


def persist_widget(database, widget_key, preference_key):
    import streamlit as st
    # This callback runs before app.py. A restored copy can have the same path.
    try:
        with workspace.lock(workspace.selector().with_suffix(".lock")):
            selected = workspace.active()
            if (selected or {}).get("activation_id") != st.session_state.get("activation_id") or (
                    selected and selected["path"] != str(Path(database).resolve())):
                st.warning("工作区已切换，本页偏好未保存。")
                return
            save_preferences(database, **{preference_key: st.session_state[widget_key]})
    except (workspace.WorkspaceError, OSError, ValueError):
        st.warning("当前工作区尚未确认，本页偏好未保存。")
