import re

import adsb


_AIRLINES = set(adsb.AIRLINES.values()) | set(
    "ABX ASH BHS CUB EDV ENY FLE GTI JIA MXY PDT POE ROU RPA SCX SKW SLI TAI TSC UCA VIV".split())
_BUSINESS = set("EJA EJM JRE JTL LXJ WUP".split())
_AIRLINERS = set((
    "A306 A310 A318 A319 A320 A321 A332 A333 A338 A339 A343 A346 A359 A35K A388 A19N A20N A21N "
    "AT42 AT43 AT45 AT46 AT72 AT73 AT75 AT76 BCS1 BCS3 B712 B732 B733 B734 B735 B736 B737 B738 B739 "
    "B37M B38M B39M B3XM B744 B748 B752 B753 B762 B763 B764 B772 B773 B77L B77W B788 B789 B78X "
    "CRJ1 CRJ2 CRJ7 CRJ9 CRJX DH8A DH8B DH8C DH8D E135 E145 E45X E170 E75S E75L E190 E195 E290 E295 "
    "MD11 MD82 MD83 MD88 MD90 SF34"
).split())
_GENERAL = set((
    "AA5 AC50 BE23 BE33 BE35 BE36 BE55 BE58 BE76 BE95 C140 C150 C152 C170 C172 C177 C180 C182 C185 C195 C206 "
    "C208 C210 C310 C340 C402 C414 C421 C425 C441 C72R C77R C82R C82S C82T DHC6 DA20 DA40 DA42 DA62 DV20 "
    "M20P M20T M600 M700 P06T P28A P28B P28R P28T P32R P46T PA18 PA23 PA24 PA28 PA30 PA31 PA32 PA34 "
    "PA22 PA25 PA38 PA44 PA46 PC12 P210 P32T RV4 RV6 RV7 RV8 RV9 RV10 RV12 RV14 S22T SR20 SR22 T206 T210 TBM7 TBM8 TBM9"
).split())
_JETS = set((
    "ASTR BE40 C25A C25B C25C C500 C510 C525 C550 C560 C56X C650 C680 C68A C700 C750 CL30 CL35 CL60 "
    "E35L E50P E545 E550 E55P F2TH F900 FA50 FA7X FA8X GA7C GALX GL5T GL7T GLEX GLF2 GLF4 GLF5 GLF6 H25B "
    "G200 G280 HDJT LJ31 LJ35 LJ40 LJ45 LJ55 LJ60 LJ75 PC24 PRM1 SF50"
).split())
_ROTOR = set("AS50 B06 B407 B505 EC35 H269 R22 R44 R66".split())
_PUBLIC = re.compile(
    r"\b(?:AIR ?FORCE|ARMY|NAVY|NAVAL|MILITARY|MARINE CORPS|NATIONAL GUARD|COAST GUARD|DEFEN[CS]E|"
    r"USAF|USN|USCG|NATO|NASA|NOAA|NATIONAL AERONAUTICS|CIVIL AIR PATROL|GOVERNMENT|MINISTRY|"
    r"POLICE|SHERIFFS?|PUBLIC SAFETY|STATE OF|CITY OF|CUSTOMS|BORDER PATROL|"
    r"(?:DEPARTMENT|DEPT) OF|WILDLIFE DEPARTMENT|LAW ENFORCEMENT|FIRE RESCUE|GUARDIA|POLICIA|FUERZA AEREA|EJERCITO|ARMADA)\b")
_SERVICE = re.compile(r"(?:RCH|REACH|RRR|CNV|NAVY|USAF|ARMY|USCG|SAM|SPAR|PAT|EVAC|NASA|NOAA|POLICE|CBP|CAP)[0-9]")
_AIRLINE_NAME = re.compile(r"\b(?:AIR ?LINES?|AIRWAYS|AIR CANADA|AIR FRANCE|LUFTHANSA|RYANAIR|EASYJET|JETBLUE)\b")
_CIVIL_NAME = re.compile(
    r"\b(?:FLYING CLUB|AERO CLUB|FLIGHT (?:SCHOOL|TRAINING|ACADEMY)|(?:AVIATION|AIRLINE) ACADEMY|"
    r"SCHOOL OF AERONAUTICS|AIR TAXI|CHARTERS?|NETJETS|FLEXJET|AIRSPRINT)\b")


def _registration(text):
    if re.fullmatch(r"N[1-9][0-9]{0,4}[A-HJ-NP-Z]{0,2}", text) and len(text) <= 6:
        return text
    if re.fullmatch(r"(?:C-?[FGI][A-Z]{3}|[DFGI]-?[A-Z]{4}|(?:XA|XB|VH|ZK|EC|HB|CC|PR|PS|PT)-?[A-Z]{3})", text):
        return text.replace("-", "")
    return ""


