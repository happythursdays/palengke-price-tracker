from datetime import timedelta
from html import escape

import pandas as pd
import streamlit as st

import charts
import queries as q

BASKET = {
    "rice_local_regularmilled": "Rice, local regular milled",
    "fish_galunggong_local": "Galunggong, local",
    "pork_liempo_local": "Pork liempo, local",
    "chicken_whole": "Whole chicken",
    "egg_white_medium": "Egg, white medium",
    "spice_redonion_local": "Red onion, local",
}
UP, DOWN, MUTED = "#B4532A", "#2F5D8A", "#5E6673"
RANGES = {"3 months": 91, "1 year": 365, "Since 2023": None}
RANGE_KEYS = {"3m": "3 months", "1y": "1 year", "all": "Since 2023"}
VEGETABLES = {"Highland Vegetables", "Lowland Vegetables"}


def peso(value):
    return f"₱{value:,.2f}"


def day(value):
    return f"{value:%b} {value.day}, {value.year}"


def month(text):
    return pd.Timestamp(text).strftime("%b %Y")


def part_of_month(value):
    if value.day <= 10:
        return f"early {value:%B}"
    if value.day <= 20:
        return f"mid-{value:%B}"
    return f"late {value:%B}"


def short_name(name):
    return name.split(",")[0].split(" (")[0]


def join_words(words):
    words = list(dict.fromkeys(words))
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def signed(pct):
    if abs(pct) < 0.05:
        return f'<span class="num" style="color:{MUTED};font-weight:600">no change</span>'
    arrow = "▲" if pct > 0 else "▼"
    return f'<span class="num" style="color:{UP if pct > 0 else DOWN};font-weight:600">{arrow} {abs(pct):.1f}%</span>'


def legend(*extra):
    keys = ['<span><i class="line text"></i>Text reports</span>', '<span><i class="line scan"></i>Read from scans</span>']
    if "usual" in extra:
        keys.append('<span><i class="line usual"></i>Usual price</span>')
    return f'<div class="legend">{"".join(keys)}</div>'


def kpi_card(label, unit, now, last_week, year_ago):
    rows = []
    for compare, text in ((last_week, "vs last week"), (year_ago, "vs a year ago")):
        if compare is not None:
            pct = 100 * (now.price - compare.price) / compare.price
            rows.append(f'<div class="kpi-row"><span>{text}</span>{signed(pct)}</div>')
    return f"""<div class="card kpi">
<div class="kpi-name">{escape(label)}</div>
<div class="kpi-price num">{peso(now.price)}<small> /{unit}</small></div>
{''.join(rows)}
</div>"""


def mover_rows(df, color):
    biggest = df.pct.abs().max() or 1
    return "".join(
        f"""<div class="mover"><span>{escape(r.name)}</span>
<div class="track"><div style="width:{abs(r.pct) / biggest * 100:.0f}%;background:{color}"></div></div>
<span class="num" style="color:{color}">{'+' if r.pct > 0 else '−'}{abs(r.pct):.0f}%</span></div>"""
        for r in df.itertuples())


def deal_rows(df, color):
    return "".join(
        f'<div class="deal"><span>{escape(r.name)}</span>'
        f'<span class="num" style="color:{color}">{"+" if r.pct > 0 else "−"}{abs(r.pct):.0f}%</span></div>'
        for r in df.itertuples())


def story_line(item_id, series):
    usual = q.versus_usual().set_index("item_id")
    parts = []
    if item_id in usual.index:
        pct = usual.loc[item_id, "pct"]
        if abs(pct) >= 1:
            parts.append(f"{abs(pct):.0f}% {'above' if pct > 0 else 'below'} its usual price")
    values = series.dropna(subset=["price"]).sort_values("period_start")
    changes = values.price.diff().dropna().iloc[::-1]
    direction = changes.iloc[0] > 0
    streak = 0
    for change in changes:
        if (change > 0) != direction or change == 0:
            break
        streak += 1
    if streak >= 3:
        since = values.period_start.iloc[-streak - 1]
        parts.append(f"{'rising' if direction else 'falling'} since {part_of_month(since)}")
    if not parts:
        return ""
    return "It's " + ", and ".join(parts) + "."


