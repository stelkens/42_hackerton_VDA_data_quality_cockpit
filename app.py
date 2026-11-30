"""VDA Data Quality Cockpit - v0 (Databricks App, Streamlit).

A supplier or carrier picks themselves, sees their data-quality score, their top
problems with the exact VDA field and fix, a trend, and can ask Genie questions.
"""
import json
import os

import pandas as pd
import streamlit as st
# Local demo mode (GitHub / local server): no Databricks environment -> DuckDB file
LOCAL = not os.environ.get("DATABRICKS_HOST")

import checker
import fixes
import urgency
import vw
from agent import Agent

T = "workspace.vda_dq"
WAREHOUSE_ID = os.environ.get("DATABRICKS_WAREHOUSE_ID", "")
GENIE_SPACE_ID = os.environ.get("GENIE_SPACE_ID", "")

st.set_page_config(page_title="VDA Data Quality Cockpit", page_icon="🚚", layout="wide")

if LOCAL:
    # DuckDB file instead of a Databricks SQL warehouse; same q/qlive/execute API
    import local_db
    q, qlive, execute = local_db.q, local_db.qlive, local_db.execute
else:
    from databricks import sql
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.core import Config
    cfg = Config()

# ------------------------------------------------------------------ VW design
# Volkswagen-inspired look: flat and clean, white surfaces, Volkswagen Blue
# (#001E50) as the leading color, light VW blue (#00B1EB) as the digital accent.
VW_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600;700;800&display=swap');
@import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@24,500,1,0&display=block');

.stApp, [data-testid="stSidebar"] {
    font-family: 'Barlow', 'Helvetica Neue', Arial, sans-serif;
}

