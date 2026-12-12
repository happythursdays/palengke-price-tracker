from pathlib import Path

import streamlit as st

import queries as q
import views

PAGES = {"overview": ("Overview", views.overview), "explorer": ("Item explorer", views.explorer),
         "about": ("About the data", views.about)}

st.set_page_config(page_title="Palengke Price Tracker", page_icon=":material/show_chart:", layout="wide",
                   initial_sidebar_state="collapsed")
st.html(f"<style>{Path('styles.css').read_text(encoding='utf-8')}</style>")

page = st.query_params.get("page", "overview")
if page not in PAGES:
    page = "overview"

week = q.latest_week()
tabs = "".join(
    f'<a href="?page={key}" target="_self" class="{"active" if key == page else ""}">{label}</a>'
    for key, (label, _) in PAGES.items())
st.html(f"""<header class="topbar">
<div class="brand"><span class="logo" aria-hidden="true">₱</span><span>Palengke Price Tracker</span></div>
<nav aria-label="Pages">{tabs}</nav>
<div class="week">Week of <b>{week.period_start:%b} {week.period_start.day} – {views.day(week.period_end)}</b> · NCR markets</div>
</header>""")

PAGES[page][1]()

st.html(f"""<footer class="foot">Data updated {views.day(q.built_on())} · Source: Department of Agriculture, Bantay Presyo weekly
average retail prices in NCR markets (DA-AMAS). Not affiliated with the DA. Dashed lines are weeks read from scanned reports.
<a href="https://github.com/happythursdays/palengke-price-tracker" target="_blank">Code and data on GitHub</a></footer>""")