def _caution(row):
    if _PUBLIC.search(row.get("operator", "").upper()) or _SERVICE.match(row.get("flight", "")):
        return "The owner, operator or callsign suggests public service. The source has no military flag."
    if row.get("emitter") in ("A6", "B6") or row.get("model") in {
            "C17", "C130", "C30J", "C27J", "F5", "F15", "F16", "F18", "F35", "H60", "HAWK", "P8", "T38", "TEX2"}:
        return "The type or ADS-B category does not support a civilian label."
    return ""


def _civilian(row):
    model = row.get("model", "")
    category = row.get("emitter")
    flight = row.get("flight", "")
    owner = row.get("operator", "").upper()
    prefix = flight[:3] if re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9]{0,4}", flight) else ""
    if prefix in _AIRLINES and category in (None, "A0", "A2", "A3", "A4", "A5") and not row.get("rotorcraft"):
        if model in _AIRLINERS:
            return f"airline callsign {flight} and type {model}", "Airline flight"
        if category in ("A3", "A4", "A5") and model not in _GENERAL and model not in _ROTOR:
            return f"airline callsign {flight} and ADS-B category {category}", "Airline flight"
    tail = _registration(row.get("registration", "").upper())
    if not tail or not model:
        return "", ""
    flight_tail = _registration(flight)
    if flight_tail and flight_tail != tail:
        return "", ""
    if model in _ROTOR:
        if category not in (None, "A0", "A1", "A7"):
            return "", ""
    elif row.get("rotorcraft") or category == "A7":
        return "", ""
    if model in _AIRLINERS and _AIRLINE_NAME.search(owner):
        return f"the airline name, registration and type {model}", ""
    if model in _JETS and prefix in _BUSINESS:
        return f"business flight {flight}, registration and type {model}", ""
    if model in _GENERAL or model in _JETS or model in _ROTOR:
        if flight_tail == tail:
            return f"type {model} and a callsign that matches registration {tail}", ""
        if _CIVIL_NAME.search(owner):
            return f"the owner or operator name, registration and type {model}", ""
    return "", ""


def _unknown_reason(row):
    model = row.get("model")
    if not model:
        return "No aircraft type. The other details do not establish civilian use."
    registration = _registration(row.get("registration", "").upper())
    if not registration:
        return "The registration is missing or has an unrecognized format. Other evidence is insufficient."
    flight = _registration(row.get("flight", ""))
    if flight and flight != registration:
        return "The callsign looks like a different registration."
    if flight == registration:
        return f"The callsign matches the registration. Type {model} or its category needs more evidence."
    if not row.get("flight"):
        return "No callsign. The registration, type and owner details do not establish civilian use."
    return f"The callsign and owner details do not establish civilian use for type {model}."


def classify(row, military_source=None, caution=""):
    owner = row.get("operator", "").upper()
    if re.search(r"\b(GOVERNMENT OF|MINISTRY OF|DEPARTMENT OF PUBLIC SAFETY|POLICE DEPARTMENT|"
                 r"STATE POLICE|CUSTOMS AND BORDER PROTECTION|SHERIFF(?:'S|S)? OFFICE)\b", owner):
        row["government"] = True
    category = row.get("emitter")
    role = {"A1": "Light aircraft", "A7": "Rotorcraft", "B1": "Glider", "B6": "Uncrewed aircraft"}.get(category)
    if military_source:
        kind = "military"
        basis = military_source + " sets the military flag."
        if category:
            basis += f" ADS-B category {category}."
    else:
        basis = caution or _caution(row)
        evidence, use = ("", "") if basis else _civilian(row)
        if evidence:
            kind = "civilian"
            role = use or role
            basis = f"Civilian use inferred from {evidence}."
        else:
            kind = "unknown"
            basis = basis or _unknown_reason(row)
    model = " ".join(dict.fromkeys(filter(None, (row.get("model"), row.get("description")))))
    row.update(classification=kind, basis=basis, role=" - ".join(filter(None, (role, model))) or "unknown")


def merge_aircraft(row, other):
    caution = _caution(row) or _caution(other)
    for field in ("registration", "model", "flight"):
        left, right = row.get(field), other.get(field)
        if not left or not right or "unknown" in (left, right):
            continue
        if left.upper().replace("-", "") != right.upper().replace("-", ""):
            if field == "registration":
                row["registration_conflict"] = True
            caution = "The feeds report different aircraft details. The source has no military flag."
            break
    for field in ("description", "model", "operator", "registration", "rotorcraft", "emitter", "flight"):
        if row.get(field) in (None, "", "unknown") and other.get(field):
            row[field] = other[field]
    for report in (row, other):
        if report.get("classification") == "military":
            row.update(classification="military", basis=report["basis"], role=report["role"])
            return
    classify(row, caution=caution)