/* Headings: Volkswagen Blue, strong and tight */
h1 { color: #001E50; font-weight: 800; letter-spacing: -0.5px; }
h2, h3 { color: #001E50; font-weight: 700; letter-spacing: -0.2px; }

/* Dividers become the light-blue accent line */
hr, [data-testid="stMarkdownContainer"] hr {
    border: none !important;
    border-top: 3px solid #00B1EB !important;
    border-radius: 2px;
    margin: 1.1rem 0;
}

/* Sidebar: light grey with a light-blue edge */
[data-testid="stSidebar"] { border-right: 3px solid #00B1EB; }

/* Buttons: flat, squared, VW blue */
.stButton > button {
    border-radius: 4px !important;
    font-weight: 600;
    letter-spacing: .2px;
    box-shadow: none;
}
.stButton > button[kind="secondary"] { border: 1px solid #B9C1CC; color: #001E50; }
.stButton > button[kind="secondary"]:hover { border-color: #00B1EB; color: #00B1EB; }
.stButton > button[kind="primary"] { background-color: #001E50; border: 1px solid #001E50; }
.stButton > button[kind="primary"]:hover { background-color: #00B1EB; border-color: #00B1EB; color: #FFFFFF; }

/* Tabs (fix section): flat with light-blue active underline */
.stTabs [data-baseweb="tab"] { font-weight: 600; color: #5A6472; }
.stTabs [data-baseweb="tab"][aria-selected="true"] { color: #001E50; }
.stTabs [aria-selected="true"] { border-bottom-color: #00B1EB !important; }

/* Metric cards: white, flat, light-blue left accent */
[data-testid="stMetric"] {
    background: #FFFFFF;
    border: 1px solid #E4E8EE;
    border-left: 3px solid #00B1EB;
    border-radius: 6px;
    padding: .9rem 1rem;
}
[data-testid="stMetricLabel"] p {
    color: #001E50 !important;
    font-weight: 700;
    font-size: .78rem;
    text-transform: uppercase;
    letter-spacing: .6px;
}
[data-testid="stMetricValue"] { color: #001E50; font-weight: 800; }

/* Expanders: clean bordered cards */
[data-testid="stExpander"] {
    border: 1px solid #E4E8EE;
    border-radius: 6px;
}
[data-testid="stExpander"] summary { font-weight: 600; }

/* Bordered containers (role cards, fix proposals): VW card style */
[data-testid="stVerticalBlockBorderWrapper"] {
    border-color: #E4E8EE !important;
    border-radius: 6px !important;
}

/* Material Symbols icons */
.ms-ic {
    font-family: 'Material Symbols Outlined';
    font-weight: normal; font-style: normal; line-height: 1;
    display: inline-flex; vertical-align: -0.22em; letter-spacing: normal;
    text-transform: none; white-space: nowrap; direction: ltr;
    -webkit-font-smoothing: antialiased; user-select: none;
}

/* Page & section titles with icons */
.vw-h1 { display: flex; align-items: center; gap: .55rem; font-size: 2.1rem; font-weight: 800; color: #001E50; letter-spacing: -0.5px; margin: .2rem 0 .4rem; }
.vw-h2 { display: flex; align-items: center; gap: .45rem; font-size: 1.22rem; font-weight: 700; color: #001E50; margin: 1.35rem 0 .6rem; }
.vw-h2l { display: flex; align-items: center; gap: .5rem; font-size: 1.5rem; font-weight: 800; color: #001E50; letter-spacing: -0.3px; margin: 1.35rem 0 .7rem; }

/* Hero on the home page */
.vw-hero { padding: 1.4rem 0 .8rem; }
.vw-hero .eyebrow { color: #00B1EB; font-weight: 700; font-size: .78rem; letter-spacing: 2.5px; text-transform: uppercase; }
.eyebrow2 { color: #5A6472; font-weight: 600; font-size: .76rem; letter-spacing: 2px; text-transform: uppercase; margin: .15rem 0 .2rem; }
.hack-strip { color: #00B1EB; font-weight: 700; font-size: .72rem; letter-spacing: 2.2px; text-transform: uppercase; margin: 0 0 .3rem; }
.vw-hero h1 { display: flex; align-items: center; gap: .6rem; margin: .3rem 0 .45rem; font-size: 2.5rem; font-weight: 800; color: #001E50; letter-spacing: -0.5px; }
.vw-hero p { color: #5A6472; font-size: 1.05rem; max-width: 46rem; }

/* Breadcrumb separator */
.crumb-sep { color: #9AA5B1; margin: 0 .25rem; }

/* LED chips */
.chip { display: inline-flex; align-items: center; gap: .38rem; font-size: .7rem; font-weight: 700; letter-spacing: .8px; text-transform: uppercase; border-radius: 999px; padding: .14rem .62rem; }
.chip i { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.chip-error { background: #FDECEC; color: #C40015; } .chip-error i { background: #E5322D; }
.chip-warning { background: #FFF3E0; color: #B25000; } .chip-warning i { background: #FF9E1B; }
.chip-ok { background: #E6F6EC; color: #1D7A3D; } .chip-ok i { background: #2BB24C; }
.chip-info { background: #E8F4FB; color: #005A8E; } .chip-info i { background: #0090D4; }

/* Website-style tables */
.vw-table-wrap { overflow-x: auto; margin: .4rem 0; }
.vw-table { width: 100%; border-collapse: collapse; font-size: .875rem; }
.vw-table th { text-align: left; background: #F2F4F7; color: #001E50; font-size: .7rem; font-weight: 700; text-transform: uppercase; letter-spacing: .8px; padding: .55rem .8rem; border-bottom: 2px solid #00B1EB; white-space: nowrap; }
.vw-table td { padding: .5rem .8rem; border-bottom: 1px solid #E4E8EE; }
.vw-table tbody tr:hover { background: #F7FAFC; }
.vw-table td.num { text-align: right; font-variant-numeric: tabular-nums; }
.vw-empty { color: #9AA5B1; font-size: .85rem; padding: .6rem 0; }

/* Company names in tables: clickable links into the cockpit */
.vw-table a.vw-link { color: #001E50; font-weight: 600; text-decoration: none; border-bottom: 1px dotted #9AA5B1; }
.vw-table a.vw-link:hover { color: #00B1EB; border-bottom-color: #00B1EB; }

/* 'corrected' chip for messages the company fixed in the cockpit */
.chip-corrected { background: #E6F6EC; color: #1D7A3D; } .chip-corrected i { background: #2BB24C; }
</style>
"""
st.markdown(VW_CSS, unsafe_allow_html=True)

# browser favicon: VW-blue badge with a truck silhouette
st.markdown(
    '<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' '
    'viewBox=\'0 0 64 64\'%3E%3Ccircle cx=\'32\' cy=\'32\' r=\'32\' fill=\'%23001E50\'/%3E'
    '%3Crect x=\'8\' y=\'26\' width=\'30\' height=\'18\' rx=\'2\' fill=\'white\'/%3E'
    '%3Cpath d=\'M38 30h11l9 8v6H38z\' fill=\'%2300B1EB\'/%3E'
    '%3Ccircle cx=\'19\' cy=\'48\' r=\'5\' fill=\'white\'/%3E'
    '%3Ccircle cx=\'47\' cy=\'48\' r=\'5\' fill=\'white\'/%3E%3C/svg%3E">',
    unsafe_allow_html=True)

# keep internal navigation (?view=… / ?company=… links) in the SAME browser tab:
# some Streamlit versions and embedding hosts render markdown links with
# target="_blank"; strip that from our internal links so the cockpit navigates
# in place. External links keep their normal behaviour. No-op if nothing is forced.
_nav_fix = (
    "<script>try{"
    "const d=window.parent.document;"
    "const fix=()=>d.querySelectorAll('a[target]').forEach(a=>{"
    "if((a.getAttribute('href')||'').startsWith('?'))a.removeAttribute('target');});"
    "fix();new MutationObserver(fix).observe(d.body,{childList:true,subtree:true});"
    "}catch(e){}</script>")
try:
    st.iframe(_nav_fix, height=1)  # modern Streamlit; 1px = invisible (0 is rejected there)
except Exception:
    try:
        from streamlit.components.v1 import html as _raw_html  # older Streamlit versions
        _raw_html(_nav_fix, height=0)
    except Exception:
        pass


if not LOCAL:

    @st.cache_resource
    def connection():
        return sql.connect(
            server_hostname=cfg.host,
            http_path=f"/sql/1.0/warehouses/{WAREHOUSE_ID}",
            credentials_provider=lambda: cfg.authenticate,
        )

    def qlive(statement, **params):
        """Uncached query - for data the user changes (fix_log)."""
        with connection().cursor() as cur:
            cur.execute(statement, params or None)
            return cur.fetchall_arrow().to_pandas()

    @st.cache_data(ttl=600, show_spinner=False)
    def q(statement, **params):
        return qlive(statement, **params)

    def execute(statement, params=None):
        with connection().cursor() as cur:
            cur.execute(statement, params or None)




ROLES = {
    "Supplier": {
        "icon": "factory", "key": "supplier_code",
        "who": "You **make the parts** and ship them to the plant.",
        "sends": "**Transport orders** (VDA 4933 – \"please pick up my parts\") and "
                 "**delivery notes** (VDA 4987 – \"these parts are on the truck\").",
    },
    "Carrier": {
        "icon": "local_shipping", "key": "carrier_code",
        "who": "You **drive the trucks** from the supplier to the plant.",
        "sends": "**Transport status** updates (VDA 4945 – GPS position, truck plate, gate timeslot).",
    },
}


def load_partners(role):
    df = q(f"SELECT * FROM {T}.scores_{role.lower()}_c WHERE n_messages >= 5 ORDER BY n_messages DESC")
    k = ROLES[role]["key"]
    df["display_name"] = df["display_name"].fillna(df[k])
    df["label"] = (df["display_name"] + "  ·  code " + df[k] + "  ·  " + df["n_messages"].astype(int).astype(str)
                   + " messages  ·  score " + df["quality_score"].round(0).astype(int).astype(str))
    return df


CARD_CSS = """
<style>
/* Role cards on the home page: the whole card is one real link */
a.vw-card { display:block; text-decoration:none; color:inherit; background:#fff;
            border:1px solid #E4E8EE; border-radius:.5rem; padding:1rem 1.1rem;
            transition: box-shadow .15s, transform .15s; }
a.vw-card:hover { box-shadow: 0 4px 14px rgba(0, 30, 80, .18); transform: translateY(-1px); text-decoration:none; }
a.vw-card p { color:#3D4D5C; font-size:.92rem; margin:.4rem 0 0; }
a.vw-card .vw-card-cta { margin-top:.8rem; color:#001E50; font-weight:700; font-size:.85rem;
                         letter-spacing:.3px; text-transform:uppercase; }
a.vw-card .vw-card-cta .material-symbols-outlined { transition: transform .15s; vertical-align:-3px; }
a.vw-card:hover .vw-card-cta .material-symbols-outlined { transform: translateX(3px); }
</style>
"""


def go_home():
    """Back to the home page from anywhere: forget the role, the company and the search box."""
    for k_ in ("role", "code", "pick_role", "find_Supplier", "find_Carrier"):
        st.session_state.pop(k_, None)


def back_to_list(role_):
    go_home()
    st.session_state.pick_role = role_


def top_bar(*crumbs, list_role=None):
    """Header used on every page except home: breadcrumb, optional 'back to list', and the Home button."""
    st.markdown('<div class="hack-strip">AI x Data Supply Chain Hackathon @42 Berlin</div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns([5, 1.3, 1], vertical_alignment="center")
    sep = ' <span class="crumb-sep">›</span> '
    c1.markdown(sep.join([f'{vw.ic("local_shipping")} <b>VDA Data Quality Cockpit</b>', *crumbs]),
                unsafe_allow_html=True)
    if list_role:
        c2.button(f"← All {list_role.lower()}s", use_container_width=True, on_click=back_to_list,
                  args=(list_role,), key="list_top")
    c3.button("Home", use_container_width=True, on_click=go_home, key="home_top")
    st.divider()


def gauge_html(score, label):
    """VW-ID-style half-ring gauge: the overall quality score like a speedometer.
    Light blue = good (>= 80), Volkswagen Blue = medium, signal red = below 50."""
    score = float(score)
    frac = max(0.0, min(1.0, score / 100.0))
    arc = 3.14159265 * 74
    color = "#00B1EB" if score >= 80 else ("#001E50" if score >= 50 else "#D6001C")
    return f"""
    <div style="text-align:center; padding-top:.4rem;">
      <svg viewBox="0 0 200 118" style="width:100%; max-width:240px;">
        <path d="M 26 100 A 74 74 0 0 1 174 100" fill="none" stroke="#E4E8EE" stroke-width="16" stroke-linecap="round"/>
        <path d="M 26 100 A 74 74 0 0 1 174 100" fill="none" stroke="{color}" stroke-width="16" stroke-linecap="round"
              stroke-dasharray="{frac * arc:.1f} {arc:.1f}"/>
        <text x="100" y="86" text-anchor="middle" font-size="36" font-weight="800" fill="#001E50">{score:.0f}</text>
        <text x="26" y="112" text-anchor="middle" font-size="10" fill="#9AA5B1">0</text>
        <text x="174" y="112" text-anchor="middle" font-size="10" fill="#9AA5B1">100</text>
      </svg>
      <div style="font-size:.76rem; color:#001E50; font-weight:700; letter-spacing:1px; text-transform:uppercase;">{label}</div>
    </div>"""


def start_page():
    """The start page: one card each for team view, suppliers and carriers."""
    st.markdown(f"""
        <div class="vw-hero">
          <div class="eyebrow">AI x Data Supply Chain Hackathon @42 Berlin</div>
          <div class="eyebrow2">Audi plant 21 · Ingolstadt</div>
          <h1>{vw.ic("local_shipping", 44)} VDA Data Quality Cockpit</h1>
          <p>Check the logistics data sent to <b>Audi plant 21</b>: see what is wrong and how to fix it,
             so the trucks drive straight through the gate. Pick where to start.</p>
        </div>""", unsafe_allow_html=True)
    st.markdown(CARD_CSS, unsafe_allow_html=True)
    if IS_MAPPED and not IS_ADMIN:
        # a mapped user keeps one-click access to exactly their own cockpit
        r = "Supplier" if LOGIN.iloc[0]["role"] == "supplier" else "Carrier"
        st.markdown(f"""
            <a class="vw-card vw-card-me" href="?company={r}:{LOGIN.iloc[0]['code']}">
              <div class="vw-h2">{vw.ic(ROLES[r]["icon"], 26)} <b>Your cockpit</b> · {LOGIN.iloc[0]["name"]}</div>
              <p>Click anywhere on this card to open the data of your own company.</p>
            </a>""", unsafe_allow_html=True)
    cards = [
        ("groups", "Team overview",
         "Every firm sending logistics data to Audi plant 21 – supplier and carrier side combined.", "Team"),
        ("factory", "Suppliers",
         "They make the parts: transport orders (VDA 4933) and delivery notes (VDA 4987).", "Supplier"),
        ("local_shipping", "Carriers",
         "They drive the trucks: transport statuses (VDA 4945 – GPS, plate, gate timeslot).", "Carrier"),
    ]
    cols = st.columns(3)
    for col, (icon, title, text, target) in zip(cols, cards):
        with col:
            st.markdown(f"""
                <a class="vw-card" href="?view={target}">
                  <div class="vw-h2">{vw.ic(icon, 26)} {title}</div>
                  <p>{text}</p>
                  <div class="vw-card-cta">Open {title.lower()} {vw.ic("arrow_forward", 18)}</div>
                </a>""", unsafe_allow_html=True)
    st.caption("Data: ~23,000 real but anonymised VDA messages, June 2026. Company names are anonymised.")


def company_picker(role):
    """One page per role: the headline list (best suppliers / top-priority carriers) plus the full searchable list."""
    info = ROLES[role]
    k = info["key"]
    df = load_partners(role)

    def linked(view, asc):
        # placement, company (clickable), the three sub-scores, overall last
        view = view.sort_values("quality_score", ascending=asc).head(10).reset_index(drop=True)
        return pd.DataFrame({
            "#": [f"{i}." for i in range(1, len(view) + 1)],
            "company": view["display_name"].values,
            "matching": view["score_matching"].round(0).astype(int).values,
            "complete": view["score_completeness"].round(0).astype(int).values,
            "format": view["score_format"].round(0).astype(int).values,
            "overall": view["quality_score"].round(0).astype(int).values,
            "link": ("?company=" + role + ":" + view[k].astype(str)).values,
        })

    top_bar(f'{vw.ic(info["icon"])} {role}s')
    big = df[df["n_messages"] >= 20]
    if role == "Supplier":
        st.markdown(vw.h2("star", "Best in class suppliers"), unsafe_allow_html=True)
        st.caption("The highest quality scores among regular senders – click a name to see what they do right.")
        st.markdown(vw.table(linked(big, False), link_col="company"), unsafe_allow_html=True)
    else:
        st.markdown(vw.h2("flag", "Top priority carriers"), unsafe_allow_html=True)
        st.caption("The lowest quality scores among regular senders – fixing these helps the plant most. "
                   "Click a name to open the cockpit.")
        st.markdown(vw.table(linked(big, True), link_col="company"), unsafe_allow_html=True)
    st.divider()
    st.markdown(vw.h2(info["icon"], f"All {role.lower()}s"), unsafe_allow_html=True)
    term = st.text_input("Search", placeholder="Search name or code…", key=f"find_{role}",
                         label_visibility="collapsed")
    view = df
    if term:
        hit = (df["display_name"].str.contains(term, case=False, regex=False)
               | df[k].astype(str).str.contains(term, case=False, regex=False))
        view = df[hit]
    view = view.sort_values("display_name")
    st.caption(f"{len(view)} of {len(df)} companies · click a name to open")
    all_df = pd.DataFrame({
        "company": view["display_name"].values,
        "messages": view["n_messages"].astype(int).values,
        "matching": view["score_matching"].round(0).astype(int).values,
        "complete": view["score_completeness"].round(0).astype(int).values,
        "format": view["score_format"].round(0).astype(int).values,
        "overall": view["quality_score"].round(0).astype(int).values,
        "link": ("?company=" + role + ":" + view[k].astype(str)).values,
    })
    st.markdown(vw.table(all_df, link_col="company"), unsafe_allow_html=True)


def entry_screen():
    """Route by what was picked on the start page: team view or a supplier/carrier list."""
    role_ = st.session_state.get("pick_role")
    if role_ is None:
        start_page()
    elif role_ == "Team":
        team_screen()
    else:
        company_picker(role_)


# ------------------------------------------------------------------ login
def whoami():
    """Databricks Apps sends the login email in a header; empty when run outside the app."""
    try:
        return (st.context.headers.get("X-Forwarded-Email") or "").strip().lower()
    except Exception:
        return ""


EMAIL = whoami()
if LOCAL and not EMAIL:
    # no login header outside Databricks Apps: browse as the demo admin (or set COCKPIT_DEV_EMAIL)
    EMAIL = os.environ.get("COCKPIT_DEV_EMAIL", "demo.admin@example.com").strip().lower()
LOGIN = (qlive(f"SELECT * FROM {T}.cockpit_users WHERE lower(user_email) = :e", e=EMAIL)
         if EMAIL else pd.DataFrame())
IS_MAPPED, IS_ADMIN = not LOGIN.empty, (not LOGIN.empty and LOGIN.iloc[0]["role"] == "admin")

if EMAIL and not IS_MAPPED:
    st.info(f"**{EMAIL}** is not mapped to a company yet – you are browsing the demo. "
            "An admin can map you in `cockpit_users` to pin your own view.")


def team_screen():
    """Team-wide dashboard: every firm at a glance; switch to a firm via the start-page lists."""
    sup, car = load_partners("Supplier"), load_partners("Carrier")
    if IS_MAPPED:
        with st.sidebar:
            st.markdown(vw.h2("local_shipping", "DQ Cockpit"), unsafe_allow_html=True)
            with st.container(border=True):
                st.caption(f"{EMAIL} · {LOGIN.iloc[0]['role']}")
                st.markdown(f"**{LOGIN.iloc[0]['name']}**")
    top_bar(f'{vw.ic("groups")} Team overview')
    st.markdown(vw.h1("groups", "Team overview"), unsafe_allow_html=True)
    urgency.render(q, T, team=True, execute=execute, q_live=qlive)
    st.markdown("Every firm sending logistics data to **Audi plant 21** – supplier and carrier side combined. "
                "Open any firm's cockpit from the **Suppliers** / **Carriers** lists on the start page.")
    n_msgs = int(sup["n_4933"].sum() + sup["n_4987"].sum() + car["n_4945"].sum())
    c = st.columns(4)
    c[0].metric("Suppliers", f"{len(sup):,}", f"avg score {sup['quality_score'].mean():.0f}")
    c[1].metric("Carriers", f"{len(car):,}", f"avg score {car['quality_score'].mean():.0f}")
    c[2].metric("Messages", f"{n_msgs:,}")
    n_fix = 0
    try:
        n_fix = int(q(f"SELECT count(*) AS n FROM {T}.fix_log_c")["n"][0]) + \
                int(q(f"SELECT count(*) AS n FROM {T}.fix_log_carrier")["n"][0])
    except Exception:
        pass
    c[3].metric("Fix decisions", f"{n_fix:,}")

    def ranking(df, role, asc):
        # only the essentials: placement, company, score - the name links to the cockpit
        k = ROLES[role]["key"]
        r = df.sort_values("quality_score", ascending=asc).head(5).reset_index(drop=True)
        return pd.DataFrame({
            "#": [f"{i}." for i in range(1, len(r) + 1)],
            "company": r["display_name"].values,
            "score": r["quality_score"].round(0).astype(int).values,
            "link": ("?company=" + role + ":" + r[k].astype(str)).values,
        })

    l, r = st.columns(2, gap="large")
    with l.container(border=True):
        st.markdown(f'{vw.ic("factory")} <b>Suppliers · worst 5</b> (fix these first)', unsafe_allow_html=True)
        st.markdown(vw.table(ranking(sup, "Supplier", True), link_col="company"), unsafe_allow_html=True)
        st.markdown(f'{vw.ic("star")} <b>Best in class</b>', unsafe_allow_html=True)
        st.markdown(vw.table(ranking(sup, "Supplier", False), link_col="company"), unsafe_allow_html=True)
    with r.container(border=True):
        st.markdown(f'{vw.ic("local_shipping")} <b>Carriers · worst 5</b> (fix these first)', unsafe_allow_html=True)
        st.markdown(vw.table(ranking(car, "Carrier", True), link_col="company"), unsafe_allow_html=True)
        st.markdown(f'{vw.ic("star")} <b>Best in class</b>', unsafe_allow_html=True)
        st.markdown(vw.table(ranking(car, "Carrier", False), link_col="company"), unsafe_allow_html=True)

    top = q(f"""
        SELECT r.category, f.severity, r.msg_type, f.responsible, r.problem,
               count(*) AS findings, count(DISTINCT f.supplier_code) AS sup, count(DISTINCT f.carrier_code) AS car
        FROM {T}.findings_c f JOIN {T}.rules_c r USING (rule_id)
        WHERE f.severity IN ('error', 'warning')
        GROUP BY ALL ORDER BY findings DESC LIMIT 10""")
    rows = [{"severity": s["severity"], "issue": s["problem"], "findings": int(s["findings"]),
             "firms affected": int(s["sup"] + s["car"])} for _, s in top.iterrows()]
    st.markdown(vw.h2("report", "Top issues across all firms"), unsafe_allow_html=True)
    st.markdown(vw.table(pd.DataFrame(rows), led_cols=("severity",)), unsafe_allow_html=True)

    try:
        recent = qlive(f"""
            (SELECT user_email, decision, ts, message_key FROM {T}.fix_log_c)
            UNION ALL (SELECT user_email, decision, ts, message_key FROM {T}.fix_log_carrier)
            ORDER BY ts DESC LIMIT 8""")
        if not recent.empty:
            # only the essentials: who decided what, when, on which message
            recent = recent.rename(columns={"user_email": "who", "ts": "when", "message_key": "message"})
            recent["who"] = recent["who"].str.split("@").str[0]
            recent["when"] = pd.to_datetime(recent["when"]).dt.strftime("%d %b %H:%M")
            recent = recent[["who", "decision", "when", "message"]]
            st.markdown(vw.h2("history", "Latest fix decisions"), unsafe_allow_html=True)
            st.markdown(vw.table(recent), unsafe_allow_html=True)
    except Exception:
        pass

    # the full lists, folded away: every company reachable from the team page too
    def full_list(df, role_):
        k_ = ROLES[role_]["key"]
        v_ = df.sort_values("quality_score", ascending=False)
        return pd.DataFrame({
            "company": v_["display_name"].values,
            "messages": v_["n_messages"].astype(int).values,
            "matching": v_["score_matching"].round(0).astype(int).values,
            "complete": v_["score_completeness"].round(0).astype(int).values,
            "format": v_["score_format"].round(0).astype(int).values,
            "overall": v_["quality_score"].round(0).astype(int).values,
            "link": ("?company=" + role_ + ":" + v_[k_].astype(str)).values,
        })

    def team_table(df, role_, search_key):
        """Searchable full list with live suggestions, inside the team-page expanders."""
        k_ = ROLES[role_]["key"]
        term = st.text_input("Search", placeholder="Type a name or code…", key=search_key,
                             label_visibility="collapsed").strip()
        view = df
        if term:
            hit = (df["display_name"].str.contains(term, case=False, regex=False)
                   | df[k_].astype(str).str.contains(term, case=False, regex=False))
            view = df[hit]
            if view.empty:
                st.info(f"No {role_.lower()} matches '{term}' in this table.")
                return
            # live suggestions: every match as one click straight into its cockpit
            st.caption(f"{len(view)} match(es) – click to open the cockpit")
            for _, r in view.head(10).iterrows():
                if st.button(f"{r['display_name']} ({r[k_]}) · score {r['quality_score']:.0f}",
                             key=f"sug_{search_key}_{r[k_]}", use_container_width=True):
                    st.query_params["company"] = f"{role_}:{r[k_]}"
                    st.rerun()
            if len(view) > 10:
                st.caption(f"…and {len(view) - 10} more – keep typing to narrow down.")
            return
        st.caption(f"{len(view)} of {len(df)} companies · click a name to open the cockpit")
        st.markdown(vw.table(full_list(view, role_), link_col="company"), unsafe_allow_html=True)

    with st.expander(f"All suppliers ({len(sup)})"):
        team_table(sup, "Supplier", "find_team_sup")
    with st.expander(f"All carriers ({len(car)})"):
        team_table(car, "Carrier", "find_team_car")
    st.stop()


def handle_deep_link():
    """Clicking a company name in any table links to ?company=Role:code; open that cockpit here."""
    dl = st.query_params.get("company")
    if dl and ":" in dl:
        r_, _, c_ = dl.partition(":")
        r_ = r_.capitalize()
        if r_ in ROLES:
            st.session_state.role, st.session_state.code = r_, c_
        try:
            del st.query_params["company"]
        except Exception:
            pass
    # the home-page cards link to ?view=Team|Supplier|Carrier
    v_ = st.query_params.get("view")
    if v_ in ("Team", "Supplier", "Carrier"):
        st.session_state.pick_role = v_
        try:
            del st.query_params["view"]
        except Exception:
            pass


handle_deep_link()
if "code" not in st.session_state:
    entry_screen()
    st.stop()

role, code = st.session_state.role, st.session_state.code
key = ROLES[role]["key"]
scores = load_partners(role)
me = scores[scores[key] == code].iloc[0]

# ------------------------------------------------------------------ header
top_bar(f'{vw.ic(ROLES[role]["icon"])} {role}s', me["display_name"], list_role=role)
with st.sidebar:
    if IS_MAPPED:
        with st.container(border=True):
            st.caption(f"{EMAIL} · {LOGIN.iloc[0]['role']}")
            st.markdown(f"**{me['display_name']}**")
            st.caption(f"code {code}")
    st.caption(f"What you send: {ROLES[role]['sends']}")
st.markdown(vw.h1(ROLES[role]["icon"], str(me["display_name"])), unsafe_allow_html=True)
urgency.render(q, T, role=role, code=code)
st.markdown("You're viewing the data this company sends to Audi plant 21: "
            + (f"**{int(me['n_4933'])} transport orders** and **{int(me['n_4987'])} delivery notes**." if role == "Supplier"
               else f"**{int(me['n_4945'])} truck status updates**."))


@st.dialog("Check a message before you send it", width="large")
def checker_dialog():
    """Sandbox: paste or upload one VDA message, get it checked against all cockpit rules."""
    st.caption("Paste or upload the JSON message exactly as your system would send it. "
               "It is checked against all VDA rules that can be judged from the message itself "
               "\u2013 nothing is stored or sent.")
    up = st.file_uploader("Upload a .json file", type=["json", "txt"], key="chk_file")
    pasted = st.text_area("\u2026or paste the JSON here", height=180, key="chk_paste",
                          placeholder='{"VDA4933T1": \u2026} \u00b7 {"IFTSTA": \u2026} \u00b7 DESADV JSON')
    raw = up.getvalue().decode("utf-8", errors="replace") if up is not None else pasted.strip()
    if not raw:
        return
    try:
        d = json.loads(raw)
    except json.JSONDecodeError as e:
        st.error(f"This is not valid JSON: {e}")
        return
    label, found = checker.check(d, q, T)
    st.markdown(f"**{label}**")
    n_err = sum(1 for x in found if x["severity"] == "error")
    n_warn = sum(1 for x in found if x["severity"] == "warning")
    if not found:
        st.success("This message passes all VDA rules \u2013 send it.")
        return
    if n_err or n_warn:
        st.error(f"{n_err} error(s) and {n_warn} warning(s) \u2013 fix these before sending.")
    else:
        st.info("Only cosmetic notes \u2013 nothing that stops the truck.")
    for x in found:
        st.markdown(vw.led(x["severity"], x["severity"].upper()), unsafe_allow_html=True)
        with st.expander(f"**{x['problem']}**"):
            if x.get("value"):
                st.markdown(f"Sent value: `{x['value']}`")
            st.markdown(f"**VDA field:** `{x['field'] or '-'}`")
            st.markdown(f"**How to fix:** {x['fix']}")


rank = (scores["quality_score"] < me["quality_score"]).mean() * 100
c = st.columns([1.15, 1, 1, 1])
c[0].markdown(gauge_html(me["quality_score"], "Quality score"), unsafe_allow_html=True)
c[0].caption(f"better than {rank:.0f}% of {role.lower()}s")
c[1].metric("Matching", f"{me['score_matching']:.0f}%", help="Share of your messages that can be linked into the digital transport file (TO number, delivery note, references).")
c[2].metric("Completeness", f"{me['score_completeness']:.0f}%", help="Share of messages with all mandatory content (parts, quantities, timeslot, plate, GPS).")
c[3].metric("Format", f"{me['score_format']:.0f}%", help="Share of messages with well-formed values (DUNS, dates, encoding, structure).")

WHY_MATTERS = {
    "Supplier": (
        "**Why your data quality matters.** Your parts go straight from the truck onto an assembly line at "
        "Audi plant 21 (Ingolstadt). Three electronic messages follow every truck: your **transport order** "
        "(VDA 4933, the booking of the pick-up), your **delivery note** (VDA 4987, what is on the truck) and the "
        "carrier's **status updates** (VDA 4945, where the truck is). Audi links all three into one **digital "
        "transport file**. If a number is missing or wrong, the file has a gap: the truck cannot be matched at "
        "the gate, someone must check it by hand, unloading is delayed – and a missing part can stop the whole "
        "line. Clean messages mean your truck drives straight through the gate and your parts reach the line "
        "on time."),
    "Carrier": (
        "**Why your data quality matters.** Your truck carries parts that an assembly line at Audi plant 21 "
        "(Ingolstadt) needs at a fixed minute. Your **status messages** (VDA 4945: GPS position, truck plate, "
        "gate timeslot) are what tell the plant gate that you are coming, when, and with which delivery. Audi "
        "links them with the supplier's **transport order** (VDA 4933) and **delivery note** (VDA 4987) into "
        "one **digital transport file**. If the delivery note number or order number is missing, your status "
        "cannot be matched: the gate slot is wasted, you wait at the ramp, and everything must be checked by "
        "hand. Clean messages mean your truck is expected, waved through and unloaded on time."),
}
# the fix tables are owned by different teammates - if the viewer lacks permission there,
# the section degrades to hidden instead of an error page
try:
    has_fixes = (
        int(q(f"SELECT count(*) AS n FROM {T}.fix_suggestions_c WHERE supplier_code = :code",
              code=code)["n"][0]) > 0
        or not fixes.latest_decisions(qlive, T, code).empty
    ) if role == "Supplier" else (
        int(q(f"SELECT count(*) AS n FROM {T}.fix_suggestions_carrier WHERE carrier_code = :code",
              code=code)["n"][0]) > 0
        or not fixes.latest_decisions_carrier(qlive, T, code).empty
    )
except Exception:
    has_fixes = False
if has_fixes:
    st.markdown(vw.h2l("build", "Fix it here"), unsafe_allow_html=True)
    st.caption("Suggested fixes you can approve with one click – every decision is logged, the original message stays untouched.")
    try:
        if role == "Supplier":
            fixes.render(q, qlive, execute, T, code, me)
        else:
            fixes.render_carrier(q, qlive, execute, T, code, me)
    except Exception:
        st.info("The suggested fixes are not readable with your permissions – everything else on this page still works.")
    st.divider()

left = st.container()

# ------------------------------------------------------------------ problems
with left:
    problems = q(f"""
        SELECT f.rule_id, r.category, f.severity, r.problem, r.field_path, r.fix, r.msg_type,
               count(*) AS n, count(DISTINCT f.message_key) AS messages
        FROM {T}.findings_c f JOIN {T}.rules_c r USING (rule_id)
        WHERE f.{key} = :code AND f.responsible = :role
        GROUP BY f.rule_id, r.category, f.severity, r.problem, r.field_path, r.fix, r.msg_type
        ORDER BY CASE f.severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, n DESC
    """, code=code, role=role.lower())
    # info-level findings only for companies without errors - otherwise it is too much noise
    if not problems.empty and (problems["severity"] == "error").any():
        problems = problems[problems["severity"] != "info"]
    # which problems the suggested fixes above solve, and which need action in the company's own system
    FIXABLE_RULES = fixes.FIXABLE if role == "Supplier" else fixes.FIXABLE_CARRIER
    pend, appr, manual_n = {}, {}, {}
    try:
        fxstat = fixes.fix_status(q, T, role, code)
        pend = {r["rule_id"]: int(r["n"]) for _, r in fxstat[fxstat["kind"] == "pending"].iterrows()}
        appr = {r["rule_id"]: int(r["n"]) for _, r in fxstat[fxstat["kind"] == "approved"].iterrows()}
    except Exception:
        pass
    try:
        mstat = qlive(f"SELECT rule_id, count(DISTINCT message_key) AS n FROM {T}.fix_log_manual "
                      "WHERE role = :r AND company_code = :c GROUP BY 1", r=role.lower(), c=code)
        manual_n = {r["rule_id"]: int(r["n"]) for _, r in mstat.iterrows()}
    except Exception:
        pass
    if problems.empty:
        pass  # nothing to fix in their own system - the whole section is skipped
    else:
        st.markdown(vw.h2l("engineering", "Fix it in your own system"), unsafe_allow_html=True)
        st.caption("These problems need a change in the messages your system sends – the 'How to fix' notes and "
                   "the IT note tell you what to do. Test a change with the checker at the bottom before it goes live.")
        st.markdown(vw.h2("report", "Your top problems"), unsafe_allow_html=True)
        n_here = problems[problems["rule_id"].isin(FIXABLE_RULES)]["rule_id"].nunique()
        n_own = problems[~problems["rule_id"].isin(FIXABLE_RULES)]["rule_id"].nunique()
        st.caption(f"**{n_here} problem(s) can be fixed right here** with the suggested fixes above · "
                   f"**{n_own} need a change in your own system** – the 'How to fix' text and the "
                   "IT note tell you what to do.")
        st.caption("**error** = must be fixed, the truck cannot be matched · "
                   "**warning** = should be fixed, risks delays · "
                   "**info** = cosmetic, does not stop the truck")

    def text_cols(df, min_px=70, max_px=420):
        """Column widths that adapt to the longest text in each column, so no field is cut off."""
        if df.empty:
            return {}
        return {c: st.column_config.TextColumn(
                    width=min(max_px, max(min_px, int(df[c].astype(str).str.len().max() * 8) + 30)))
                for c in df.columns}

    def status_line(rule_id):
        """Colored one-liner above each problem: where this problem gets solved.
        None = nothing worth showing (e.g. a fixable rule without suggestions yet)."""
        if rule_id in FIXABLE_RULES:
            if pend.get(rule_id):
                done = f" · {appr[rule_id]:,} already fixed" if appr.get(rule_id) else ""
                return (f":blue[**Fix in the cockpit** – {pend[rule_id]:,} open suggestion(s){done} "
                        f"– decide in the suggested-fixes section above]")
            if appr.get(rule_id):
                return f":green[{appr[rule_id]:,} already fixed via the cockpit – nothing left to decide]"
            return None
        noted = f" · {manual_n[rule_id]:,} already corrected in the cockpit" if manual_n.get(rule_id) else ""
        return f":orange[**Your action** – fix this in your own system{noted}]"

    sev_kind = {"error": "error", "warning": "warning"}
    for _, p in problems.head(8).iterrows():
        corrected_n = manual_n.get(p["rule_id"], 0)
        counts = (f"{max(int(p['messages']) - corrected_n, 0)} message(s) open · {corrected_n} corrected"
                  if corrected_n else f"{p['messages']} message(s)")
        st.markdown(vw.led(sev_kind.get(p["severity"], "info"), p["severity"].upper()), unsafe_allow_html=True)
        sl = status_line(p["rule_id"])
        if sl:
            st.markdown(sl)
        with st.expander(f"**{p['problem']}** — {counts} · VDA {p['msg_type']}"):
            st.markdown(f"**VDA field:** `{p['field_path'] or '—'}`")
            st.markdown(f"**How to fix:** {p['fix']}")
            ex = q(f"""
                SELECT f.msg_date AS date,
                       CASE f.msg_type WHEN '4933' THEN 'Transport order'
                                       WHEN '4987' THEN 'Delivery note'
                                       WHEN '4945' THEN 'Truck status' ELSE f.msg_type END AS document,
                       coalesce(CASE WHEN f.msg_type = '4933' THEN concat('order ', f.message_key)
                                     WHEN f.msg_type = '4987' AND f.message_key NOT LIKE '%.zip%'
                                       THEN concat('delivery note ', f.message_key)
                                END,
                                concat_ws(' · ',
                                  CASE WHEN m.to_number IS NOT NULL AND m.to_number <> 'null' AND m.to_number <> ''
                                       THEN concat('order ', m.to_number) END,
                                  CASE WHEN m.shipment_number IS NOT NULL THEN concat('delivery note ', m.shipment_number) END,
                                  CASE WHEN m.document_id IS NOT NULL THEN concat('status ', m.document_id) END,
                                  CASE WHEN m.plate IS NOT NULL THEN concat('plate ', m.plate) END),
                                concat('file ', regexp_extract(coalesce(f.source, f.message_key, ''), '[^/]+$', 0))) AS ref,
                       coalesce(f.value, '(not sent)') AS sent_value,
                       f.value AS raw_value, f.msg_type, f.message_key, f.source
                FROM {T}.findings_c f
                LEFT JOIN {T}.msg_4945_c m ON f.msg_type = '4945'
                     AND concat(m.document_id, '#', m.shipment_index) = f.message_key
                     AND m.carrier_code = f.carrier_code
                WHERE f.{key} = :code AND f.responsible = :role AND f.rule_id = :rule
                ORDER BY f.msg_date DESC LIMIT 5""", code=code, role=role.lower(), rule=p["rule_id"])
            # messages the company already corrected in the cockpit show as done
            try:
                corr = qlive(f"SELECT DISTINCT message_key FROM {T}.fix_log_manual "
                             "WHERE rule_id = :rule AND role = :r AND company_code = :c",
                             rule=p["rule_id"], r=role.lower(), c=code)
                done = set(corr["message_key"])
            except Exception:
                done = set()
            ex = ex.assign(corrected=["corrected" if k_ in done else "" for k_ in ex["message_key"]])
            st.caption("Latest affected messages – in which document, which value")
            view = ex[["date", "document", "ref", "sent_value", "corrected"]]
            st.markdown(vw.table(view, led_cols=("corrected",)), unsafe_allow_html=True)
            if p["rule_id"] not in FIXABLE_RULES and not ex.empty:
                # ✏️ note the correct value where no automatic fix exists
                ex = ex.reset_index(drop=True)
                tab = pd.DataFrame({"reference": ex["ref"], "sent": ex["sent_value"]})
                tab["correct value"] = ""
                edited = st.data_editor(tab, hide_index=True, use_container_width=True,
                                        key=f"man::{p['rule_id']}", disabled=["reference", "sent"],
                                        column_config={**text_cols(tab[["reference", "sent"]]),
                                                       "correct value": st.column_config.TextColumn(width=200)})
                filled = edited["correct value"].astype(str).str.strip().ne("")
                n_filled = int(filled.sum())
                if st.button(f"Save {n_filled} correction(s)", key=f"save::{p['rule_id']}", type="primary",
                             disabled=n_filled == 0, use_container_width=True):
                    rows = [{"user_email": fixes.current_user(), "role": role.lower(), "company_code": code,
                             "rule_id": p["rule_id"], "msg_type": ex["msg_type"][i],
                             "message_key": ex["message_key"][i], "ref_number": str(ex["ref"][i]),
                             "old_value": "" if pd.isna(ex["raw_value"][i]) else str(ex["raw_value"][i]),
                             "new_value": str(edited["correct value"][i]), "source": str(ex["source"][i])}
                            for i in range(len(edited)) if filled[i]]
                    fixes.log_manual(execute, T, rows)
                    st.toast(f"{len(rows)} correction(s) saved")
                    st.rerun()
                try:
                    noted_rows = qlive(f"""SELECT ref_number AS reference, old_value AS sent,
                                                  new_value AS `correct value`, user_email, ts
                                         FROM {T}.fix_log_manual
                                         WHERE rule_id = :rule AND role = :r AND company_code = :code
                                         ORDER BY ts DESC LIMIT 10""", rule=p["rule_id"], r=role.lower(), code=code)
                except Exception:
                    noted_rows = pd.DataFrame()
                if not noted_rows.empty:
                    st.caption(f"Already noted corrections (latest {len(noted_rows)}):")
                    st.markdown(vw.table(noted_rows), unsafe_allow_html=True)

    if not problems.empty:
        st.markdown(vw.h2("monitoring", "Trend"), unsafe_allow_html=True)
        if role == "Supplier":
            msgs = f"""SELECT requested_shipment_date AS d, '4933' AS t, coalesce(to_number, workflow_id) AS k FROM {T}.msg_4933_c WHERE supplier_code = :code
                       UNION ALL
                       SELECT despatch_date, '4987', coalesce(shipment_number, asn_number, source) FROM {T}.msg_4987_c WHERE supplier_code = :code"""
        else:
            msgs = f"""SELECT geo_date AS d, '4945' AS t, document_id || '#' || shipment_index AS k FROM {T}.msg_4945_c WHERE carrier_code = :code"""
        trend = q(f"""
            WITH m AS ({msgs}),
                 f AS (SELECT DISTINCT msg_type AS t, message_key AS k FROM {T}.findings_c
                       WHERE {key} = :code AND responsible = :role AND severity IN ('error','warning'))
            SELECT to_date(m.d) AS day, count(*) AS messages,
                   round(100 * (count(*) - count(f.k)) / count(*), 1) AS pct_clean
            FROM m LEFT JOIN f ON m.t = f.t AND m.k = f.k
            WHERE m.d IS NOT NULL GROUP BY 1 ORDER BY 1""", code=code, role=role.lower())
        if not trend.empty:
            st.caption("% of your messages per day without errors or warnings")
            st.line_chart(trend.set_index("day")["pct_clean"], height=200)

# ------------------------------------------------------------------ test & why
st.divider()
st.markdown(vw.h2l("science", "Test a message before you send it"), unsafe_allow_html=True)
st.caption("Not sure a change in your system is correct? Paste or upload one message – it is checked against "
           "all VDA rules that can be judged from the message itself. Nothing is stored or sent.")
if st.button("Check a message", key="open_checker", type="primary"):
    checker_dialog()

with st.expander("Why does data quality matter for you? (1 minute)"):
    st.markdown(WHY_MATTERS[role])


# ------------------------------------------------------------------ assistant
AGENT_MODEL = os.environ.get("AGENT_MODEL", "databricks-qwen3-next-80b-a3b-instruct")
TOOL_LABEL = {
    "get_my_overview": "your scores", "get_issue_details": "problem details", "get_message": "your message",
    "ask_statistics": "statistics (Genie)", "list_fix_suggestions": "fix suggestions",
    "explain_fix_suggestion": "evidence", "propose_fix": "fix proposal",
}


if LOCAL:

    def llm(body):
        raise RuntimeError("The assistant needs a Databricks model endpoint - not available in the local demo.")


    def genie(question):
        return "", []

else:

    def llm(body):
        return WorkspaceClient().api_client.do("POST", f"/serving-endpoints/{AGENT_MODEL}/invocations", body=body)


    def genie(question):
        """Ad-hoc statistics via the Genie space: returns (text, rows)."""
        w = WorkspaceClient()
        msg = w.genie.start_conversation_and_wait(GENIE_SPACE_ID, question)
        text, rows = [], []
        for a in msg.attachments or []:
            if a.text and a.text.content:
                text.append(a.text.content)
            if a.query:
                try:
                    res = w.genie.get_message_attachment_query_result(GENIE_SPACE_ID, msg.conversation_id, msg.id, a.attachment_id)
                    sr = res.statement_response
                    cols_ = [c_.name for c_ in sr.manifest.schema.columns]
                    rows = [dict(zip(cols_, r)) for r in (sr.result.data_array or [])]
                except Exception:
                    pass
        return "\n".join(text), rows


@st.dialog("Assistant", width="large")
def assistant_dialog():
    st.caption("Ask in your own words, in any language. It looks up **your** messages, explains problems "
               "and can propose fixes – you always decide.")
    chat = st.session_state.setdefault(f"agent::{role}::{code}", [])
    starters = (["What should I fix first?", "Fix my delivery notes", "Explain my score"] if role == "Supplier"
                else ["What should I fix first?", "Show me a real example", "Explain my score"])
    clicked = None
    if not chat:
        st.info("Try: *What should I fix first?* · *Show me an example of my most common error* · "
                + ("*Fix my delivery notes*" if role == "Supplier" else "*What must I change in my messages?*"))
        cols = st.columns(len(starters))
        for i, s_ in enumerate(starters):
            if cols[i].button(s_, key=f"start::{i}", use_container_width=True):
                clicked = s_
    # a question submitted via the bottom input in the previous run is answered first,
    # so the newest exchange lands inside the conversation – like a real chat history
    prompt = st.session_state.pop(f"pending::{role}::{code}", None) or clicked
    if prompt:
        window = fixes.WINDOWS.get(st.session_state.get(f"window::{code}", ""), "next_day")
        ag = Agent(q, T, role, code, me["display_name"], llm, genie, window)
        history = [{"role": m["role"], "content": m["content"]} for m in chat]
        chat.append({"role": "user", "content": prompt, "id": len(chat)})
        with st.spinner("Looking into your data…"):
            try:
                res = ag.run(history, prompt)
            except Exception as e:
                res = {"text": f"⚠️ Sorry, something went wrong: {e}", "proposals": [], "trace": []}
        chat.append({"role": "assistant", "content": res["text"], "trace": res["trace"],
                     "proposals": res["proposals"], "id": len(chat)})
    for m in chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("trace"):
                used = dict.fromkeys(TOOL_LABEL.get(t["tool"], t["tool"]) for t in m["trace"])
                st.caption("Looked up: " + ", ".join(used))
            for j, p in enumerate(m.get("proposals", [])):
                with st.container(border=True):
                    kind = "ok" if p["confidence"] == "high" else "warning"
                    st.markdown(f'{vw.led(kind, "Fix proposal")} · delivery note **{p["delivery_note"]}**: '
                                f"order number `{p['current_value'] or 'empty'}` → **`{p['chosen']}`**",
                                unsafe_allow_html=True)
                    if p.get("status"):
                        st.caption("Approved – see Done above" if p["status"] == "approved" else "Rejected – see Done above")
                    else:
                        c1, c2 = st.columns(2)
                        if c1.button("Approve", key=f"pa::{m['id']}::{j}", type="primary", use_container_width=True):
                            fixes.log(execute, T, [fixes.row_for_log(p, "approved", p["chosen"])])
                            p["status"] = "approved"
                            st.toast("Fix approved – see Done in the suggested-fixes section")
                        if c2.button("Reject", key=f"pr::{m['id']}::{j}", use_container_width=True):
                            fixes.log(execute, T, [fixes.row_for_log(p, "rejected")])
                            p["status"] = "rejected"
                            st.toast("Fix rejected")

    # the input sits at the bottom, like in a real chat; submissions are answered on the next run
    prompt = st.chat_input("Ask the assistant…", key=f"chat_in::{role}::{code}")
    if prompt:
        st.session_state[f"pending::{role}::{code}"] = prompt
        st.rerun(scope="fragment")


# floating chat bubble, bottom right: opens the assistant dialog on click
BUBBLE_CSS = """
<style>
.st-key-chat_bubble { position: fixed; bottom: 1.4rem; right: 1.4rem; z-index: 9998; width: auto !important; }
.st-key-chat_bubble .stCaption { text-align: right; margin: 0 .3rem .4rem 0; color: #001E50; font-weight: 600; }
.st-key-chat_bubble button {
    border-radius: 9999px !important; padding: .5rem 1.5rem !important; width: auto !important;
    font-weight: 700; letter-spacing: .5px; text-transform: uppercase; font-size: .82rem;
    box-shadow: 0 6px 18px rgba(0, 30, 80, .3);
}
</style>
"""
st.markdown(BUBBLE_CSS, unsafe_allow_html=True)
with st.container(key="chat_bubble"):
    st.caption("Questions?")
    if st.button("Ask", key="open_assistant", type="primary", disabled=LOCAL,
                 help="Ask the assistant about your data" if not LOCAL
                 else "The assistant runs on a Databricks model endpoint - not available in the local demo."):
        assistant_dialog()
