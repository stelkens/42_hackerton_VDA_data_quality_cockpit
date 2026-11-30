"""Generates cockpit_data.duckdb - a small, fully self-contained demo dataset for the
VDA Data Quality Cockpit, so the app can run locally (via local_db.py) without any
Databricks access.

Design goals:
- 30 suppliers and 20 carriers in four quality tiers (perfect ... very flawed)
- dates in June 2026, with a cluster of trucks arriving on 17 June whose problems
  are visible at the demo cutoff "16 June 2026, 08:00" (urgency panel)
- every cockpit feature has data: fix suggestions + past decisions, manual
  corrections, contacted firms, trends, search, a totally clean firm (the app then
  skips empty sections), info-only firms
- the 28 VDA rules are the real catalogue texts; field values mirror the formats
  of the original anonymised dataset (June 2026)

Run:  python make_dummy_data.py   ->  cockpit_data.duckdb next to this file
"""
import json
import os
import random

import duckdb
import pandas as pd

random.seed(42)

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "cockpit_data.duckdb")

# ----------------------------------------------------------------------------
# the real rule catalogue (28 rules, unchanged texts)
# ----------------------------------------------------------------------------
_RULES_JSON = r'''[
 {"rule_id": "ASN_CONVERSION_FAILED", "msg_type": "VDA4987", "severity": "error", "category": "completeness", "field_path": "(whole message)", "problem": "Message could not be converted at all: 'Norm nicht erkannt' (standard not recognised).", "fix": "Send a VDA4987 / DESADV message conforming to the VW/Audi guideline (check UNH association code).", "plain_title": "Message could not be read at all", "who_fixes": "your IT / EDI team", "impact": "Audi receives nothing usable."},
 {"rule_id": "ASN_DATE_INVALID", "msg_type": "VDA4987", "severity": "error", "category": "format", "field_path": "/header/dtm_11_despatchDate", "problem": "Despatch date does not match its declared format (102=CCYYMMDD, 203=CCYYMMDDHHMM).", "fix": "Send the date in the format declared in DTM qualifier.", "plain_title": "Despatch date is in the wrong format", "who_fixes": "your IT / EDI team", "impact": "The delivery can't be placed in time."},
 {"rule_id": "ASN_DATE_ORDER", "msg_type": "VDA4987", "severity": "warning", "category": "format", "field_path": "/header/dtm_132_estimatedArrival", "problem": "Estimated arrival is before despatch.", "fix": "Arrival date must be on/after the despatch date.", "plain_title": "Arrival date is before the despatch date", "who_fixes": "your IT / EDI team", "impact": "The plan for the truck is impossible."},
 {"rule_id": "ASN_DUNS_FORMAT", "msg_type": "VDA4987", "severity": "warning", "category": "format", "field_path": "/parties/SF/duns", "problem": "Ship-from DUNS is not a 9-digit number.", "fix": "Use the 9-digit DUNS.", "plain_title": "Company ID (DUNS) is not a valid 9-digit number", "who_fixes": "your IT / EDI team", "impact": "Your messages may not be assigned to you."},
 {"rule_id": "ASN_ENCODING", "msg_type": "VDA4987", "severity": "warning", "category": "format", "field_path": "/parties/*/name1", "problem": "Broken character encoding in party names / addresses.", "fix": "Encode in UTF-8 / declare the correct UNB character set.", "plain_title": "Special characters (ä, ö, ü) arrive broken", "who_fixes": "your IT / EDI team", "impact": "Names and addresses become unreadable."},
 {"rule_id": "ASN_NO_ITEMS", "msg_type": "VDA4987", "severity": "error", "category": "completeness", "field_path": "/cps_groups[]/lin_articles[]", "problem": "Despatch advice contains no articles.", "fix": "Send LIN segments with part number and quantity.", "plain_title": "Delivery note lists no parts", "who_fixes": "your IT / EDI team", "impact": "Audi doesn't know what is on the truck."},
 {"rule_id": "ASN_NO_STATUS", "msg_type": "VDA4987", "severity": "warning", "category": "matching", "field_path": "-> VDA4945 shipmentNumberAssignedByShipFrom", "problem": "No transport status (4945) contains this delivery note number - fallback matching impossible.", "fix": "Carrier should send the supplier's delivery note number in VDA4945.", "plain_title": "No truck tracking mentions this delivery note", "who_fixes": "your carrier", "impact": "The backup way of matching fails too (filling in the booking number solves it)."},
 {"rule_id": "ASN_QTY_INVALID", "msg_type": "VDA4987", "severity": "error", "category": "completeness", "field_path": "/cps_groups[]/lin_articles[]/qty_12_despatchedQuantity/value", "problem": "Article quantity missing, zero or not numeric.", "fix": "Send QTY+12 with the positive despatched quantity.", "plain_title": "A part amount on the delivery note is missing or zero", "who_fixes": "your IT / EDI team", "impact": "Audi doesn't know how much arrives."},
 {"rule_id": "ASN_SHIPMENTNO_MISSING", "msg_type": "VDA4987", "severity": "error", "category": "matching", "field_path": "/references/rff_CRN_shipmentNumber/value", "problem": "No shipment / delivery note number.", "fix": "Fill RFF+CRN with the delivery note number.", "plain_title": "Delivery note has no delivery note number", "who_fixes": "your IT / EDI team", "impact": "Audi can't tell which truck carries these parts, so the truck is checked by hand at the gate."},
 {"rule_id": "ASN_TO_IMPLAUSIBLE", "msg_type": "VDA4987", "severity": "error", "category": "matching", "field_path": "/references/rff_AAO_transportOrderNumber/value", "problem": "TO number is implausible (equals plant code / unknown in 4933 and 4945).", "fix": "Fill RFF+AAO with the TO number, not the plant or another reference.", "plain_title": "Delivery note has a wrong booking number (e.g. the plant code)", "who_fixes": "your IT / EDI team", "impact": "Audi can't tell which truck carries these parts, so the truck is checked by hand at the gate."},
 {"rule_id": "ASN_TO_MISSING", "msg_type": "VDA4987", "severity": "error", "category": "matching", "field_path": "/references/rff_AAO_transportOrderNumber/value", "problem": "Despatch advice has no transport order number - matching step 2 impossible, no complete DiTA.", "fix": "Fill RFF+AAO with the TO number of the VDA4933 T1.", "plain_title": "Delivery note doesn't say which transport booking it belongs to", "who_fixes": "your IT / EDI team", "impact": "Audi can't tell which truck carries these parts, so the truck is checked by hand at the gate."},
 {"rule_id": "T1_DATE_ORDER", "msg_type": "VDA4933 T1", "severity": "error", "category": "format", "field_path": "/estimatedArrivalDateAndTime/date", "problem": "Estimated arrival is before the requested pick-up date.", "fix": "Check pick-up and arrival dates; arrival must be after pick-up.", "plain_title": "Arrival date is before the pick-up date", "who_fixes": "your IT / EDI team", "impact": "The plan for the truck is impossible."},
 {"rule_id": "T1_DUNS_FORMAT", "msg_type": "VDA4933 T1", "severity": "warning", "category": "format", "field_path": "/shipFrom/duns", "problem": "Supplier DUNS is not a 9-digit number.", "fix": "Use the 9-digit DUNS of the ship-from location.", "plain_title": "Your company ID (DUNS) is not a valid 9-digit number", "who_fixes": "your IT / EDI team", "impact": "Your messages may not be assigned to you."},
 {"rule_id": "T1_ENCODING", "msg_type": "VDA4933 T1", "severity": "warning", "category": "format", "field_path": "(text fields)", "problem": "Broken character encoding (umlauts replaced by \ufffd).", "fix": "Encode the message in UTF-8 (or declare the EDIFACT character set correctly).", "plain_title": "Special characters (ä, ö, ü) arrive broken", "who_fixes": "your IT / EDI team", "impact": "Names and addresses become unreadable."},
 {"rule_id": "T1_ETA_PLACEHOLDER", "msg_type": "VDA4933 T1", "severity": "info", "category": "format", "field_path": "/estimatedArrivalDateAndTime/time", "problem": "Arrival time is always 00:00:00 - looks like a default, not a planned time.", "fix": "Send the planned arrival time (or the time window) instead of midnight.", "plain_title": "Arrival time is always 00:00 (a default, not a plan)", "who_fixes": "your IT / EDI team", "impact": "Audi can't plan the unloading slot."},
 {"rule_id": "T1_NO_PARTS", "msg_type": "VDA4933 T1", "severity": "error", "category": "completeness", "field_path": "/listOfHandlingUnitGroup/handlingUnitGroupWithParts[]/despatchedArticle/partNumber", "problem": "No part numbers - the TO cannot be compared with the despatch advice (4987).", "fix": "List every despatched article with its part number.", "plain_title": "Your transport booking doesn't list the parts", "who_fixes": "your IT / EDI team", "impact": "The booking can't be compared with the delivery note."},
 {"rule_id": "T1_NO_STATUS", "msg_type": "VDA4933 T1", "severity": "warning", "category": "matching", "field_path": "-> VDA4945 transportInstructionNumber", "problem": "No transport status (4945) references this TO - the truck cannot be tracked or matched.", "fix": "Carrier must reference this TO number in VDA4945 transportInstructionNumber.", "plain_title": "No truck tracking mentions this booking", "who_fixes": "your carrier", "impact": "Audi can't tell which truck carries these parts, so the truck is checked by hand at the gate."},
 {"rule_id": "T1_QTY_INVALID", "msg_type": "VDA4933 T1", "severity": "error", "category": "completeness", "field_path": "/.../despatchedArticle/despatchedQuantity/value", "problem": "Quantity is missing, zero or not numeric.", "fix": "Send the positive despatched quantity per article.", "plain_title": "A part amount in your booking is missing or zero", "who_fixes": "your IT / EDI team", "impact": "Audi can't plan what arrives."},
 {"rule_id": "T1_SINGLE_AS_OBJECT", "msg_type": "VDA4933 T1", "severity": "info", "category": "format", "field_path": "/listOfHandlingUnitGroup/handlingUnitGroupWithParts", "problem": "Repeating group sent as a single object instead of a list - parsers expecting a list break.", "fix": "Always send handlingUnitGroupWithParts as an array, even with one element.", "plain_title": "Parts list sent in a non-standard technical form", "who_fixes": "your IT / EDI team", "impact": "Some systems can't read it."},
 {"rule_id": "T1_TO_MISSING", "msg_type": "VDA4933 T1", "severity": "error", "category": "completeness", "field_path": "/beginningOfMessage/documentIdentifier", "problem": "Transport order has no TO number - nothing can be matched to it.", "fix": "Send the transport order number in beginningOfMessage/documentIdentifier.", "plain_title": "Your transport booking has no booking number", "who_fixes": "your IT / EDI team", "impact": "Audi can't tell which truck carries these parts, so the truck is checked by hand at the gate."},
 {"rule_id": "TS_GEO_INVALID", "msg_type": "VDA4945", "severity": "warning", "category": "completeness", "field_path": "/statusMessage/statusPosition/geocoordinates", "problem": "GPS position missing or invalid.", "fix": "Send 'lat,lon' in decimal degrees.", "plain_title": "GPS position missing or invalid", "who_fixes": "your transport system (TMS)", "impact": "Audi can't see where the truck is."},
 {"rule_id": "TS_PLATE_INVALID", "msg_type": "VDA4945", "severity": "warning", "category": "completeness", "field_path": "/transportInformation/transportMeansIdentifier/identifier", "problem": "License plate missing or not a plate (e.g. a hash / technical id).", "fix": "Send the tractor/trailer license plate as on the vehicle.", "plain_title": "Licence plate missing or not a real plate", "who_fixes": "your transport system (TMS)", "impact": "The gate can't recognise the truck."},
 {"rule_id": "TS_SHIPMENTNO_PLACEHOLDER", "msg_type": "VDA4945", "severity": "warning", "category": "matching", "field_path": "/shipmentStatus/shipmentNumberAssignedByShipFrom/referenceNumber", "problem": "Delivery note / shipment number is '0' or empty - fallback matching (step 3) impossible.", "fix": "Send the supplier's delivery note number.", "plain_title": "Tracking doesn't say which delivery notes are on the truck", "who_fixes": "your transport system (TMS)", "impact": "The backup way of matching the truck fails."},
 {"rule_id": "TS_TIMESLOT_FORMAT", "msg_type": "VDA4945", "severity": "error", "category": "format", "field_path": "/shipmentStatus/accessNumAtDropOff/referenceNumber", "problem": "Timeslot-booking ID is not 15 digits.", "fix": "Send exactly the 15-digit ID from the timeslot booking.", "plain_title": "Gate time-slot number is not 15 digits", "who_fixes": "your transport system (TMS)", "impact": "The gate system can't find the slot."},
 {"rule_id": "TS_TIMESLOT_MISSING", "msg_type": "VDA4945", "severity": "error", "category": "completeness", "field_path": "/shipmentStatus/accessNumAtDropOff/referenceNumber", "problem": "No timeslot-booking ID - no direct entry at the plant gate.", "fix": "Send the 15-digit timeslot-booking ID.", "plain_title": "No gate time-slot number sent", "who_fixes": "your transport system (TMS)", "impact": "Without a slot the truck can't drive straight in."},
 {"rule_id": "TS_TO_MISSING", "msg_type": "VDA4945", "severity": "error", "category": "matching", "field_path": "/shipmentStatus/transportInstructionNumber/referenceNumber", "problem": "No transport order number - matching step 1 (4933 T1 <-> 4945) is impossible.", "fix": "Reference the TO number from the supplier's VDA4933 T1.", "plain_title": "Tracking doesn't say which booking the truck carries", "who_fixes": "your transport system (TMS)", "impact": "Audi can't tell which truck carries these parts, so the truck is checked by hand at the gate."},
 {"rule_id": "TS_TO_UNKNOWN", "msg_type": "VDA4945", "severity": "info", "category": "matching", "field_path": "/shipmentStatus/transportInstructionNumber/referenceNumber", "problem": "TO number does not exist in any received VDA4933 T1 (same plant).", "fix": "Check for typos / use the documentIdentifier of the 4933 T1 exactly.", "plain_title": "Tracking names a booking Audi never received", "who_fixes": "the supplier", "impact": "The truck can't be matched to an order."},
 {"rule_id": "TS_TRANSPORTNO_PLACEHOLDER", "msg_type": "VDA4945", "severity": "error", "category": "matching", "field_path": "/statusMessage/transportNumber/referenceNumber", "problem": "Transport number is a placeholder (UNKNOWN / FOLGT / 0).", "fix": "Send the real transport / trip number as soon as it is known.", "plain_title": "Trip number is a placeholder (UNKNOWN / FOLGT / 0)", "who_fixes": "your transport system (TMS)", "impact": "The trip can't be identified."}
]'''
RULES = json.loads(_RULES_JSON)
RULE = {r["rule_id"]: r for r in RULES}

