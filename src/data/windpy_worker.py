"""
WindPy worker — runs inside a short-lived subprocess.

The Streamlit server imports this via ``src.data.windpy_wrapper`` which
spawns this script, captures its JSON output, and lets the subprocess
exit.  Any crash inside WindPy's C library is contained in this process.
"""
import sys
import os
import json
import datetime as _dt
import pandas as pd
from pathlib import Path

# Project root based on the location of this file: src/data/windpy_worker.py
# PROJECT_ROOT will be the repo root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _suppress_stdout_before_windpy() -> int:
    """Redirect stdout to nul before WindPy import (its DLL prints a welcome
    banner that would corrupt the JSON stream).  Restore after import."""
    sys.stdout.flush()
    sys.stderr.flush()
    _orig_fd = os.dup(1)
    nul_fd = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nul_fd, 1)
    os.close(nul_fd)
    return _orig_fd


def _restore_stdout(fd: int) -> None:
    sys.stdout.flush()
    os.dup2(fd, 1)
    os.close(fd)


def _write_json(obj: dict) -> None:
    """Write a JSON result to stdout.  ``default=str`` handles Timestamps."""
    sys.stdout.flush()
    json.dump(obj, sys.stdout, default=str)
    sys.stdout.flush()


def _main() -> None:
    if len(sys.argv) < 5:
        _write_json({"error": f"Usage: {sys.argv[0]} <action> <ticker> <start> <end> [fields]"})
        return

    action = sys.argv[1]
    ticker = sys.argv[2]
    start_s = sys.argv[3]
    end_s = sys.argv[4]
    fields = sys.argv[5] if len(sys.argv) > 5 else "close"

    saved_fd = None
    try:
        # Ensure native Wind DLL directories are registered
        if hasattr(os, 'add_dll_directory'):
            # Define paths relative to the project root
            # Assuming Wind is installed in C:\Wind relative to the drive root,
            # but we can try to be more flexible if needed.
            # Using absolute path for Wind installation as it is outside the project root.
            wind_base = Path(r"C:\Wind\Wind.NET.Client\WindNET")
            for p in (wind_base / "x64", wind_base / "bin"):
                if p.exists():
                    try:
                        os.add_dll_directory(str(p))
                    except Exception:
                        pass

        # WindPy's C library prints a welcome banner to stdout during import.
        # Redirect stdout to nul before import, then restore it.
        saved_fd = _suppress_stdout_before_windpy()
        from WindPy import w
        if not w.isconnected():
            w.start()

        if saved_fd is not None:
            _restore_stdout(saved_fd)
            saved_fd = None

        if action == "health":
            ok = bool(w.isconnected())
            _write_json({"ErrorCode": 0 if ok else -1, "available": ok})
            return
        elif action == "edb":
            res = w.edb(ticker, start_s, end_s)
        elif action == "edb_batch":
            codes = [c.strip() for c in ticker.split(",") if c.strip()]
            series_out: dict[str, list[list[object]]] = {}
            chunk_errors: dict[str, int] = {}
            for i in range(0, len(codes), 25):
                chunk = codes[i:i + 25]
                r_batch = w.edb(",".join(chunk), start_s, end_s)
                if r_batch is None or r_batch.ErrorCode != 0:
                    ec = getattr(r_batch, "ErrorCode", -1)
                    # Retry individually when a batch fails so one bad code does not block valid ones
                    for code in chunk:
                        r1 = w.edb(code, start_s, end_s)
                        if r1 is None or r1.ErrorCode != 0 or not r1.Data or not r1.Times:
                            chunk_errors[code] = getattr(r1, "ErrorCode", ec)
                            continue
                        pairs = []
                        for t_val, d_val in zip(r1.Times, r1.Data[0]):
                            if d_val is None:
                                continue
                            try:
                                fv = float(d_val)
                                if fv == fv:
                                    pairs.append([str(t_val)[:10], fv])
                            except (TypeError, ValueError):
                                continue
                        series_out[code] = pairs
                    continue
                times_list = [str(t_val)[:10] for t_val in (r_batch.Times or [])]
                data_matrix = r_batch.Data or []
                for idx, code in enumerate(r_batch.Codes or chunk):
                    if idx >= len(data_matrix) or not data_matrix[idx]:
                        continue
                    pairs = []
                    for t_str, d_val in zip(times_list, data_matrix[idx]):
                        if d_val is None:
                            continue
                        try:
                            fv = float(d_val)
                            if fv == fv:
                                pairs.append([t_str, fv])
                        except (TypeError, ValueError):
                            continue
                    series_out[code] = pairs
            _write_json({
                "ErrorCode": 0 if series_out else -1,
                "Series": series_out,
                "Errors": chunk_errors,
            })
            return
        elif action == "wsd":
            res = w.wsd(ticker, fields, start_s, end_s, "")
            if res is None:
                _write_json({"error": "WindPy returned None", "ErrorCode": -1})
                return
            times_str = [str(t) for t in (res.Times or [])]
            data = [list(d) for d in (res.Data or [])]
            fields_list = list(res.Fields) if hasattr(res, 'Fields') and res.Fields else []
            _write_json({
                "ErrorCode": res.ErrorCode,
                "Times": times_str,
                "Fields": fields_list,
                "Data": data,
            })
            return
        elif action == "wsd_df":
            res = w.wsd(ticker, fields, start_s, end_s, "", usedf=True)
            if isinstance(res, tuple) and len(res) == 2 and res[0] == 0:
                df = res[1]
                # Convert index to string so json.dump can serialise the keys
                if not df.empty:
                    df.index = df.index.astype(str)
                _write_json({"ErrorCode": 0, "DataFrame": df.to_dict()})
                return
            ec = res[0] if isinstance(res, tuple) else -1
            _write_json({"error": "wsd_df failed", "ErrorCode": ec})
            return
        else:
            _write_json({"error": f"Unknown action: {action}"})
            return

        if res is None:
            _write_json({"error": "WindPy returned None", "ErrorCode": -1})
            return

        times_str = [str(t) for t in (res.Times or [])]
        data = [list(d) for d in (res.Data or [])]

        _write_json({
            "ErrorCode": res.ErrorCode,
            "Times": times_str,
            "Data": data,
        })

    except Exception as exc:
        if saved_fd is not None:
            _restore_stdout(saved_fd)
        _write_json({"error": str(exc), "type": type(exc).__name__})


if __name__ == "__main__":
    _main()
