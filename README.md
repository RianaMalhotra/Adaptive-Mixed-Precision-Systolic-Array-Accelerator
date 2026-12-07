# TensorForge — Mixed-Precision Systolic Array Accelerator

I built TensorForge as a personal project to explore AI accelerator architecture, digital design and hardware verification. The goal was to understand how matrix multiplication can be accelerated in hardware and how operand loading, precision and buffering affect performance.

The design is written in SystemVerilog and tested using cocotb and Verilator.

[![RTL workflow](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/workflows/rtl-ci.yml/badge.svg)](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/workflows/rtl-ci.yml)
[![Synthesis workflow](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/workflows/synthesis.yml/badge.svg)](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/workflows/synthesis.yml)

## Architecture

The diagram shows the autonomous matrix accelerator datapath. The controller divides a matrix job into tiles, and the operand loader fills two alternating banks so the next tile can be loaded while the current tile is being computed.

```mermaid
flowchart TD
    H["Host: dimensions, precision, start"] --> C["Job control and tile iterator"]
    M["External operand memory (A and B)"] --> L["Operand loader / address generation"]
    C --> L
    C --> E["Tile engine / wavefront control"]
    L --> A["Operand bank 0"]
    L --> B["Operand bank 1"]
    A --> E
    B --> E
    E --> S["N x N output-stationary systolic array"]
    S --> W["Tile writeback sequencer"]
    W --> O["Output accumulator (C)"]
    C --> W
    W -. "completion / next tile" .-> C
    classDef control fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef memory fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef compute fill:#ffedd5,stroke:#ea580c,color:#431407
    class C,L,E,W control
    class M,A,B,O memory
    class S compute
```

Each processing element (PE) passes A operands horizontally and B operands vertically while keeping a local accumulator. INT8 mode performs one signed multiply-accumulate per enabled cycle; packed INT4 mode performs two signed nibble products and adds both to the accumulator.

A separate tile-level register wrapper provides host control, completion interrupts and result-path fault injection. It is not integrated into every matrix top.

## What I implemented

- Parameterized systolic array with selectable signed INT8 and packed INT4 arithmetic.
- Tiled matrix multiplication with variable reduction lengths, zero padding and accumulation across reduction blocks.
- Ping-pong operand buffers and prefetch to overlap loading and computation.
- Fixed-latency and variable-latency ready/valid operand loaders.
- Tile-level memory-mapped registers, interrupts and fault diagnostics.
- Python reference models, randomized stalls, boundary tests and memory transaction checks.
- Automated simulation and FPGA compute-array synthesis using GitHub Actions.

## Performance results

I compared the pipelined baseline against the prefetch design using identical operands and matrix dimensions. These are simulation cycle counts from the November 30, 2026 [RTL run](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/runs/46358385973).

| Matrix dimensions (M × K × P) | Baseline cycles | Prefetch cycles | Speedup |
|---|---:|---:|---:|
| 4 × 32 × 4 | 319 | 318 | 1.00x |
| 5 × 33 × 5 | 2,421 | 2,107 | 1.15x |
| 8 × 64 × 8 | 2,545 | 2,138 | 1.19x |
| 7 × 65 × 6 | 3,693 | 3,147 | 1.17x |

Both precision modes had the same cycle counts for these byte-shaped workloads. For the 8 × 64 × 8 case, prefetch achieved 1.92 useful INT8 MACs/cycle or 3.83 packed INT4 scalar MACs/cycle. Packed INT4 performs twice the scalar work for the same operand byte count, so this is not an equal-scalar-workload comparison.

The biggest improvement in this benchmark was about 16% fewer cycles. A single-tile job sees almost no benefit because there is no next tile to prefetch.

## Verification and fault injection

I used cocotb scoreboards to compare RTL results against Python matrix calculations. The matched benchmarks, prefetch tests, variable-latency handshake test and standalone fault campaign passed in the November 30 run.

| Injected result corruption | Injections | Detected |
|---|---:|---:|
| Single-bit | 512 | 512 |
| Double-bit | 7,936 | 7,936 |

The monitor compares an injected result against its original value. This experiment measures detection of observable result corruption, not manufacturing fault coverage or independent redundant computation.

**Current regression status:** the December 4 [regression workflow](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/runs/47273472445) completed successfully after the regression fixes. The November 30 failures described in earlier versions are historical; the latest individual test logs have not been independently audited.

## FPGA synthesis and routing study

I used Yosys and nextpnr-ice40 to characterize a registered compute-array harness on the iCE40 HX8K (CT256). The harness reduces external pin requirements; resource counts include its overhead and are not full-accelerator results.

| Array | PEs | LUT4s | Flip-flops | Carry cells | Fmax (MHz) | Peak INT8 GMAC/s | Peak INT4 GMAC/s | Routing |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 2 × 2 | 4 | 1,217 | 193 | 194 | 50.91 | 0.2036 | 0.4073 | Passed |
| 4 × 4 | 16 | 4,909 | 769 | 783 | 48.64 | 0.7782 | 1.5565 | Passed |
| 8 × 8 | 64 | 19,610 | 3,073 | 3,144 | — | — | — | Capacity exceeded |

Source: [December 6 synthesis run](https://github.com/RianaMalhotra/Adaptive-Mixed-Precision-Systolic-Array-Accelerator/actions/runs/47744308354).

The 4 × 4 design delivers about 3.82 times the theoretical peak compute throughput of the 2 × 2 design, with a small reduction in achieved clock frequency. The 8 × 8 array synthesized but could not be placed because the device ran out of logic cells.

Peak throughput is calculated as N² × Fmax / 1000 for INT8 and twice that for packed INT4, with Fmax in MHz. These are theoretical compute limits, not measured end-to-end throughput. Timing includes the registered harness; unconstrained package pin placement is not a board-ready implementation.

```mermaid
xychart-beta
    title "Peak compute throughput (GMAC/s)"
    x-axis ["2x2 INT8", "2x2 INT4", "4x4 INT8", "4x4 INT4"]
    y-axis "GMAC/s" 0 --> 1.6
    bar [0.2036, 0.4073, 0.7782, 1.5565]
```

## Running the project

Requirements: Linux or WSL, Python 3.11+, Verilator and GNU Make.

```bash
python -m pip install -r requirements.txt
make -C sim
make -C sim array
make -C sim prefetch
make -C sim handshake
make -C sim matrix_bench
make -C sim dfx
```

For the synthesis study, install Yosys and nextpnr-ice40:

```bash
python3 scripts/synth_array.py
```

## Repository structure

```text
rtl/
  compute/    Processing elements and systolic array
  control/    Scheduling, loading and writeback
  memory/     Operand buffers and output accumulation
  dft/        Result-path fault monitor
  top/        Integrated accelerator variants
tb/           Cocotb testbenches
sim/          Simulation Makefile
scripts/      Benchmark comparison and synthesis
docs/         Design notes and interface details
```

## Design notes

- [Architecture and interfaces](docs/architecture.md)
- [Double buffering](docs/double-buffering.md)
- [Pipelined operand loading](docs/pipelined-autoload-integration.md)
- [Matrix performance](docs/matrix-performance.md)
- [Tile performance](docs/performance.md)
- [DFX diagnostics](docs/dfx.md)

## Limitations and next steps

The main datapath and prefetch experiments are implemented. The registered compute-array harness has routed successfully at 2 × 2 and 4 × 4. Future work could investigate larger FPGA targets and full-accelerator implementation. Memories are behavioral models, the handshake loader supports one outstanding transaction, and precision is selected explicitly rather than automatically based on a workload. Physical SRAM integration, board bring-up and power measurements are outside the scope of this project.

