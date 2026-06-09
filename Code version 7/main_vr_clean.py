import os
import sys
import pyodbc
import pandas as pd

from capacitors_vr_clean import check_capacitors, VERSION as CAP_VERSION

MAIN_VERSION = "main_vr_clean_2026_06_08_A"
DEFAULT_MDB_FILE = r"C:\Users\alexl\Downloads\SampleModel\SampleModel.mdb"


def read_table(conn, name):
    try:
        df = pd.read_sql(f"SELECT * FROM [{name}]", conn)
        df.columns = [str(c).strip() for c in df.columns]
        print(f"{name} Loaded: {len(df)}")
        return df
    except Exception as e:
        print(f"WARNING: could not load {name}: {e}")
        return pd.DataFrame()


def write_sheet(writer, df, name):
    if df is None:
        df = pd.DataFrame()
    df.to_excel(writer, sheet_name=name[:31], index=False)


def main():
    mdb_file = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MDB_FILE
    output_file = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.getcwd(), "synergi_validation_results.xlsx")

    print("MAIN CLEAN VERSION:", MAIN_VERSION)
    print("CAP CLEAN VERSION:", CAP_VERSION)
    print("Running main file:", os.path.abspath(__file__))
    print("MDB file:", mdb_file)
    print("Output file:", output_file)

    if not os.path.exists(mdb_file):
        raise FileNotFoundError(mdb_file)

    conn_str = r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};" + f"DBQ={mdb_file};"
    conn = pyodbc.connect(conn_str)

    try:
        sections = read_table(conn, "InstSection")
        capacitors = read_table(conn, "InstCapacitors")

        print("\nRAW CAPACITOR TABLE PREVIEW")
        print(capacitors.to_string(index=False))

        results = check_capacitors(capacitors, sections)

        print("\n========== VALIDATION RESULTS ==========")
        print("VR5 capacitor phase mismatches:", len(results["vr5_phase_mismatch"]))
        print("VR6 RatedKv zero/blank issues:", len(results["vr6_ratedkv_zero"]))
        print("VR6 capacitor voltage mismatches:", len(results["vr6_voltage_mismatch"]))
        print("VR7 capacitor KVAR/stage issues:", len(results["vr7_kvar_stage_issues"]))
        print("Total capacitor issues:", len(results["capacitor_issues"]))

        outdir = os.path.dirname(output_file)
        if outdir:
            os.makedirs(outdir, exist_ok=True)

        with pd.ExcelWriter(output_file) as writer:
            write_sheet(writer, results["vr6_ratedkv_zero"], "VR6_RatedKvZero")
            write_sheet(writer, results["vr6_voltage_mismatch"], "VR6_CapVoltageMismatch")
            write_sheet(writer, results["vr5_phase_mismatch"], "VR5_CapPhaseMismatch")
            write_sheet(writer, results["vr7_kvar_stage_issues"], "VR7_CapKVARStageIssues")
            write_sheet(writer, results["capacitor_issues"], "Capacitors_AllIssues")

        print("\nExported:", output_file)

    finally:
        conn.close()


if __name__ == "__main__":
    main()
