#!/usr/bin/env python3
"""Synthesize TensorForge compute-array variants for an iCE40 HX8K study.

The synthesis study uses a registered compute-array harness: a failed route is reported as failed,
not represented as a timing measurement or treated as a full accelerator result.
"""
import csv
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "synth" / "results"
OUT.mkdir(parents=True, exist_ok=True)

SIZES = (2, 4, 8)
FIELDS = ("n", "pes", "lut4", "flip_flops", "carry", "route_status", "fmax_mhz", "peak_int8_gmac_s", "peak_int4_gmac_s", "error")
rows = []
synthesis_failures = 0


def run_logged(args, log_path):
    with log_path.open("w") as log:
        return subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=False)


def log_tail(path, count=35):
    return "\n".join(path.read_text(errors="replace").splitlines()[-count:])


for n in SIZES:
    stem = OUT / f"array_{n}"
    row = dict(n=n, pes=n * n, lut4="", flip_flops="", carry="",
               route_status="not_run", fmax_mhz="", error="")
    netlist = stem.with_suffix(".json")
    yosys_log = pathlib.Path(f"{stem}.yosys.log")

    # Elaborate from deferred ASTs once, using a fixed-size wrapper.
    # This avoids repeated parameter derivation and preserves a stable top name.
    wrapper = OUT / f"array_{n}_top.v"
    # Registered serial stimulus and observation keep package I/O bounded.
    # This is a compute-array timing harness, not a host interface.
    wrapper.write_text(
        f"module array_top(input clk, rst_n, clear, enable, mode_int4, "
        f"input serial_in, output reg serial_out);\\n"
        f"reg [{n*16-1}:0] stimulus;\\n"
        f"wire [{n*n*32-1}:0] accumulators;\\n"
        f"always @(posedge clk) begin "
        f"stimulus <= {{stimulus[{n*16-2}:0], serial_in}}; "
        f"serial_out <= ^accumulators; end\\n"
        f"systolic_array #(.N({n}), .ACC_W(32)) dut "
        f"(.clk(clk), .rst_n(rst_n), .clear(clear), .enable(enable), "
        f".mode_int4(mode_int4), .a_rows(stimulus[{n*8-1}:0]), "
        f".b_cols(stimulus[{n*16-1}:{n*8}]), "
        ".accumulators(accumulators));\\nendmodule\\n"
    )
    yosys_script = (
        f"read_verilog -sv -defer {ROOT / 'rtl/compute/mixed_precision_pe.sv'} "
        f"{ROOT / 'rtl/compute/systolic_array.sv'} {wrapper}; "
        f"synth_ice40 -top array_top -json {netlist}"
    )
    print(f"[N={n}] Yosys synthesis", flush=True)
    synth = run_logged(["yosys", "-p", yosys_script], yosys_log)
    if synth.returncode or not netlist.exists():
        synthesis_failures += 1
        row.update(route_status="synthesis_failed", error="yosys_failed")
        print(f"[N={n}] Yosys failed (exit {synth.returncode}):\n{log_tail(yosys_log)}",
              file=sys.stderr, flush=True)
        rows.append(row)
        continue

    try:
        modules = json.loads(netlist.read_text())["modules"]
        top_cells = modules["array_top"]["cells"]
        # synth_ice40 flattens the compute hierarchy into the wrapper.
        types = [c["type"] for c in top_cells.values()]
        row.update(
            lut4=types.count("SB_LUT4"),
            flip_flops=sum(t.startswith("SB_DFF") for t in types),
            carry=types.count("SB_CARRY"),
        )
    except (KeyError, ValueError) as exc:
        synthesis_failures += 1
        row.update(route_status="synthesis_failed", error=f"netlist: {exc}")
        rows.append(row)
        continue

    report = pathlib.Path(f"{stem}.timing.json")
    pnr_log = pathlib.Path(f"{stem}.nextpnr.log")
    cmd = [
        "nextpnr-ice40", "--hx8k", "--package", "ct256",
        "--json", str(netlist), "--pcf-allow-unconstrained", "--freq", "25",
        "--timing-allow-fail", "--report", str(report),
    ]
    print(f"[N={n}] nextpnr package routing attempt", flush=True)
    pnr = run_logged(cmd, pnr_log)
    if pnr.returncode:
        row["route_status"] = "failed"
        row["error"] = "nextpnr_failed"
        print(f"[N={n}] Route not completed:\n{log_tail(pnr_log)}",
              file=sys.stderr, flush=True)
    else:
        row["route_status"] = "ok"
        if report.exists():
            try:
                fmax = json.loads(report.read_text()).get("fmax", {})
                achieved = [v["achieved"] for v in fmax.values()
                            if isinstance(v, dict) and "achieved" in v]
                if achieved:
                    row["fmax_mhz"] = min(achieved)
                    row["peak_int8_gmac_s"] = round(n*n*min(achieved)/1000, 4)
                    row["peak_int4_gmac_s"] = round(2*n*n*min(achieved)/1000, 4)
            except (ValueError, KeyError, TypeError) as exc:
                row["error"] = f"timing_report: {exc}"
    rows.append(row)

with (OUT / "summary.csv").open("w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)

print((OUT / "summary.csv").read_text(), flush=True)
if synthesis_failures:
    sys.exit(f"{synthesis_failures} array(s) failed to synthesize; see synth/results/*.yosys.log")
