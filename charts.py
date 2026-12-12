import plotly.graph_objects as go

NAVY = "#1E2A3B"
OCR = "#9C8466"
RUST = "#B4532A"
GRID = "#ECE7DF"
MUTED = "#5E6673"
MAX_GAP_DAYS = 35


def runs_by_source(df):
    runs = []
    previous = None
    for row in df.itertuples():
        joined = previous is not None and (row.period_start - previous.period_start).days <= MAX_GAP_DAYS
        if runs and joined and runs[-1]["source"] == row.source:
            runs[-1]["points"].append(row)
        else:
            runs.append({"source": row.source, "points": [previous, row] if joined else [row]})
        previous = row
    return runs


def price_line(df, height=300, median=None, highlight=()):
    df = df.dropna(subset=["price"]).sort_values("period_start")
    fig = go.Figure()
    for run in runs_by_source(df):
        label = "From text reports" if run["source"] == "text" else "Read from scans (OCR)"
        fig.add_trace(go.Scatter(
            x=[p.period_start for p in run["points"]],
            y=[p.price for p in run["points"]],
            mode="lines",
            line=dict(color=NAVY, width=2.4) if run["source"] == "text" else dict(color=OCR, width=2, dash="dash"),
            name=label,
            legendgroup=run["source"],
            showlegend=False,
            customdata=[label] * len(run["points"]),
            hovertemplate="%{x|%b %d, %Y}<br><b>₱%{y:,.2f}</b><br>%{customdata}<extra></extra>",
        ))
    if median is not None:
        fig.add_hline(y=median, line=dict(color=RUST, dash="dot", width=1.2),
                      annotation_text=f"usual ₱{median:,.0f}", annotation_position="top right",
                      annotation_font=dict(color=RUST, size=11))
    for when, value, text, color in highlight:
        fig.add_trace(go.Scatter(x=[when], y=[value], mode="markers+text", text=[text],
                                 textposition="top left", textfont=dict(color=color, size=12),
                                 marker=dict(color=color, size=9), showlegend=False, hoverinfo="skip"))
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=24, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color=MUTED, size=12),
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#E4DED5", font=dict(color=NAVY, family="Inter, sans-serif")),
        xaxis=dict(showgrid=False, zeroline=False, showline=False, ticks="outside", ticklen=6, tickcolor="#8A8175"),
        yaxis=dict(showgrid=True, gridcolor=GRID, zeroline=False, tickprefix="₱", separatethousands=True),
    )
    return fig


CONFIG = {"displayModeBar": False, "responsive": True}
