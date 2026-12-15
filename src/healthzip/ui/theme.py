"""Theme preferences are local to this session and never enter report identities."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).with_name("assets")
THEMES = {"跟随系统": "system", "浅色": "light", "深色": "dark"}


def appearance():
    return {
        "theme": THEMES.get(st.session_state.get("hz_color"), "system"),
        "material": "solid" if st.session_state.get("hz_solid") else "glass",
    }


@lru_cache(maxsize=1)
def _styles():
    return "\n".join(
        (ASSETS / name).read_text(encoding="utf-8")
        for name in ("theme.css", "glass.css", "report_graph.css")
    )


def apply_theme():
    st.markdown("<style>" + _styles() + "</style>", unsafe_allow_html=True)
    # Plotly consults sys.modules directly. Wait for any concurrent pandas
    # import before registering the template on a rapid Streamlit rerun.
    import pandas as pd  # noqa: F401
    import plotly.graph_objects as go
    import plotly.io as pio

    # Plotly axis text and tooltip surfaces follow the same CSS variables
    # (including live OS changes). This base template has no per-user state.
    pio.templates["healthzip"] = go.layout.Template(
        layout={
            "paper_bgcolor": "rgba(0,0,0,0)",
            "plot_bgcolor": "rgba(0,0,0,0)",
            "font": {"family": "system-ui, sans-serif", "color": "#A3AFBF", "size": 14},
            "colorway": ["#128779", "#567ecd", "#b66c13", "#ad58a3"],
            "xaxis": {"gridcolor": "#2B3543", "zeroline": False, "automargin": True},
            "yaxis": {"gridcolor": "#2B3543", "zeroline": False, "automargin": True},
            "margin": {"l": 12, "r": 12, "t": 20, "b": 12},
            "hoverlabel": {"bgcolor": "#141A22", "font_color": "#F1F5F9"},
        }
    )
    pio.templates.default = "healthzip"


def open_workspace(page):
    from healthzip.ui.navigation import select_destination

    select_destination(page)


def render_header(pages):
    prefs = appearance()
    with st.container(key="app_header"):
        left, right, controls = st.columns(
            [1.25, 5, 0.7], gap="xsmall", vertical_alignment="center"
        )
        with left:
            st.html(
                f'<div class="app-brand" data-hz-theme="{prefs["theme"]}" data-material="{prefs["material"]}">'
                '<span aria-hidden="true" class="hz-logo"></span><b>HealthZIP</b></div>'
            )
        with right:
            with st.container(key="desktop_navigation"):
                st.radio(
                    "顶部导航",
                    pages,
                    horizontal=True,
                    key="main_workspace",
                    label_visibility="collapsed",
                )
            with st.container(key="mobile_navigation"):
                with st.popover(
                    "菜单 · " + st.session_state.get("main_workspace", pages[0]),
                    use_container_width=True,
                    key="mobile_menu_open",
                    on_change="rerun",
                ):
                    st.caption("前往")
                    for page in pages:
                        st.button(
                            page,
                            key="mobile_nav_" + page,
                            on_click=open_workspace,
                            args=(page,),
                            use_container_width=True,
                            type="primary"
                            if page == st.session_state.get("main_workspace")
                            else "secondary",
                        )
        with controls, st.popover("外观", key="appearance"):
            st.radio("主题", list(THEMES), key="hz_color")
            st.toggle("减少透明度", key="hz_solid")
    return st.session_state["main_workspace"]


def render_footer():
    st.markdown(
        '<footer class="app-footer">HealthZIP · 数据保存在当前工作区</footer>',
        unsafe_allow_html=True,
    )