# ----------------------------------------------------------------------------
# firms
# ----------------------------------------------------------------------------
_FIRST = ["Alpha", "Bavaria", "Corvus", "Delta", "Epsilon", "Fenix", "Gamma", "Hansa", "Indus", "Jutland",
          "Kappa", "Lindau", "Meridian", "Nordwind", "Orion", "Prime", "Quintus", "Rheinau", "Silvretta", "Taunus",
          "Ursa", "Vogtland", "Westermann", "Xanten", "Ybbs", "Zenit", "Alpina", "Bergamo", "Coburg", "Donau"]
_SECOND = ["Automotive", "Materialtechnik", "Systems", "Industrie", "Components", "Werkstoffe", "Technik", "Logistik"]
SUPPLIERS = []  # (code, name, tier)  tier: 0 perfect, 1 best, 2 good, 3 mid, 4 bad
for i in range(30):
    code = str(1500000 + i * 3700)
    name = f"{_FIRST[i]} {_SECOND[i % len(_SECOND)]} {1000 + (i * 37) % 9000:04d} GmbH"
    tier = 0 if i == 0 else (1 if i <= 2 else (2 if i <= 9 else (3 if i <= 21 else 4)))
    SUPPLIERS.append((code, name, tier))

CARRIERS = []  # (code, name, display, tier)  tier: 0 clean, 1 ok, 2 bad
for i in range(20):
    num = 1000 + i * 373
    CARRIERS.append((str(25000000 + i * 5500), f"Fiktiver Lieferant {num} GmbH", f"Carrier {num}",
                     0 if i <= 1 else (1 if i <= 10 else 2)))