def overview():
    weeks = q.weeks()
    now_week, last_week = weeks.period_start.iloc[-1], weeks.period_start.iloc[-2]
    units = q.items().set_index("item_id").unit

    st.html(f"""<div class="page-head"><div>
<h1>What a palengke basket costs this week</h1>
<p>Average retail prices across Metro Manila public markets, from {len(weeks)} weekly DA reports since {weeks.period_start.iloc[0]:%B %Y}.</p>
</div></div>""")

    cards, stories, scanned = [], [], False
    for item_id, label in BASKET.items():
        now = q.price_on(item_id, now_week)
        if now is None:
            continue
        year_ago = q.price_near(item_id, now_week - timedelta(days=364))
        cards.append(kpi_card(label, units[item_id], now, q.price_on(item_id, last_week), year_ago))
        if year_ago is not None:
            scanned = scanned or year_ago.source == "ocr"
            stories.append((abs(now.price / year_ago.price - 1), item_id, label, now, year_ago))
    note = '<p class="note">Year-ago prices come from scanned reports.</p>' if scanned else ""
    st.html(f'<section class="kpis-block"><div class="kpis">{"".join(cards)}</div>{note}</section>')

    left, right = st.columns([2.7, 1], gap="medium")
    with left, st.container(border=True, key="card-story"):
        _, item_id, label, now, year_ago = max(stories)
        pct = 100 * (now.price / year_ago.price - 1)
        series = q.item_prices(item_id)
        line = story_line(item_id, series)
        st.html(f"""<div class="card-head"><div>
<h2>{escape(short_name(label))} is {abs(pct):.0f}% {'cheaper' if pct < 0 else 'pricier'} than a year ago</h2>
{f'<p class="sub">{escape(line)}</p>' if line else ''}
</div>{legend()}</div>""")
        fig = charts.price_line(series, height=380, highlight=[
            (year_ago.period_start, year_ago.price, f"{peso(year_ago.price)} · {year_ago.period_start:%b %Y}", charts.RUST),
            (now.period_start, now.price, f"{peso(now.price)} now", charts.NAVY),
        ])
        st.plotly_chart(fig, config=charts.CONFIG, width="stretch", height="stretch")

    with right:
        changes = q.week_change(now_week, last_week)
        down = changes[changes.pct < 0].head(3)
        up = changes[changes.pct > 0].tail(3).iloc[::-1]
        relisted = [r.name for r in pd.concat([down, up]).itertuples() if r.relisted]
        footnote = "".join(f'<p class="note">{escape(n)}: the DA changed how this item is listed this week, '
                           f'so part of the change may come from that.</p>' for n in relisted)
        st.html(f"""<div class="card movers">
<h3>Biggest moves this week</h3>
<div class="label" style="color:{DOWN}">Cheaper</div>{mover_rows(down, DOWN)}
<div class="label" style="color:{UP}">Pricier</div>{mover_rows(up, UP)}
{footnote}
</div>""")

    usual = q.versus_usual()
    cheap, pricey = usual[usual.pct < 0].head(4), usual[usual.pct > 0].tail(4).iloc[::-1]
    if not cheap.empty and not pricey.empty:
        cheap_words = ("Vegetables are" if cheap.category.isin(VEGETABLES).mean() > 0.5
                       else f"{join_words(short_name(n) for n in cheap.name[:2])} are")
        pricey_words = join_words(short_name(n).lower() for n in pricey.name[:3])
        st.html(f"""<div class="card">
<h2>{cheap_words} cheap right now. {pricey_words[0].upper() + pricey_words[1:]} are not.</h2>
<p class="sub">Compared with each item's usual price over the past 12 months</p>
<div class="deals">
<div><div class="list-head" style="color:{DOWN}">Cheaper than usual</div>{deal_rows(cheap, DOWN)}</div>
<div><div class="list-head" style="color:{UP}">Pricier than usual</div>{deal_rows(pricey, UP)}</div>
</div>
</div>""")

    noche_buena_card()


