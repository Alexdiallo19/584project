import pandas as pd
import numpy as np

VERSION = "capacitors_vr_clean_2026_06_08_A"


def _clean_cols(df):
    if df is None:
        return pd.DataFrame()
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _key(s):
    return str(s).strip().lower().replace(" ", "").replace("_", "")


def find_col(df, names):
    lookup = {_key(c): c for c in df.columns}
    for name in names:
        if _key(name) in lookup:
            return lookup[_key(name)]
    return None


def num(x):
    if x is None:
        return np.nan
    try:
        if pd.isna(x):
            return np.nan
    except Exception:
        pass
    s = str(x).strip()
    if s == "":
        return np.nan
    s = s.replace(",", "")
    for unit in ["kV", "KV", "kv", "V"]:
        s = s.replace(unit, "")
    try:
        return float(s.strip())
    except Exception:
        return np.nan


def voltage_kv(x):
    v = num(x)
    if pd.isna(v):
        return np.nan
    return v / 1000.0 if abs(v) > 1000 else v


def phase_set(x):
    if x is None:
        return set()
    try:
        if pd.isna(x):
            return set()
    except Exception:
        pass
    s = str(x).upper()
    for a, b in [("PHASES", ""), ("PHASE", ""), (" ", ""), (",", ""), (";", ""), ("-", ""), ("_", ""), ("1", "A"), ("2", "B"), ("3", "C")]:
        s = s.replace(a, b)
    return {ch for ch in s if ch in {"A", "B", "C"}}


def is_active(x):
    if x is None:
        return False
    try:
        if pd.isna(x):
            return False
    except Exception:
        pass
    if isinstance(x, bool):
        return x
    return str(x).strip().upper() in {"1", "TRUE", "T", "YES", "Y", "ON", "ACTIVE", "ENABLED", "CLOSED"}


def fixed_kvar(row):
    total = 0.0
    for c in ["FixedKvarPhase1", "FixedKvarPhase2", "FixedKvarPhase3"]:
        if c in row.index:
            v = num(row[c])
            if not pd.isna(v):
                total += v
    return total


def module_kvar_per_phase(row):
    total = 0.0
    for i in range(1, 10):
        kcol = f"Module{i}KvarPerPhase"
        acol = f"Module{i}Activated"
        if kcol not in row.index:
            continue
        v = num(row[kcol])
        if pd.isna(v):
            v = 0.0
        if acol in row.index:
            if is_active(row[acol]):
                total += v
        else:
            total += v
    return total


def issue_row(row, vr, issue, extra=None):
    out = row.copy()
    out["VR"] = vr
    out["Issue"] = issue
    if extra:
        for k, v in extra.items():
            out[k] = v
    return out


def empty_like(df, cols=("VR", "Issue")):
    all_cols = list(df.columns) if df is not None else []
    for c in cols:
        if c not in all_cols:
            all_cols.append(c)
    return pd.DataFrame(columns=all_cols)