PARTS = [f"3000{1000 + i:06d}" for i in range(60)]
CITY = ["IN", "M", "A", "W", "B", "N", "S", "K", "HH", "F"]


def _hex(n):
    return "".join(random.choice("0123456789abcdef") for _ in range(n))


def _plate():
    return f"{random.choice(CITY)}-{random.randint(10, 99)} {random.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}{random.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}{random.randint(10, 99)}"


def _d(day):  # a June-2026 date string
    return f"2026-06-{day:02d}"


# ----------------------------------------------------------------------------
# generation
# ----------------------------------------------------------------------------
def build(path=DB_PATH):
    findings, msg4933, msg4987, msg4945 = [], [], [], []
    items33, items87, sugg, suggc = [], [], [], []
    to_seq, wf_seq, note_seq, asn_seq, doc_seq = 9000000, 2700000, 50000000, 78000000, 0

    def finding(rule, mtype, key, mdate, sup, car, resp, value, source):
        r = RULE[rule]
        findings.append(dict(rule_id=rule, msg_type=mtype, message_key=str(key), msg_date=mdate,
                             category=r["category"], supplier_code=str(sup) if sup else None,
                             carrier_code=str(car) if car else None, responsible=resp,
                             severity=r["severity"], value=value, source=source))

    bookings = {}   # to_number -> booking dict
    notes_by_to = {}  # to_number -> note dict (the 4987 belonging to a booking)
    notes = []
    statuses = []

    for sup_code, sup_name, tier in SUPPLIERS:
        sup_duns = f"31{random.randint(1000000, 9999999)}"
        n_book = {0: 40, 1: 45, 2: 34, 3: 40, 4: 44}[tier] + random.randint(-4, 4)
        sup_bookings = []
        for b in range(n_book):
            to_seq += 1
            to_no = f"19{to_seq:07d}"
            wf_seq += 1
            urgent = tier >= 3 and random.random() < 0.30 or (tier in (1, 2) and random.random() < 0.10)
            desp_day = random.randint(2, 16 if urgent else 27)
            arr_day = 17 if urgent else min(30, desp_day + random.randint(1, 3))
            parts = random.sample(PARTS, random.randint(1, 5))
            car_code, car_name, car_disp, car_tier = CARRIERS[(int(sup_code) + b) % len(CARRIERS)]
            if tier >= 3:
                car_code, car_name, car_disp, car_tier = CARRIERS[10 + (b % 10)]  # flawed carriers
            src = f"I_33_demo_VDA_Export.zip:VDA4933/{to_no}_{_hex(8)}_VDA4933.json"
            bk = dict(to_no=to_no, sup=sup_code, sup_name=sup_name, sup_duns=sup_duns, car=car_code,
                      car_name=car_name, car_duns=f"32{random.randint(1000000, 9999999)}",
                      desp=_d(desp_day), arr=_d(arr_day), urgent=urgent, parts=parts, src=src,
                      eta_time="00:00:00" if tier >= 1 else f"{random.randint(6, 16):02d}:30:00")
            msg4933.append(dict(source=src, workflow_id=f"{wf_seq:013d}.{b % 9 + 1}", to_number=to_no,
                                app_reference=to_no, supplier_code=sup_code, supplier_duns=sup_duns,
                                supplier_name=sup_name, plant_code="21", unloading_point="TOI-21-04",
                                carrier_code=car_code, carrier_duns=bk["car_duns"], carrier_name=car_name,
                                despatch_advice_date=bk["desp"], requested_shipment_date=bk["desp"],
                                requested_shipment_time=f"{random.randint(5, 15):02d}:00:00",
                                estimated_arrival_date=bk["arr"], estimated_arrival_time=bk["eta_time"],
                                plate_at_pickup=_plate(), n_positions=len(parts), part_numbers=";".join(parts)))
            for p in parts:
                items33.append(dict(to_number=to_no, part_number=p, quantity=str(random.randint(20, 900))))
            bookings[to_no] = bk
            sup_bookings.append(bk)
            # ---- findings on the booking (T1 rules)
            if tier >= 1 and bk["eta_time"] == "00:00:00":
                finding("T1_ETA_PLACEHOLDER", "4933", to_no, bk["desp"], sup_code, car_code, "supplier", "00:00:00", src)
            if tier >= 1 and random.random() < 0.5:
                finding("T1_SINGLE_AS_OBJECT", "4933", to_no, bk["desp"], sup_code, car_code, "supplier", None, src)
            if tier >= 2 and random.random() < 0.06:
                finding("T1_ENCODING", "4933", to_no, bk["desp"], sup_code, car_code, "supplier",
                        f"M\ufffdrkische {sup_name.split()[0]}\ufffd", src)

        # ---- delivery notes (4987)
        n_notes = {0: 0, 1: 6, 2: 14, 3: 26, 4: 34}[tier] + random.randint(-3, 3)
        for n in range(n_notes):
            bk = sup_bookings[n % len(sup_bookings)]
            note_seq += 1
            asn_seq += 1
            note_no = str(note_seq)
            miss_to = tier >= 3 and random.random() < 0.55 or (tier == 2 and random.random() < 0.12)
            implausible = not miss_to and tier >= 3 and random.random() < 0.15
            to_val = None if miss_to else ("21" if implausible else bk["to_no"])
            bad_order = tier >= 3 and random.random() < 0.10
            despatch = bk["desp"]
            arrival = _d(max(1, int(despatch[-2:]) - random.randint(1, 2))) if bad_order else \
                _d(min(30, int(despatch[-2:]) + random.randint(1, 4)))
            nsrc = f"IX_87_demo_VDA_Export.zip:VDA4987/{note_no}_VDA4987.json"
            note = dict(note_no=note_no, asn=str(asn_seq), to=to_val, bk=bk, desp=despatch,
                        arrival=arrival, src=nsrc, sup=sup_code, parts=bk["parts"])
            msg4987.append(dict(source=nsrc, source_file=f"DUC.CA2KEY.VDA4987_{n + 1}__VDA4987.json",
                                key_prefix="DUC.CA2KEY.VDA4987", asn_number=str(asn_seq), shipment_number=note_no,
                                to_number=to_val, supplier_code=sup_code, supplier_duns=sup_duns,
                                supplier_name=sup_name, plant_code="21", carrier_code=bk["car"],
                                carrier_duns=bk["car_duns"], carrier_name=bk["car_name"],
                                despatch_raw=despatch.replace("-", ""), despatch_format="102", despatch_date=despatch,
                                arrival_raw=arrival.replace("-", ""), arrival_format="102", arrival_date=arrival,
                                transport_mode="10", n_items=len(bk["parts"]),
                                part_numbers=";".join(bk["parts"])))
            for p in bk["parts"]:
                items87.append(dict(source=nsrc, part_number=p, quantity=str(random.randint(20, 900))))
            notes.append(note)
            notes_by_to[bk["to_no"]] = note
            if miss_to:
                finding("ASN_TO_MISSING", "4987", note_no, despatch, sup_code, bk["car"], "supplier", None, nsrc)
                # the detective proposes the booking it really belongs to (for most of them)
                if random.random() < 0.72:
                    window = "same_day" if random.random() < 0.6 else "next_day"
                    conf, score = ("high", 0.8) if random.random() < 0.7 else ("medium", 0.5)
                    alt = None
                    if conf == "medium":
                        alt = f"{1900 + random.randint(100, 900)}{random.randint(1000, 9999)} ({len(bk['parts']) - 1}/{len(bk['parts'])} parts)"
                    sugg.append(dict(suggestion_id=_hex(12), date_window=window, supplier_code=sup_code,
                                     supplier_name=sup_name, message_key=note_no, asn_number=str(asn_seq),
                                     delivery_note=note_no, despatch_date=despatch, rule_id="ASN_TO_MISSING",
                                     field_path=RULE["ASN_TO_MISSING"]["field_path"], current_value=None,
                                     suggested_value=bk["to_no"], confidence=conf, confidence_score=score,
                                     parts_matched=len(bk["parts"]), parts_total=len(bk["parts"]),
                                     status_confirmed=None, n_candidates=1 if not alt else 2, alternatives=alt,
                                     reason=f"{len(bk['parts'])}/{len(bk['parts'])} parts of the delivery note are in "
                                            f"transport order {bk['to_no']}; {'same day' if window == 'same_day' else 'next day'}",
                                     source=nsrc))
            elif implausible:
                finding("ASN_TO_IMPLAUSIBLE", "4987", note_no, despatch, sup_code, bk["car"], "supplier", "21", nsrc)
            if bad_order:
                finding("ASN_DATE_ORDER", "4987", note_no, despatch, sup_code, bk["car"], "supplier", arrival, nsrc)
            if tier >= 3 and random.random() < 0.10:
                finding("ASN_ENCODING", "4987", note_no, despatch, sup_code, bk["car"], "supplier",
                        f"L\ufffdgertechnik {sup_name.split()[0]}\ufffd GmbH", nsrc)

    # ---- truck statuses (4945) per booking
    for bk in bookings.values():
        car_code, car_name, _, car_tier = next(c for c in CARRIERS if c[0] == bk["car"])
        n_stat = random.randint(1, 3)
        note = notes_by_to.get(bk["to_no"])
        for s in range(n_stat):
            doc_seq += 1
            doc_id = _hex(32)
            sidx = str(s)
            key = f"{doc_id}#{sidx}"
            geo_day = min(30, int(bk["desp"][-2:]) + s)
            flaw = car_tier == 2
            to_stat = bk["to_no"]
            if flaw and random.random() < 0.10:
                to_stat = f"19{random.randint(1000000, 9999999)}"  # unknown TO
            elif flaw and random.random() < 0.14:
                to_stat = None
            sn = note["note_no"] if (note and note["to"] == bk["to_no"] and random.random() > 0.5) else "0"
            if flaw and random.random() < 0.45:
                sn = random.choice(["0", "", "UNKNOWN"])
            ts = f"21{geo_day:02d}26{random.randint(10000000000, 99999999999)}"[:15]
            if flaw and random.random() < 0.30:
                ts = random.choice([None, "210026", "210026061100298123456"[:random.randint(8, 14)]])
            tn = _hex(16) if (not flaw or random.random() > 0.45) else random.choice(["UNKNOWN", "FOLGT", "0"])
            plate = _plate() if random.random() > (0.35 if flaw else 0.01) else (random.choice([None, _hex(20)]))
            geo = f"48.{random.randint(700, 899)}{random.randint(100, 999)},{random.randint(11, 12)}.{random.randint(300, 499)}{random.randint(100, 999)}"
            if flaw and random.random() < 0.15:
                geo = None
            gsrc = f"III_45_demo_VDA_Export.zip:VDA4945/{doc_id}_{_hex(8)}_VDA4945.json"
            msg4945.append(dict(source=gsrc, msg_index=str(doc_seq), document_id=doc_id, process="2",
                                carrier_code=car_code, carrier_duns=f"32{random.randint(1000000, 9999999)}",
                                carrier_name=car_name, sender_code=car_code, transport_number=tn, geo=geo,
                                geo_date=_d(geo_day), geo_time=f"{random.randint(0, 23):02d}:{random.randint(0, 59):02d}:00",
                                geo_tz="Europe/Berlin", plate=plate, plate_country="DE", shipment_index=sidx,
                                to_number=to_stat, shipment_number=sn, timeslot_id=ts, supplier_code=bk["sup"],
                                supplier_duns=None, plant_code="21", status_code=random.choice(["31", "39"]),
                                eta_date=bk["arr"]))
            st = dict(key=key, car=car_code, car_name=car_name, to=to_stat, bk=bk, sn=sn, geo_day=_d(geo_day),
                      src=gsrc, doc_id=doc_id, sidx=sidx)
            statuses.append(st)
            # findings on the status (TS rules, carrier responsible)
            if to_stat is None:
                finding("TS_TO_MISSING", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", None, gsrc)
            elif to_stat != bk["to_no"]:
                finding("TS_TO_UNKNOWN", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", to_stat, gsrc)
            if sn in ("0", "", "UNKNOWN"):
                finding("TS_SHIPMENTNO_PLACEHOLDER", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", sn or "0", gsrc)
                if random.random() < 0.5 and note:
                    suggc.append(dict(suggestion_id=key, message_key=key, carrier_code=car_code,
                                      carrier_name=car_name, rule_id="TS_SHIPMENTNO_PLACEHOLDER",
                                      field_path=RULE["TS_SHIPMENTNO_PLACEHOLDER"]["field_path"],
                                      geo_date=_d(geo_day), document_id=doc_id, shipment_index=sidx,
                                      to_number=to_stat or bk["to_no"], current_value=sn or "0",
                                      suggested_value=note["note_no"], n_candidates=1, alternatives="",
                                      confidence="high", source=gsrc,
                                      reason=f"Your own truck statuses for transport order {to_stat or bk['to_no']} name "
                                             f"delivery note {note['note_no']} - most likely the one this "
                                             "placeholder status belongs to."))
            if ts is None:
                finding("TS_TIMESLOT_MISSING", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", None, gsrc)
            elif len(ts) != 15:
                finding("TS_TIMESLOT_FORMAT", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", ts, gsrc)
            if tn in ("UNKNOWN", "FOLGT", "0"):
                finding("TS_TRANSPORTNO_PLACEHOLDER", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", tn, gsrc)
            if plate is None or (len(str(plate)) == 20 and str(plate).isalnum() and not str(plate)[:2].isalpha()):
                finding("TS_PLATE_INVALID", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", plate, gsrc)
            if geo is None:
                finding("TS_GEO_INVALID", "4945", key, _d(geo_day), bk["sup"], car_code, "carrier", None, gsrc)

    # T1_NO_STATUS / ASN_NO_STATUS: bookings + notes no status references (by any date)
    for bk in bookings.values():
        if bk["to_no"] not in {s["to"] for s in statuses} and random.random() < 0.9:
            finding("T1_NO_STATUS", "4933", bk["to_no"], bk["desp"], bk["sup"], bk["car"], "supplier", bk["to_no"], bk["src"])
    for note in notes:
        if not any(s["sn"] == note["note_no"] for s in statuses):
            finding("ASN_NO_STATUS", "4987", note["note_no"], note["desp"], note["sup"], note["bk"]["car"],
                    "supplier", note["note_no"], note["src"])

    # ---- decision logs (history from the demo team)
    fix_log, fix_log_carrier, fix_log_manual = [], [], []
    if sugg:
        for s, dec, new in [(sugg[0], "approved", sugg[0]["suggested_value"]), (sugg[1], "approved", sugg[1]["suggested_value"]),
                            (sugg[2], "rejected", None), (sugg[3], "undone", sugg[3]["suggested_value"])]:
            fix_log.append(dict(ts=pd.Timestamp(f"2026-06-{random.randint(17, 20)} {random.randint(9, 17)}:{random.randint(10, 59)}"),
                                user_email="demo.admin@example.com", supplier_code=s["supplier_code"],
                                message_key=s["message_key"], delivery_note=s["delivery_note"],
                                suggestion_id=s["suggestion_id"], date_window=s["date_window"],
                                field_path=s["field_path"], old_value=s["current_value"], new_value=new,
                                confidence=s["confidence"], decision=dec, source=s["source"]))
    if suggc:
        for s, dec, new in [(suggc[0], "approved", suggc[0]["suggested_value"]), (suggc[1], "rejected", None),
                            (suggc[2], "approved", suggc[2]["suggested_value"])]:
            fix_log_carrier.append(dict(ts=pd.Timestamp(f"2026-06-{random.randint(17, 20)} {random.randint(9, 17)}:{random.randint(10, 59)}"),
                                        user_email="demo.admin@example.com", carrier_code=s["carrier_code"],
                                        message_key=s["message_key"], suggestion_id=s["suggestion_id"],
                                        rule_id=s["rule_id"], field_path=s["field_path"], old_value=s["current_value"],
                                        new_value=new, confidence=s["confidence"], decision=dec, source=s["source"]))
    # manual corrections for rules without an automatic fix
    plate_st = next((s for s in statuses if s["to"]), None)
    geo_st = next((s for s in statuses if s["to"] != "x"), None)
    if plate_st:
        fix_log_manual.append(dict(ts=pd.Timestamp("2026-06-19 11:20"), user_email="demo.admin@example.com",
                                   role="carrier", company_code=plate_st["car"], rule_id="TS_PLATE_INVALID",
                                   msg_type="4945", message_key=plate_st["key"], ref_number=plate_st["doc_id"][:8],
                                   old_value="(hash)", new_value=_plate(), source=plate_st["src"]))
    bad_note = next((n for n in notes if n["to"] is None), None)
    if bad_note:
        fix_log_manual.append(dict(ts=pd.Timestamp("2026-06-18 16:05"), user_email="demo.admin@example.com",
                                   role="supplier", company_code=bad_note["sup"], rule_id="ASN_ENCODING",
                                   msg_type="4987", message_key=bad_note["note_no"], ref_number=bad_note["note_no"],
                                   old_value="L\ufffdgertechnik", new_value="Lägertechnik", source=bad_note["src"]))
    order_note = next((n for n in notes if int(n["arrival"][-2:]) < int(n["desp"][-2:])), None)
    if order_note:
        fix_log_manual.append(dict(ts=pd.Timestamp("2026-06-19 09:40"), user_email="demo.admin@example.com",
                                   role="supplier", company_code=order_note["sup"], rule_id="ASN_DATE_ORDER",
                                   msg_type="4987", message_key=order_note["note_no"], ref_number=order_note["note_no"],
                                   old_value=order_note["arrival"],
                                   new_value=_d(min(30, int(order_note["desp"][-2:]) + 2)), source=order_note["src"]))

    mail_log = []
    urgent_cars = sorted({s["car"] for s in statuses if s["to"] and s["bk"]["urgent"]})[:2]
    urgent_sups = sorted({bk["sup"] for bk in bookings.values() if bk["urgent"]})[:1]
    for code in urgent_cars + urgent_sups:
        nm = next((c[2] for c in CARRIERS if c[0] == code),
                  next((s_[1] for s_ in SUPPLIERS if s_[0] == code), code))
        mail_log.append(dict(ts=pd.Timestamp(f"2026-06-20 {random.randint(9, 17)}:{random.randint(10, 59)}"),
                             user_email="demo.admin@example.com", role="carrier" if code in urgent_cars else "supplier",
                             company_code=code, company_name=nm, n_items=random.randint(2, 5)))

    detective_quality = [dict(date_window="same_day", confidence="high", verifiable=282, correct=273, accuracy_pct=96.8),
                          dict(date_window="same_day", confidence="medium", verifiable=22, correct=11, accuracy_pct=50.0),
                          dict(date_window="next_day", confidence="high", verifiable=255, correct=255, accuracy_pct=100.0),
                          dict(date_window="next_day", confidence="medium", verifiable=52, correct=33, accuracy_pct=63.5)]

    mid_sup = next(s for s in SUPPLIERS if s[2] == 3)
    bad_car = next(c for c in CARRIERS if c[3] == 2)
    cockpit_users = [dict(user_email="demo.admin@example.com", role="admin", code="ALL", name="DQ Team"),
                     dict(user_email="demo.supplier@example.com", role="supplier", code=mid_sup[0], name=mid_sup[1]),
                     dict(user_email="demo.carrier@example.com", role="carrier", code=bad_car[0], name=bad_car[2])]

    # ---- scores, computed from the generated findings (like the real ingestion)
    def score_rows(df, code_col, role, extra):
        rows = []
        for code, disp, n33, n45, n87 in extra:
            # score only the firm's OWN faults (responsible), like the real pipeline —
            # findings on other firms' messages (e.g. 4945 truck statuses) don't count
            f = df[(df[code_col] == code) & (df["responsible"] == role)]
            n_msg = n33 + n45 + n87
            bad_msgs = (set(f.loc[f["severity"].isin(["error", "warning"]), "message_key"].astype(str))
                        if not f.empty else set())
            cats = {}
            for cat in ("matching", "completeness", "format"):
                cf = f[(f["category"] == cat) & (f["severity"].isin(["error", "warning"]))]
                # clamp at 0 like the real pipeline: findings can sit on more messages
                # (e.g. 4945 truck statuses referencing this supplier) than the firm sent
                cats[cat] = max(0.0, round(100 * (1 - (cf["message_key"].nunique() / n_msg)), 1)) if n_msg else 100.0
            q = round(0.4 * cats["matching"] + 0.3 * cats["completeness"] + 0.3 * cats["format"], 1)
            top = f.groupby("rule_id").size().sort_values(ascending=False).head(3)
            rows.append(dict(**{f"{code_col}": code}, name=disp, display_name=disp, n_4933=n33, n_4945=n45,
                             n_4987=n87, n_messages=n_msg, n_with_errors=len(bad_msgs), quality_score=q,
                             score_matching=cats["matching"], score_completeness=cats["completeness"],
                             score_format=cats["format"], error_free_pct=max(0.0, round(100 * (1 - len(bad_msgs) / n_msg), 1)) if n_msg else 100.0,
                             n_errors=int((f["severity"] == "error").sum()),
                             n_warnings=int((f["severity"] == "warning").sum()),
                             n_info=int((f["severity"] == "info").sum()),
                             top_issues=", ".join(f"{r}({n})" for r, n in top.items())))
        return rows

    fdf = pd.DataFrame(findings)
    sup_counts = {c: (len([1 for b in bookings.values() if b["sup"] == c]), 0,
                      len([1 for n_ in notes if n_["sup"] == c])) for c, _, _ in SUPPLIERS}
    car_counts = {c: len([1 for s in statuses if s["car"] == c]) for c, _, _, _ in CARRIERS}
    sup_rows = score_rows(fdf, "supplier_code", "supplier",
                          [(c, n, *sup_counts[c]) for c, n, _ in SUPPLIERS])
    car_rows = score_rows(fdf, "carrier_code", "carrier",
                          [(c, d, 0, car_counts[c], 0) for c, _, d, _ in CARRIERS])

    # ---- write everything into the DuckDB file
    con = duckdb.connect(path)
    con.execute("CREATE SCHEMA IF NOT EXISTS vda_dq")

    def put(name, rows):
        df = pd.DataFrame(rows)
        # all-None object columns would become DuckDB's "NULL" type; make them VARCHAR
        for c in df.columns[df.dtypes == object]:
            df[c] = df[c].astype("string")
        con.register("gen_df", df)
        con.execute(f"CREATE OR REPLACE TABLE vda_dq.{name} AS SELECT * FROM gen_df")
        con.unregister("gen_df")
        print(f"  {name:24s} {len(df):>6,} rows")

    print(f"building {path} ...")
    put("rules_c", RULES)
    put("findings_c", findings)
    put("msg_4933_c", msg4933)
    put("msg_4945_c", msg4945)
    put("msg_4987_c", msg4987)
    put("items_4933_c", items33)
    put("items_4987_c", items87)
    put("scores_supplier_c", sup_rows)
    put("scores_carrier_c", car_rows)
    put("detective_quality_c", detective_quality)
    put("fix_suggestions_c", sugg)
    put("fix_suggestions_carrier", suggc)
    put("fix_log_c", fix_log)
    put("fix_log_carrier", fix_log_carrier)
    put("fix_log_manual", fix_log_manual)
    put("mail_log", mail_log)
    put("cockpit_users", cockpit_users)
    put("guideline_docs", [dict(file_name="VDA4933_Guideline_demo.pdf",
                                content=b"(demo placeholder - real guideline PDF not redistributed)",
                                parsed=json.dumps({"demo": True})),
                           dict(file_name="VDA4945_Guideline_demo.pdf",
                                content=b"(demo placeholder)", parsed=json.dumps({"demo": True}))])
    con.close()
    print("done.")


if __name__ == "__main__":
    build()