def noche_buena_card():
    data = q.noche_buena()
    years = sorted(data.year.unique())
    if len(years) == 0:
        return
    categories = q.items().set_index("item_id").category
    data = data.assign(category=data.item_id.map(categories))
    steady = data[data.category.isin(q.STEADY)]
    veg = data[~data.category.isin(q.STEADY)]
    holds = "hold steady" if steady.pct.abs().max() < 10 else "move too"
    spikes = {y: veg[(veg.year == y) & (veg.pct >= 20)].sort_values("pct", ascending=False) for y in years}
    leaders = [tuple(spikes[y].item_id[:2]) for y in years]
    different = len(years) > 1 and leaders[0] != leaders[-1]
    headline = (f"Noche Buena ingredients: meat, eggs and sugar {holds}. "
                f"Vegetables jump{', but a different one each year' if different else ''}.")
    names = {k: v[0] for k, v in q.NOCHE_BUENA.items()}
    spike_text = "; ".join(
        f"{join_words(names[i].lower() for i in spikes[y].item_id[:2])} spiked in {y}"
        for y in years if not spikes[y].empty)
    spike_text = spike_text[:1].upper() + spike_text[1:]

    def timing(year):
        peaks = data[data.year == year].peak
        november = (peaks.dt.month == 11).mean()
        new_year = ((peaks >= f"{year}-12-20") & (peaks <= f"{year + 1}-01-15")).mean()
        return "already in November" if november > 0.5 else "around New Year's" if new_year > 0.5 else "in December"

    timing_text = ""
    if len(years) > 1:
        first, last = timing(years[0]), timing(years[-1])
        timing_text = (f" Most prices peaked {first} in {years[0]}, but {last} in {years[-1]}." if first != last
                       else f" Most prices peaked {first} in both years.")
    biggest = data.pct.abs().max() or 1

    def bar(pct):
        label = "no change" if abs(pct) < 1 else f'{"+" if pct > 0 else "−"}{abs(pct):.0f}%'
        color = UP if pct >= 1 else DOWN if pct <= -1 else MUTED
        width = max(abs(pct) / biggest * 46, 0.6)
        side = "left:34%" if pct >= 0 else "right:66%"
        label_side = f"left:calc(34% + {width:.1f}% + 6px)" if pct >= 0 else f"right:calc(66% + {width:.1f}% + 6px)"
        weight = 700 if abs(pct) >= 15 else 500
        return (f'<td><div class="nb-bar"><i class="axis"></i>'
                f'<i class="fill" style="{side};width:{width:.1f}%;background:{color}"></i>'
                f'<span class="num" style="{label_side};color:{color};font-weight:{weight}">{label}</span></div></td>')

    rows = []
    for item_id, (name, dish) in q.NOCHE_BUENA.items():
        cells = []
        for year in years:
            match = data[(data.item_id == item_id) & (data.year == year)]
            cells.append(bar(match.pct.iloc[0]) if not match.empty else '<td class="muted">—</td>')
        rows.append(f'<tr><th scope="row"><div>{escape(name)}</div><div class="dish">{escape(dish)}</div></th>{"".join(cells)}</tr>')
    year_heads = "".join(f'<th scope="col" style="width:{72 / len(years):.0f}%">December {y}</th>' for y in years)
    st.html(f"""<div class="card">
<h2>{escape(headline)}</h2>
<p class="sub">December compared with October. {escape(spike_text)}.{escape(timing_text)}</p>
<div class="table-box"><table class="t">
<thead><tr><th scope="col" style="width:28%">Ingredient</th>{year_heads}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
</div>""")


def explorer():
    st.html("""<div class="page-head"><div>
<h1>Is this a good price?</h1>
<p>Pick any item to see this week's price against its usual range.</p>
</div></div>""")

    catalog = q.items()
    labels = {r.item_id: f"{r.name} · {r.category}" for r in catalog.itertuples()}
    keys = list(labels)
    wanted = st.query_params.get("item", "fish_galunggong_local")
    wanted_range = RANGE_KEYS.get(st.query_params.get("range", "1y"), "1 year")
    with st.container(border=True, key="card-controls"):
        a, b, c, d, e = st.columns([2.2, 2, 1.3, 0.9, 1.1], vertical_alignment="bottom")
        item_id = a.selectbox("Item", keys, index=keys.index(wanted) if wanted in keys else 0,
                              format_func=labels.get)
        span = b.segmented_control("Range", list(RANGES), default=wanted_range) or "1 year"
        with_ocr = c.checkbox("Include scanned weeks", value=True)
        range_key = {v: k for k, v in RANGE_KEYS.items()}[span]
        st.query_params.update({"page": "explorer", "item": item_id, "range": range_key})

    item = catalog.set_index("item_id").loc[item_id]
    series = q.item_prices(item_id)
    if not with_ocr:
        series = series[series.source == "text"]
    end = q.weeks().period_start.iloc[-1]
    if RANGES[span]:
        series = series[series.period_start >= end - timedelta(days=RANGES[span])]
    values = series.dropna(subset=["price"])

    with d:
        with st.popover("Copy link", icon=":material/link:"):
            st.code((st.context.url or "").split("?")[0] + f"?page=explorer&item={item_id}&range={range_key}",
                    language=None)
    with e:
        st.download_button("Download CSV", values[["period_start", "price", "source", "da_name"]]
                           .rename(columns={"period_start": "week_of"})
                           .to_csv(index=False), file_name=f"{item_id}.csv", mime="text/csv",
                           icon=":material/download:", disabled=values.empty)

    if values.empty:
        st.html(f'<div class="card"><h2>No prices for {escape(item["name"])} in this range</h2>'
                f'<p class="sub">Try a longer range or include weeks read from scans.</p></div>')
        return

    left, right = st.columns([1.9, 1.15], gap="medium")
    with left, st.container(border=True, key="card-item"):
        item_card(item, series, values, span)
    with right:
        recent_weeks(item_id, item["unit"])


