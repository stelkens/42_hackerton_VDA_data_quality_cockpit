"""Check a single VDA message (JSON) against all cockpit quality rules.

The same rules that produce the live findings, run on one message BEFORE it is
sent - so a supplier's or carrier's IT team can test a mapping change safely.
Rules that need other messages (e.g. 'no truck tracking mentions this booking')
cannot be judged here and are left to the live checks. Nothing is stored.
"""
import json
import re


# ---------------------------------------------------------------- helpers
# same behaviour as the ingestion core, so a message that passes here passes there
def aslist(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def g(obj, *path):
    """Safe nested get: g(d, 'a', 'b', 'c')."""
    for p in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(p)
    return obj


def s(v):
    """Normalise a scalar to a stripped string ('' for missing)."""
    if v is None:
        return ""
    return str(v).strip()


PLACEHOLDERS = {"", "0", "null", "none", "unknown", "folgt", "n/a", "na", "-", "tbd", "xxx"}


def is_placeholder(v):
    return s(v).lower() in PLACEHOLDERS


DUNS_RE = re.compile(r"^\d{9}$")
TIMESLOT_RE = re.compile(r"^\d{15}$")
HEX_RE = re.compile(r"^[0-9a-f]{10,}$")


def plausible_plate(v):
    v = s(v)
    if is_placeholder(v):
        return False
    if HEX_RE.match(v.lower()) and not re.search(r"[g-z]", v.lower()):
        return False  # hashed / technical id instead of a plate
    return bool(re.search(r"[A-Za-z]", v)) and bool(re.search(r"\d", v)) and 4 <= len(v.replace(" ", "").replace("-", "")) <= 10


def valid_geo(v):
    try:
        lat, lon = (float(x) for x in s(v).split(","))
    except ValueError:
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def parse_qty(v):
    try:
        return float(s(v))
    except (TypeError, ValueError):
        return None


def edi_date(value, fmt):
    """VDA4987 dates: 102 = CCYYMMDD, 203 = CCYYMMDDHHMM. Returns 'YYYY-MM-DD' or None."""
    v = s(value)
    if fmt == "102" and re.fullmatch(r"\d{8}", v):
        return f"{v[:4]}-{v[4:6]}-{v[6:8]}"
    if fmt == "203" and re.fullmatch(r"\d{12}", v):
        return f"{v[:4]}-{v[4:6]}-{v[6:8]}"
    return None


def iso_date(v):
    """VDA4933 dates come as 'YYYY-MM-DD' (or CCYYMMDD). Returns 'YYYY-MM-DD' or None."""
    v = s(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return v
    if re.fullmatch(r"\d{8}", v):
        return f"{v[:4]}-{v[4:6]}-{v[6:8]}"
    return None


def _to_exists(q, T, to_number):
    """Does this transport order number exist in the received VDA4933 T1 data?
    True/False, or None when it cannot be checked (no warehouse access)."""
    if not q or is_placeholder(to_number):
        return None
    try:
        df = q(f"SELECT 1 AS x FROM {T}.msg_4933_c WHERE to_number = :t LIMIT 1", t=to_number)
        return not df.empty
    except Exception:
        return None


# ---------------------------------------------------------------- rule catalog
# rule_id -> (severity, VDA field, how to fix, plain-language problem)
RULES = {
    "T1_TO_MISSING": ("error", "/beginningOfMessage/documentIdentifier",
                      "Send the transport order number in beginningOfMessage/documentIdentifier.",
                      "Your transport booking has no booking number"),
    "T1_NO_PARTS": ("error", "/listOfHandlingUnitGroup/handlingUnitGroupWithParts[]/despatchedArticle/partNumber",
                    "List every despatched article with its part number.",
                    "Your transport booking doesn't list the parts"),
    "T1_QTY_INVALID": ("error", "/.../despatchedArticle/despatchedQuantity/value",
                        "Send the positive despatched quantity per article.",
                        "A part amount in your booking is missing or zero"),
    "T1_DUNS_FORMAT": ("warning", "/shipFrom/duns",
                        "Use the 9-digit DUNS of the ship-from location.",
                        "Your company ID (DUNS) is not a valid 9-digit number"),
    "T1_DATE_ORDER": ("error", "/estimatedArrivalDateAndTime/date",
                      "Check pick-up and arrival dates; arrival must be after pick-up.",
                      "Arrival date is before the pick-up date"),
    "T1_ETA_PLACEHOLDER": ("info", "/estimatedArrivalDateAndTime/time",
                            "Send the planned arrival time (or the time window) instead of midnight.",
                            "Arrival time is always 00:00 (a default, not a plan)"),
    "T1_SINGLE_AS_OBJECT": ("info", "/listOfHandlingUnitGroup/handlingUnitGroupWithParts",
                            "Always send handlingUnitGroupWithParts as an array, even with one element.",
                            "Parts list sent in a non-standard technical form"),
    "T1_ENCODING": ("warning", "(text fields)",
                     "Encode the message in UTF-8 (or declare the EDIFACT character set correctly).",
                     "A special character (ä, ö, ü, ß) arrives broken"),
    "TS_TRANSPORTNO_PLACEHOLDER": ("error", "/statusMessage/transportNumber/referenceNumber",
                                    "Send the real transport / trip number as soon as it is known.",
                                    "Trip number is a placeholder (UNKNOWN / FOLGT / 0)"),
    "TS_TO_MISSING": ("error", "/shipmentStatus/transportInstructionNumber/referenceNumber",
                       "Reference the TO number from the supplier's VDA4933 T1.",
                       "Tracking doesn't say which booking the truck carries"),
    "TS_TO_UNKNOWN": ("info", "/shipmentStatus/transportInstructionNumber/referenceNumber",
                      "Check for typos / use the documentIdentifier of the 4933 T1 exactly.",
                      "Tracking names a booking Audi never received"),
    "TS_SHIPMENTNO_PLACEHOLDER": ("warning", "/shipmentStatus/shipmentNumberAssignedByShipFrom/referenceNumber",
                                   "Send the supplier's delivery note number.",
                                   "Tracking doesn't say which delivery notes are on the truck"),
    "TS_TIMESLOT_MISSING": ("error", "/shipmentStatus/accessNumAtDropOff/referenceNumber",
                             "Send the 15-digit timeslot-booking ID.",
                             "No gate time-slot number sent"),
    "TS_TIMESLOT_FORMAT": ("error", "/shipmentStatus/accessNumAtDropOff/referenceNumber",
                           "Send exactly the 15-digit ID from the timeslot booking.",
                           "Gate time-slot number is not 15 digits"),
    "TS_PLATE_INVALID": ("warning", "/transportInformation/transportMeansIdentifier/identifier",
                          "Send the tractor/trailer licence plate as on the vehicle.",
                          "Licence plate missing or not a real plate"),
    "TS_GEO_INVALID": ("warning", "/statusMessage/statusPosition/geocoordinates",
                        "Send 'lat,lon' in decimal degrees.",
                        "GPS position missing or invalid"),
    "ASN_TO_MISSING": ("error", "/references/rff_AAO_transportOrderNumber/value",
                        "Fill RFF+AAO with the TO number of the VDA4933 T1.",
                        "Delivery note doesn't say which transport booking it belongs to"),
    "ASN_TO_IMPLAUSIBLE": ("error", "/references/rff_AAO_transportOrderNumber/value",
                           "Fill RFF+AAO with the TO number, not the plant or another reference.",
                           "Delivery note has a wrong booking number (e.g. the plant code)"),
    "ASN_TO_UNVERIFIED": ("info", "/references/rff_AAO_transportOrderNumber/value",
                          "Nothing to fix if the number is the real transport order number.",
                          "Booking number can't be checked (not in our data)"),
    "ASN_SHIPMENTNO_MISSING": ("error", "/references/rff_CRN_shipmentNumber/value",
                                "Fill RFF+CRN with the delivery note number.",
                                "Delivery note has no delivery note number"),
    "ASN_NO_ITEMS": ("error", "/cps_groups[]/lin_articles[]",
                     "Send LIN segments with part number and quantity.",
                     "Delivery note lists no parts"),
    "ASN_QTY_INVALID": ("error", "/cps_groups[]/lin_articles[]/qty_12_despatchedQuantity/value",
                         "Send QTY+12 with the positive despatched quantity.",
                         "A part amount on the delivery note is missing or zero"),
    "ASN_DATE_INVALID": ("error", "/header/dtm_11_despatchDate",
                         "Send the date in the format declared in DTM qualifier.",
                         "Despatch date is in the wrong format"),
    "ASN_DATE_ORDER": ("warning", "/header/dtm_132_estimatedArrival",
                       "Arrival date must be on/after the despatch date.",
                       "Arrival date is before the despatch date"),
    "ASN_DUNS_FORMAT": ("warning", "/parties/SF/duns",
                         "Use the 9-digit DUNS.",
                         "Company ID (DUNS) is not a valid 9-digit number"),
    "ASN_ENCODING": ("warning", "/parties/* (names, addresses)",
                      "Encode in UTF-8 / declare the correct UNB character set.",
                      "A special character (ä, ö, ü, ß) arrives broken"),
}

TYPE_LABELS = {
    "4933": "VDA 4933 T1 - transport order (the pick-up booking)",
    "4945": "VDA 4945 - truck status (GPS, plate, gate timeslot)",
    "4987": "VDA 4987 - delivery note (what is on the truck)",
}


def _f(rule, value=""):
    sev, field, fix, problem = RULES[rule]
    return {"rule_id": rule, "severity": sev, "field": field, "fix": fix,
            "problem": problem, "value": s(value)[:80]}


def _adder(out, seen):
    def add(rule, value=""):
        if rule not in seen:
            seen.add(rule)
            out.append(_f(rule, value))
    return add


# ---------------------------------------------------------------- per-message checks
def _check_4933(d, q, T):
    out, seen = [], set()
    add = _adder(out, seen)
    a = g(d, "VDA4933T1", "advancedShippingNotes", "advancedShippingNote") or {}
    if is_placeholder(s(g(a, "beginningOfMessage", "documentIdentifier"))):
        add("T1_TO_MISSING")
    raw_groups = g(a, "listOfHandlingUnitGroup", "handlingUnitGroupWithParts")
    parts = []
    for grp in aslist(raw_groups):
        art = (grp or {}).get("despatchedArticle") or {}
        parts.append((s(art.get("partNumber")), s(g(art, "despatchedQuantity", "value"))))
    if not any(pn for pn, _ in parts):
        add("T1_NO_PARTS")
    for _, qv in parts:
        qty = parse_qty(qv)
        if qv and (qty is None or qty <= 0):
            add("T1_QTY_INVALID", qv)
    if isinstance(raw_groups, dict):
        add("T1_SINGLE_AS_OBJECT")
    duns = s(g(a, "shipFrom", "duns"))
    if duns and not DUNS_RE.fullmatch(duns):
        add("T1_DUNS_FORMAT", duns)
    rs = iso_date(s(g(a, "requestedShipmentDateAndTime", "date")))
    ea = iso_date(s(g(a, "estimatedArrivalDateAndTime", "date")))
    if rs and ea and ea < rs:
        add("T1_DATE_ORDER")
    if s(g(a, "estimatedArrivalDateAndTime", "time")) == "00:00:00":
        add("T1_ETA_PLACEHOLDER")
    if "\ufffd" in json.dumps(a, ensure_ascii=False):
        add("T1_ENCODING")
    return out


def _check_4945(d, q, T):
    out, seen = [], set()
    add = _adder(out, seen)
    for sm in aslist(g(d, "IFTSTA", "statusMessages", "statusMessage")):
        if not isinstance(sm, dict):
            continue
        tn = s(g(sm, "transportNumber", "referenceNumber"))
        if is_placeholder(tn):
            add("TS_TRANSPORTNO_PLACEHOLDER", tn)
        if not valid_geo(s(g(sm, "statusPosition", "geocoordinates"))):
            add("TS_GEO_INVALID", s(g(sm, "statusPosition", "geocoordinates")) or "(not sent)")
        tis = g(sm, "transportInformationAndStatus") or {}
        plate = s(g(tis, "transportInformation", "transportmeansIdentifier", "identifier") or
                  g(tis, "transportInformation", "transportMeansIdentifier", "identifier"))
        if not plausible_plate(plate):
            add("TS_PLATE_INVALID", plate or "(not sent)")
        for ss in aslist(g(sm, "listOfShipmentStatus", "shipmentStatus")) or [{}]:
            if not isinstance(ss, dict):
                continue
            to = s(g(ss, "transportInstructionNumber", "referenceNumber"))
            if is_placeholder(to):
                add("TS_TO_MISSING")
            elif _to_exists(q, T, to) is False:
                add("TS_TO_UNKNOWN", to)
            sn = s(g(ss, "shipmentNumberAssignedByShipFrom", "referenceNumber"))
            if is_placeholder(sn):
                add("TS_SHIPMENTNO_PLACEHOLDER", sn)
            ts = s(g(ss, "accessNumAtDropOff", "referenceNumber"))
            if is_placeholder(ts):
                add("TS_TIMESLOT_MISSING")
            elif not TIMESLOT_RE.fullmatch(ts):
                add("TS_TIMESLOT_FORMAT", ts)
    return out


def _check_4987(d, q, T):
    out, seen = [], set()
    add = _adder(out, seen)
    parties = d.get("parties") or {}
    hdr = d.get("header") or {}
    refs = d.get("references") or {}
    to = s(g(refs, "rff_AAO_transportOrderNumber", "value"))
    sn = s(g(refs, "rff_CRN_shipmentNumber", "value"))
    plant = s(g(parties, "ST", "id"))
    if is_placeholder(to):
        add("ASN_TO_MISSING")
    elif to and to in (plant, sn):
        add("ASN_TO_IMPLAUSIBLE", to)
    elif to and _to_exists(q, T, to) is False:
        add("ASN_TO_UNVERIFIED", to)
    if is_placeholder(sn):
        add("ASN_SHIPMENTNO_MISSING")
    items = []
    for grp in aslist(d.get("cps_groups")):
        if isinstance(grp, dict):
            items += [art for art in aslist(grp.get("lin_articles")) if isinstance(art, dict)]
    if not items:
        add("ASN_NO_ITEMS")
    for art in items:
        qv = s(g(art, "qty_12_despatchedQuantity", "value"))
        qty = parse_qty(qv)
        if qv and (qty is None or qty <= 0):
            add("ASN_QTY_INVALID", qv)

    def dt(key):
        v = hdr.get(key) or {}
        return s(v.get("value")), s(v.get("format"))

    desp, desp_f = dt("dtm_11_despatchDate")
    arr, arr_f = dt("dtm_132_estimatedArrival")
    d1, a1 = edi_date(desp, desp_f), edi_date(arr, arr_f)
    if desp and d1 is None:
        add("ASN_DATE_INVALID", desp)
    if d1 and a1 and a1 < d1:
        add("ASN_DATE_ORDER")
    duns = s(g(parties, "SF", "duns"))
    if duns and not DUNS_RE.fullmatch(duns):
        add("ASN_DUNS_FORMAT", duns)
    if "\ufffd" in json.dumps(parties, ensure_ascii=False):
        add("ASN_ENCODING")
    return out


# ---------------------------------------------------------------- entry point
def check(d, q=None, T=None):
    """Check one parsed JSON message. Returns (label, findings) - findings are
    dicts with rule_id / severity / field / fix / problem / value."""
    if g(d, "VDA4933T1", "advancedShippingNotes", "advancedShippingNote"):
        return TYPE_LABELS["4933"], _check_4933(d, q, T)
    if aslist(g(d, "IFTSTA", "statusMessages", "statusMessage")):
        return TYPE_LABELS["4945"], _check_4945(d, q, T)
    if d.get("parties") or d.get("header") or d.get("cps_groups"):
        return TYPE_LABELS["4987"], _check_4987(d, q, T)
    return "Unknown message type", [{
        "rule_id": "UNKNOWN", "severity": "error", "field": "(whole message)",
        "fix": "Send a VDA 4933 T1, VDA 4945 or VDA 4987 (DESADV) message as JSON - this file matches none of them.",
        "problem": "This JSON is not a VDA message Audi can read", "value": "",
    }]
