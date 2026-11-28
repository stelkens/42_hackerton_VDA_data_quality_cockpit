"""Urgency window: the info that must arrive in the next 24 hours so trucks drive straight
through the gate.

All cockpit data is a fixed historical set (June 2026), so this panel runs a simulation:
it picks a cutoff ("Stichtag"), pretends only messages received by that moment exist, and looks
at the trucks whose arrival at the plant falls within the following 24 hours. For those trucks
it ranks the most urgent missing information, per role (carrier / supplier).
"""
import pandas as pd
import streamlit as st

import vw

# cutoffs: the fixed 16 June 2026 simulation, plus "Today" (live date, window = next 24 hours)
CUTOFFS = {
    "16 June 2026, 08:00": ("2026-06-16", "2026-06-17"),
}


def _today_pair():
    """'Today': this morning 08:00, window = trucks arriving until tomorrow 08:00."""
    t = pd.Timestamp.today().normalize()
    return t.strftime("%Y-%m-%d"), (t + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

_CSS = """
<style>
.st-key-urgent_panel {
    background: #F0F7FC;
    border: 1px solid #CBE3F5 !important;
    border-left: 4px solid #E5322D;
    border-radius: 6px;
}
.vw-urgent-head { display: flex; align-items: center; gap: .5rem; font-size: 1.05rem; color: #001E50; font-weight: 700; }
</style>
"""


def _sql(T, cut, arr):
    """Fine-grained urgent items: one row per (role, rule, carrier, supplier).

    due:   trucks due at the gate in the 24h after the cutoff, booking known at the cutoff
    stat:  truck statuses (VDA 4945) already received for those bookings
    note:  delivery notes (VDA 4987) already received that belong to those bookings
           (direct TO reference, or the detective's booking link)
    """
    return f"""
    WITH due AS (
      SELECT coalesce(to_number, workflow_id) AS k, to_number AS to_no,
             supplier_code AS sup, carrier_code AS car
      FROM {T}.msg_4933_c
      WHERE to_date(estimated_arrival_date) = date '{arr}' AND to_date(despatch_advice_date) <= date '{cut}'
    ),
    stat AS (
      SELECT DISTINCT d.k, d.car, d.sup, concat(m.document_id, '#', m.shipment_index) AS mk
      FROM due d JOIN {T}.msg_4945_c m ON m.to_number = d.to_no AND to_date(m.geo_date) <= date '{cut}'
    ),
    note AS (
      SELECT DISTINCT d.k, d.sup, d.car, m.shipment_number AS sn FROM due d
        JOIN {T}.msg_4987_c m ON m.to_number = d.to_no AND to_date(m.despatch_date) <= date '{cut}'
      UNION
      SELECT DISTINCT d.k, d.sup, d.car, s.delivery_note FROM due d
        JOIN {T}.fix_suggestions_c s ON s.suggested_value = d.k AND to_date(s.despatch_date) <= date '{cut}'
    )
    SELECT * FROM (
      SELECT f.responsible AS side, d.car AS car_code, d.sup AS sup_code, r.rule_id, r.plain_title,
             f.severity, count(DISTINCT d.k) AS trucks, count(DISTINCT f.message_key) AS msgs
      FROM due d
      JOIN stat s ON s.k = d.k
      JOIN {T}.findings_c f ON f.msg_type = '4945' AND f.message_key = s.mk AND f.msg_date <= '{cut} 08:00:00'
      JOIN {T}.rules_c r USING (rule_id)
      WHERE f.severity IN ('error', 'warning')
      GROUP BY ALL
      UNION ALL
      SELECT f.responsible, d.car, d.sup, r.rule_id, r.plain_title, f.severity,
             count(DISTINCT d.k), count(DISTINCT f.message_key)
      FROM due d
      JOIN {T}.findings_c f ON f.msg_type = '4933' AND f.message_key = d.k AND f.msg_date <= '{cut} 08:00:00'
      JOIN {T}.rules_c r USING (rule_id)
      WHERE f.severity IN ('error', 'warning') AND r.rule_id <> 'T1_NO_STATUS'
      GROUP BY ALL
      UNION ALL
      SELECT f.responsible, n.car, n.sup, r.rule_id, r.plain_title, f.severity,
             count(DISTINCT n.k), count(DISTINCT f.message_key)
      FROM note n
      JOIN {T}.findings_c f ON f.msg_type = '4987' AND f.message_key = n.sn AND f.msg_date <= '{cut} 08:00:00'
      JOIN {T}.rules_c r USING (rule_id)
      WHERE f.severity IN ('error', 'warning')
      GROUP BY ALL
      UNION ALL
      SELECT 'carrier', d.car, d.sup, 'NO_STATUS_YET', 'Truck has not reported any status yet', 'error',
             count(DISTINCT d.k), 0
      FROM due d
      WHERE NOT EXISTS (SELECT 1 FROM {T}.msg_4945_c m
                        WHERE m.to_number = d.to_no AND to_date(m.geo_date) <= date '{cut}')
      GROUP BY ALL
    )
    """


def _firm_names(q, T):
    """code -> display name for carriers and suppliers (for the team panel)."""
    car = q(f"SELECT carrier_code AS code, display_name FROM {T}.scores_carrier_c")
    sup = q(f"SELECT supplier_code AS code, display_name FROM {T}.scores_supplier_c")
    return (dict(zip(car["code"].astype(str), car["display_name"])),
            dict(zip(sup["code"].astype(str), sup["display_name"])))


def _rank(g):
    """Urgency order: no status at all first, then errors, then warnings; then truck count."""
    prio = (g["rule_id"].eq("NO_STATUS_YET").astype(int) * 2) + (g["severity"] == "error").astype(int)
    return g.assign(_p=prio).sort_values(["_p", "trucks"], ascending=[False, False]).drop(columns="_p")


def _current_user():
    try:
        return st.context.headers.get("X-Forwarded-Email") or "unknown"
    except Exception:
        return "unknown"


def _app_url():
    """This app's own URL, so mails can deep-link straight into a firm's cockpit."""
    try:
        host = st.context.headers.get("Host") or st.context.headers.get("X-Forwarded-Host")
        if host:
            return "https://" + host
    except Exception:
        pass
    return ""


def _eml_draft(subject, html, text, from_email):
    """A real .eml file that mail apps open as an editable, ready-to-send draft."""
    from email.message import EmailMessage
    m = EmailMessage()
    m["Subject"] = subject
    if from_email and from_email != "unknown":
        m["From"] = from_email
    m["X-Unsent"] = "1"  # Outlook / Thunderbird / Apple Mail open it as a draft, not a read mail
    m.set_content(text)
    m.add_alternative(html, subtype="html")
    return m.as_bytes()


def _follow_up_mails(q, T, it, arr, execute=None, q_live=None):
    """Team view: one ready-to-send .eml draft per firm, plus who was already contacted."""
    if it is None or it.empty:
        return
    names_car, names_sup = _firm_names(q, T)
    rules_df = q(f"SELECT rule_id, fix FROM {T}.rules_c")
    how_to = dict(zip(rules_df["rule_id"], rules_df["fix"].fillna("")))
    user, base = _current_user(), _app_url()
    role_label = {"carrier": "Carrier", "supplier": "Supplier"}

    # who was already contacted (live query, so a fresh 'mark' shows immediately)
    contacted = {}
    if q_live is not None:
        try:
            ml = q_live(f"SELECT role, company_code, max(ts) AS ts FROM {T}.mail_log GROUP BY 1, 2")
            contacted = {(r.role, str(r.company_code)): str(r.ts)[:16] for r in ml.itertuples()}
        except Exception:
            contacted = {}

    # one mail per responsible firm (a carrier can be responsible for bookings of several suppliers)
    it = it.copy()
    it["firm"] = it["car_code"].astype(str).where(it["side"] == "carrier", it["sup_code"].astype(str))
    drafts = []
    for (side, code), grp_df in it.groupby(["side", "firm"]):
        name = str((names_car if side == "carrier" else names_sup).get(code, code))
        items = (grp_df.sort_values(["severity", "trucks"], ascending=[True, False])
                      .groupby("rule_id", as_index=False)
                      .agg(title=("plain_title", "first"), severity=("severity", "first"),
                           trucks=("trucks", "sum"), msgs=("msgs", "sum")))
        subject = f"Action needed before {arr} 08:00 – your trucks arriving at Audi plant 21"
        link = f"{base}/?company={role_label[side]}:{code}" if base else ""
        rows_html, lines = [], []
        for _, i in items.iterrows():
            fix = ("Send a truck status (VDA 4945) as soon as the tour starts." if i["rule_id"] == "NO_STATUS_YET"
                   else how_to.get(i["rule_id"], ""))
            col = "#E5322D" if i["severity"] == "error" else "#FF8A00"
            rows_html.append(
                f'<tr style="border-bottom:1px solid #E8EBEE;">'
                f'<td style="padding:8px 12px;">{i["title"]}</td>'
                f'<td style="padding:8px 12px;color:{col};font-weight:700;">{str(i["severity"]).upper()}</td>'
                f'<td style="padding:8px 12px;text-align:center;">{int(i["trucks"])}</td>'
                f'<td style="padding:8px 12px;">{fix}</td></tr>')
            lines.append(f"- [{str(i['severity']).upper()}] {i['title']} - {int(i['trucks'])} truck(s)")
            if fix:
                lines.append(f"    How to fix: {fix}")
        cockpit = (f'<p>You can check and correct your data directly in the '
                   f'<a href="{link}">VDA Data Quality Cockpit</a>.</p>') if link else ""
        html = (f"<html><body style=\"font-family:Arial,Helvetica,sans-serif;color:#001E50;font-size:14px;\">"
                f"<p>Hello {name} team,</p>"
                f"<p>of the trucks you send to our gate until <b>{arr} 08:00</b>, several still report "
                f"incomplete or wrong data. Audi cannot match them automatically at the gate, so they risk a "
                f"manual check and an unloading delay. Most urgent:</p>"
                f"<table cellpadding=\"0\" cellspacing=\"0\" border=\"0\" style=\"border-collapse:collapse;font-size:14px;\">"
                f"<tr style=\"background:#001E50;color:#ffffff;\">"
                f"<th style=\"padding:8px 12px;text-align:left;\">Issue</th>"
                f"<th style=\"padding:8px 12px;text-align:left;\">Severity</th>"
                f"<th style=\"padding:8px 12px;\">Trucks</th>"
                f"<th style=\"padding:8px 12px;text-align:left;\">How to fix</th></tr>"
                + "".join(rows_html) + "</table>" + cockpit +
                "<p>Please make sure the missing data reaches us within the next 24 hours.</p>"
                "<p>Kind regards,<br>Logistics data quality team - Audi plant 21</p></body></html>")
        text = "\n".join([f"Hello {name} team,", "",
                          f"of the trucks you send to our gate until {arr} 08:00, several still report",
                          "incomplete or wrong data. Audi cannot match them automatically at the gate, so they",
                          "risk a manual check and an unloading delay. Most urgent:", ""] + lines +
                         ["", "Please make sure the missing data reaches us within the next 24 hours.",
                          ("Check and correct your data directly in the VDA Data Quality Cockpit: " + link)
                          if link else "", "", "Kind regards,", "Logistics data quality team - Audi plant 21"])
        drafts.append({"name": name, "side": side, "role": role_label[side], "code": code,
                       "trucks": int(grp_df["trucks"].sum()), "items": items, "subject": subject,
                       "text": text, "eml": _eml_draft(subject, html, text, user),
                       "contacted": contacted.get((side, code))})
    if not drafts:
        return
    drafts.sort(key=lambda d: -d["trucks"])
    with st.expander(f"Follow-up mails for the {len(drafts)} firms on this list"):
        st.caption("One ready-to-send mail file (.eml) per firm: download it, double-click, press Send - "
                   "no copy-paste. 'Mark as contacted' records who you already wrote to.")
        hide = st.toggle("Hide firms already contacted", value=False, key="hide_contacted")
        shown = [d for d in drafts if not (hide and d["contacted"])]
        if hide and not shown:
            st.success("Every firm on this list has already been contacted.")
            return
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for d in shown:
                zf.writestr(f"follow_up_{d['role'].lower()}_{d['code']}.eml", d["eml"])
        st.download_button(f"Download all {len(shown)} drafts (.zip)", buf.getvalue(),
                           file_name=f"follow_up_mails_{arr}.zip", mime="application/zip",
                           use_container_width=True, key="zip_mails")
        from urllib.parse import quote
        for d in shown[:10]:
            label = f"{d['name']} ({d['role']}) — {d['trucks']} truck(s) affected"
            if d["contacted"]:
                label += f" · contacted {d['contacted']}"
            with st.expander(label):
                st.markdown(vw.table(pd.DataFrame({
                    "severity": d["items"]["severity"],
                    "issue": d["items"]["title"],
                    "trucks": d["items"]["trucks"].astype(int)}), led_cols=("severity",)),
                    unsafe_allow_html=True)
                b1, b2 = st.columns(2)
                b1.download_button("Download draft (.eml) - opens ready to send", d["eml"],
                                   file_name=f"follow_up_{d['role'].lower()}_{d['code']}.eml",
                                   mime="message/rfc822", use_container_width=True,
                                   key=f"dl_{d['side']}_{d['code']}")
                b2.markdown(f"[Open as plain text in your mail app](mailto:?subject={quote(d['subject'])}"
                            f"&body={quote(d['text'][:1700])})")
                if execute is not None:
                    if d["contacted"]:
                        st.caption(f"Marked as contacted: {d['contacted']}")
                    if st.button("Mark as contacted", key=f"mc_{d['side']}_{d['code']}",
                                 use_container_width=True):
                        execute(f"INSERT INTO {T}.mail_log (ts, user_email, role, company_code, company_name, n_items) "
                                "VALUES (current_timestamp(), :u, :r, :c, :n, :i)",
                                {"u": user, "r": d["side"], "c": d["code"], "n": d["name"],
                                 "i": int(len(d["items"]))})
                        st.rerun()
        if len(shown) > 10:
            st.caption(f"... and {len(shown) - 10} more in the zip download.")


def render(q, T, team=False, role=None, code=None, execute=None, q_live=None):
    """The urgency window panel: team=True aggregates all firms, otherwise filters one firm."""
    st.markdown(_CSS, unsafe_allow_html=True)
    with st.container(border=True, key="urgent_panel"):
        c1, c2 = st.columns([3.2, 2.4])
        c1.markdown(f'<div class="vw-urgent-head">{vw.ic("schedule", 22)} '
                    f'Next 24 hours \u2013 info still missing for trucks arriving at the gate</div>',
                    unsafe_allow_html=True)
        options = dict(CUTOFFS)
        options["Today"] = _today_pair()
        label = c2.radio("cutoff", list(options), horizontal=True, label_visibility="collapsed",
                         key="urgent_cutoff")
        cut, arr = options[label]
        due_n = int(q(f"""SELECT count(*) AS n FROM {T}.msg_4933_c
                          WHERE to_date(estimated_arrival_date) = date '{arr}'
                            AND to_date(despatch_advice_date) <= date '{cut}'""")["n"][0])
        stand = f"today ({cut})" if label == "Today" else label
        st.caption(f"Simulation \u00b7 stand {stand}, 08:00: only messages received by then are counted \u00b7 "
                   f"{due_n} trucks due at the gate until {arr}, 08:00. The 'How to fix' for each item "
                   "is in the problem sections below.")
        if due_n == 0:
            st.info("No trucks are due at the gate in the next 24 hours in the current data "
                    "(the demo data covers arrivals June\u2013July 2026). "
                    "Switch to the 16 June simulation to see the urgency window in action.")
            return

        it = q(_sql(T, cut, arr))
        if not team and role:
            side = role.lower()
            col = "car_code" if side == "carrier" else "sup_code"
            it = it[(it["side"] == side) & (it[col].astype(str) == str(code))]

        if it is None or it.empty:
            st.success("No urgent gaps for the trucks due in this window \u2013 their data is complete. "
                       "They can drive straight through the gate.")
            return

        it = it.copy()
        it["grp"] = it["car_code"].astype(str) + "|" + it["sup_code"].astype(str)
        g = (it.groupby(["side", "rule_id", "plain_title", "severity"], as_index=False)
                .agg(trucks=("trucks", "sum"), msgs=("msgs", "sum"), firms=("grp", "nunique")))
        g = _rank(g).head(8)

        if team:
            names_car, names_sup = _firm_names(q, T)
            worst = (it.groupby(["side", "grp"], as_index=False)["trucks"].sum())
            labels = []
            for _, r in worst.iterrows():
                car, sup = r["grp"].split("|")
                key = car if r["side"] == "carrier" else sup
                names = names_car if r["side"] == "carrier" else names_sup
                labels.append((str(names.get(key, key)), int(r["trucks"])))
            labels = sorted(labels, key=lambda x: -x[1])[:4]
            if labels:
                st.caption("Most affected: " + " \u00b7 ".join(f"{n} ({t} trucks)" for n, t in labels))

        disp = pd.DataFrame({
            "severity": g["severity"],
            "what is still missing": g["plain_title"],
            "trucks affected": g["trucks"].astype(int),
            "messages affected": g["msgs"].astype(int).where(g["msgs"] > 0, ""),
        })
        if team:
            disp.insert(2, "who must act", g["side"].map({"carrier": "Carrier", "supplier": "Supplier"}))
            disp["firms affected"] = g["firms"].astype(int)
        st.markdown(vw.table(disp, led_cols=("severity",)), unsafe_allow_html=True)

    if team:
        _follow_up_mails(q, T, it, arr, execute=execute, q_live=q_live)