def check_capacitors(capacitors, sections=None, voltage_tolerance_pct=0.1):
    print("\n========== CAPACITOR CLEAN CHECK ==========")
    print("CAPACITOR CLEAN VERSION:", VERSION)

    capacitors = _clean_cols(capacitors)
    sections = _clean_cols(sections)

    print("Capacitor row count:", len(capacitors))
    print("Capacitor columns:", list(capacitors.columns))

    if capacitors.empty:
        return {
            "debug_ratedkv_raw": pd.DataFrame(),
            "vr5_phase_mismatch": empty_like(capacitors),
            "vr6_ratedkv_zero": empty_like(capacitors),
            "vr6_voltage_mismatch": empty_like(capacitors),
            "vr7_kvar_stage_issues": empty_like(capacitors),
            "capacitor_issues": empty_like(capacitors),
        }

    rated_col = find_col(capacitors, ["RatedKv", "RatedKV", "Rated kV", "Rated_kV", "RatedKvLL", "RatedKVLL"])
    print("RatedKv column used:", rated_col)

    debug = pd.DataFrame()
    for c in ["SectionId", "DeviceNumber", "Name", "Description"]:
        if c in capacitors.columns:
            debug[c] = capacitors[c]
    if rated_col:
        debug["RatedKv_RAW"] = capacitors[rated_col]
        debug["RatedKv_RAW_TYPE"] = capacitors[rated_col].map(lambda x: type(x).__name__)
        debug["RatedKv_NUMERIC"] = capacitors[rated_col].map(num)
    else:
        debug["RatedKv_RAW"] = np.nan
        debug["RatedKv_RAW_TYPE"] = "COLUMN_NOT_FOUND"
        debug["RatedKv_NUMERIC"] = np.nan
    debug["RatedKv_ZERO_OR_BLANK"] = debug["RatedKv_NUMERIC"].isna() | (debug["RatedKv_NUMERIC"] <= 0)
    print(debug.to_string(index=False))
    print("RatedKv <= 0 or blank count:", int(debug["RatedKv_ZERO_OR_BLANK"].sum()))

    # VR6A: RatedKv zero. This is independent from section voltage.
    vr6_zero = []
    for idx, row in capacitors.iterrows():
        raw = row[rated_col] if rated_col else np.nan
        rnum = num(raw)
        if pd.isna(rnum) or rnum <= 0:
            fk = fixed_kvar(row)
            mkpp = module_kvar_per_phase(row)
            vr6_zero.append(issue_row(row, "VR6", "RatedKv is 0 or blank", {
                "RatedKvColumnUsed": rated_col,
                "RatedKvRaw": raw,
                "RatedKvNumeric": rnum,
                "TotalFixedKvar": fk,
                "TotalModuleKvarPerPhase": mkpp,
                "TotalSwitchedKvar": mkpp * 3,
                "TotalKvar": fk + (mkpp * 3),
            }))
    vr6_ratedkv_zero = pd.DataFrame(vr6_zero) if vr6_zero else empty_like(capacitors)

    # Merge section context for VR5 and voltage mismatch.
    context = capacitors.copy()
    if "SectionId" in capacitors.columns and "SectionId" in sections.columns:
        context = context.merge(sections, on="SectionId", how="left", suffixes=("", "_Section"))



    # VR5: capacitor phases must be subset of section phases. A or AB on ABC is OK.
    vr5 = []
    cap_phase_col = find_col(context, ["ConnectedPhases", "CapacitorPhases", "DevicePhases", "Phases"])
    section_phase_col = find_col(context, ["SectionPhases", "Phases_Section", "DevicePhases_Section"])
    print("Cap phase column:", cap_phase_col)
    print("Section phase column:", section_phase_col)
    if cap_phase_col and section_phase_col:
        for _, row in context.iterrows():
            cp = phase_set(row[cap_phase_col])
            sp = phase_set(row[section_phase_col])
            if cp and sp and not cp.issubset(sp):
                vr5.append(issue_row(row, "VR5", "Capacitor phases are not a subset of section phases", {
                    "CapacitorPhasesForCheck": "".join(sorted(cp)),
                    "SectionPhasesForCheck": "".join(sorted(sp)),
                }))
    vr5_phase_mismatch = pd.DataFrame(vr5) if vr5 else empty_like(capacitors)

    # VR6B: voltage mismatch only if a section voltage column exists.
    section_voltage_col = None
    voltage_names = [
        "SectionNominalKv", "NominalKv_Section", "NominalKV_Section", "NominalVoltage_Section",
        "BaseKv_Section", "BaseKV_Section", "BaseVoltage_Section", "OperatingKv_Section",
        "Voltage_Section", "Kv_Section", "KV_Section", "NominalKv", "NominalKV",
        "NominalVoltage", "BaseKv", "BaseKV", "BaseVoltage", "OperatingKv", "Voltage", "Kv", "KV",
    ]
    for cand in voltage_names:
        c = find_col(context, [cand])
        if c and c != rated_col:
            section_voltage_col = c
            break
    print("Section/circuit voltage column used:", section_voltage_col)

    vr6_vm = []
    if rated_col and section_voltage_col:
        for _, row in context.iterrows():
            ck = voltage_kv(row[rated_col])
            sk = voltage_kv(row[section_voltage_col])
            if pd.isna(ck) or ck <= 0 or pd.isna(sk) or sk <= 0:
                continue
            pct = abs(ck - sk) / sk * 100
            if pct > voltage_tolerance_pct:
                vr6_vm.append(issue_row(row, "VR6", "Capacitor RatedKv does not match section/circuit voltage", {
                    "CapacitorRatedKvForCheck": ck,
                    "SectionVoltageKvForCheck": sk,
                    "VoltagePercentDifference": pct,
                    "SectionVoltageColumnUsed": section_voltage_col,
                }))
    vr6_voltage_mismatch = pd.DataFrame(vr6_vm) if vr6_vm else empty_like(capacitors)

    # VR7: KVAR/stage.
    vr7 = []
    for _, row in capacitors.iterrows():
        fk = fixed_kvar(row)
        mkpp = module_kvar_per_phase(row)
        total = fk + mkpp * 3
        issues = []
        if fk == 0 and mkpp == 0:
            issues.append("No fixed KVAR and no switched module KVAR configured")
      #  if total > 1000:
       #     issues.append(">1 MVAR total capacitor size")
        if issues:
            vr7.append(issue_row(row, "VR7", "; ".join(issues), {
                "TotalFixedKvar": fk,
                "TotalModuleKvarPerPhase": mkpp,
                "TotalSwitchedKvar": mkpp * 3,
                "TotalKvar": total,
            }))
    vr7_kvar_stage_issues = pd.DataFrame(vr7) if vr7 else empty_like(capacitors)

    nonempty = [d for d in [vr5_phase_mismatch, vr6_ratedkv_zero, vr6_voltage_mismatch, vr7_kvar_stage_issues] if d is not None and not d.empty]
    capacitor_issues = pd.concat(nonempty, ignore_index=True) if nonempty else empty_like(capacitors)

    print("\n========== CAPACITOR SUMMARY ==========")
    print("VR5 phase mismatches:", len(vr5_phase_mismatch))
    print("VR6 RatedKv zero/blank issues:", len(vr6_ratedkv_zero))
    print("VR6 voltage mismatches:", len(vr6_voltage_mismatch))
    print("VR7 KVAR/stage issues:", len(vr7_kvar_stage_issues))
    print("Total capacitor issues found:", len(capacitor_issues))

    return {
        "debug_ratedkv_raw": debug,
        "vr5_phase_mismatch": vr5_phase_mismatch,
        "vr6_ratedkv_zero": vr6_ratedkv_zero,
        "vr6_voltage_mismatch": vr6_voltage_mismatch,
        "vr7_kvar_stage_issues": vr7_kvar_stage_issues,
        "capacitor_issues": capacitor_issues,
    }