def item_card(item, series, values, span):
    latest = values.iloc[-1]
    usual, low, high = values.price.median(), values.price.min(), values.price.max()
    gap = latest.price - usual
    name = short_name(item["name"])
    if abs(gap) < 0.01 * usual:
        headline = f"{name} is right at its usual price"
    else:
        headline = f"{name} is ₱{abs(gap):,.0f} {'above' if gap > 0 else 'below'} its usual price"
    rank = 100 * (values.price < latest.price).mean()
    verdict = ("Cheaper than usual" if rank < 25 else "Pricier than usual" if rank > 75
               else "Within its normal range")
    window = {"3 months": "3-month", "1 year": "12-month", "Since 2023": "all-time"}[span]
    period = {"3 months": "in the past 3 months", "1 year": "in the past year", "Since 2023": "since 2023"}[span]
    swing = q.weekly_swing().get(item["category"])
    cheapest = values.loc[values.price.idxmin(), "period_start"]
    explain = f"It costs more than in {rank:.0f}% of weeks {period}."
    if swing is not None:
        explain += f" {item['category']} prices usually move about {max(swing, 0.1):.1f}% a week."
    explain += f" It was cheapest in {part_of_month(cheapest)}."
    spot = 50 if high == low else (latest.price - low) / (high - low) * 100
    usual_spot = 50 if high == low else (usual - low) / (high - low) * 100
    note = f'<p class="note">{escape(item["note"])}.</p>' if item["note"] else ""

    st.html(f"""<div class="headline-row"><h2>{escape(headline)}</h2><span class="verdict">{verdict}</span></div>
<p class="lead">{escape(explain)}</p>
<p class="sub small">{escape(latest.da_name)} · weekly average per {item['unit']}</p>
<div class="stats">
<div><span>Latest week</span><b class="num">{peso(latest.price)}</b><small>{day(latest.period_start)}</small></div>
<div><span>Usual ({window} median)</span><b class="num">{peso(usual)}</b><small>{'+' if gap >= 0 else '−'}{abs(gap) / usual * 100:.1f}% vs usual</small></div>
<div><span>{window.capitalize()} low</span><b class="num">{peso(low)}</b></div>
<div><span>{window.capitalize()} high</span><b class="num">{peso(high)}</b></div>
</div>
<div class="gauge-labels"><span>Cheapest it got</span><span>Most expensive it got</span></div>
<div class="gauge"><i class="usual" style="left:{usual_spot:.1f}%"></i><i class="dot" style="left:{spot:.1f}%"></i></div>
<div class="gauge-labels"><span class="num">{peso(low)}</span><span style="color:#B4532A">usual ₱{usual:,.0f}</span><span class="num">{peso(high)}</span></div>
{note}
{legend("usual")}""")
    st.plotly_chart(charts.price_line(series, height=300, median=usual), config=charts.CONFIG, width="stretch")


def recent_weeks(item_id, unit):
    recent = q.item_prices(item_id).set_index("period_start")
    report_weeks = list(q.weeks().period_start.iloc[-8:])
    gaps = q.missing_weeks(report_weeks[0], report_weeks[-1])
    rows = []
    for week in sorted(report_weeks + gaps, reverse=True)[:8]:
        label = f"{week:%b} {week.day}"
        if week in gaps or week not in recent.index or pd.isna(recent.loc[week].price):
            status = ("No report" if week in gaps else "Not listed" if week not in recent.index
                      else "Set aside")
            rows.append(f'<tr><th scope="row">{label}</th><td class="num muted">—</td>'
                        f'<td class="num muted">—</td><td class="muted">{status}</td></tr>')
            continue
        here = recent.loc[week]
        earlier = recent[(recent.index < week) & recent.price.notna()]
        change = ""
        if not earlier.empty:
            pct = 100 * (here.price - earlier.price.iloc[-1]) / earlier.price.iloc[-1]
            change = f'<span style="color:{UP if pct > 0 else DOWN}">{"+" if pct > 0 else "−"}{abs(pct):.1f}%</span>'
        tag = '<span class="tag">Text</span>' if here.source == "text" else '<span class="tag ocr">OCR</span>'
        rows.append(f'<tr><th scope="row">{label}</th><td class="num strong">{peso(here.price)}</td>'
                    f'<td class="num strong">{change}</td><td>{tag}</td></tr>')
    st.html(f"""<div class="card side-card">
<h3>Recent weeks</h3>
<p class="sub">Last 8 weeks, newest first</p>
<div class="table-box"><table class="t">
<thead><tr><th scope="col" style="width:28%">Week of</th><th scope="col" style="width:22%;text-align:right">Price /{unit}</th>
<th scope="col" style="width:18%;text-align:right">Change</th><th scope="col" style="width:32%">Source</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
</div>""")


def about():
    n = q.pipeline_counts()
    rates = q.spike_rates()
    ocr_rate = 100 * rates.loc["ocr"].spikes / rates.loc["ocr"].checked
    text_rate = 100 * rates.loc["text"].spikes / rates.loc["text"].checked
    steps = [
        ("Download", f"{n.reports} weekly PDFs", "download.py finds every report on the DA's price page and skips ones already saved."),
        ("Sort", f"{n.text_reports} text · {n.scan_reports} scans", "inventory.py checks whether each PDF holds real text or a scanned image."),
        ("Read", f"{n.rows:,} rows", "parse_text.py uses the table's cell borders; ocr_scans.py reads the scans with RapidOCR."),
        ("Clean", f"{n.names} names → {n['items']} items", "name_map.csv joins every DA rename into one item with its own category."),
        ("Check", f"{n.set_aside} values set aside", "Implausible prices and one-week spikes are flagged, never guessed."),
        ("Store", "palengke.db", "One SQLite database: items, names, reports and prices with their source."),
    ]
    step_cards = "".join(
        f'<div class="step"><div class="step-title"><span>{i}</span>{title}</div>'
        f'<div class="step-big num">{escape(big)}</div><p>{escape(text)}</p></div>'
        for i, (title, big, text) in enumerate(steps, 1))
    kinds = q.report_kinds()
    strip = "".join(f'<i class="{k}" title="{day(w)}: {"text" if k == "text" else "scanned"}"></i>'
                    for w, k in zip(kinds.period_start, kinds.kind))
    history = q.name_history("fish_bangus_large")
    name_rows = "".join(
        f'<tr><td>{escape(r.da_name)}</td><td class="muted">{month(r.first)} – {month(r.last)}</td>'
        f'<td class="strong">Bangus (Milkfish), Large</td></tr>' for r in history.itertuples())

    st.html(f"""<div class="stack"><div class="page-head"><div>
<h1>From {n.reports} government PDFs to one clean database</h1>
<p>How the prices on this dashboard were collected, read, cleaned and checked.</p>
</div></div>
<section class="steps">{step_cards}</section>
<div class="card">
<div class="card-head"><div><h2>More than half the reports were published as scans</h2>
<p class="sub">Each bar is one weekly report, {kinds.period_start.iloc[0]:%B %Y} to {kinds.period_start.iloc[-1]:%B %Y}</p></div>
<div class="legend"><span><i style="background:#1E2A3B"></i>Text PDF ({n.text_reports})</span>
<span><i style="background:#A38B6D"></i>Scanned image ({n.scan_reports})</span></div></div>
<div class="strip">{strip}</div>
<div class="strip-years"><span>{kinds.period_start.iloc[0]:%b %Y}</span><span>{kinds.period_start.iloc[-1]:%b %Y}</span></div>
</div>
<div class="two-up">
<div class="card">
<h2>How much to trust the scanned weeks</h2>
<div class="trust">
<div><b class="num">{n.ocr_usable:,}</b><span>usable OCR prices</span><small>of {n.ocr_rows:,} rows read from scans</small></div>
<div><b class="num">{ocr_rate:.2f}%</b><span>one-week spikes in OCR</span><small>vs {text_rate:.2f}% in exact text prices</small></div>
<div><b class="num">18 of 19</b><span>exact in a manual check</span><small>on the blurriest scan (81 dpi)</small></div>
</div>
<p class="sub">Large misreads are caught and set aside. Small single-digit slips can get through, roughly 1 in 20 on the worst scans, so scanned weeks always show as a dashed line.</p>
</div>
<div class="card">
<h2>One item, {len(history)} names</h2>
<p class="sub">The DA renamed many items over the years. Each name is mapped to one item, so its price history stays in one line.</p>
<div class="table-box"><table class="t">
<thead><tr><th scope="col" style="width:42%">Name in the DA report</th><th scope="col" style="width:24%">Used</th><th scope="col" style="width:34%">Item in the database</th></tr></thead>
<tbody>{name_rows}</tbody></table></div>
</div>
</div>
</div>""")
