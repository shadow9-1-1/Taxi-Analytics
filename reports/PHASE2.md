# Phase 2: MPI taxi analytics

All recorded measurements use **one Windows laptop**, with 1, 2, 4 and 8 real MPI processes. This is not a physical multi-node benchmark.

## Build and reproduce on Windows

Use the existing MSYS2 UCRT64 compiler (`C:\msys64\ucrt64\bin` on PATH). Install the [Microsoft MPI runtime](https://www.microsoft.com/en-us/download/details.aspx?id=105289) and run `pacman -S mingw-w64-ucrt-x86_64-msmpi` in MSYS2 UCRT64 for development headers/libraries. Both are now installed on this laptop.

From the project root:

```powershell
python -m pip install -r requirements-phase2.txt
.\scripts\run_phase2.ps1
python scripts/video_phase2.py
```

The runner builds, runs integration checks, benchmarks five measured repetitions plus one warmup, and regenerates the report. The video command separately creates a two-minute presentation with synthetic narration. Outputs use `results/phase2/`, `plots/phase2/`, `output/pdf/phase-2-report.pdf` and `reports/phase-2-demo.mp4`. Existing Phase 1 measurements are preserved. Review the report and video before submission.

Individual commands:

```powershell
.\scripts\build_phase2.ps1
$mpi = 'C:\Program Files\Microsoft MPI\Bin\mpiexec.exe'
& $mpi -n 8 build/taxi-mpi.exe data/processed/full.bin collective 5
& $mpi -n 8 build/taxi-mpi.exe data/processed/full.bin blocking 5
& $mpi -n 8 build/taxi-mpi.exe data/processed/full.bin overlap 5
& $mpi -n 2 build/taxi-mpi.exe pingpong 5
python scripts/test_phase2.py
python scripts/phase2.py
python scripts/report_phase2.py
```

Keep power settings consistent and close CPU-intensive applications when benchmarking. Eight processes on this six-core CPU use logical processors. Process affinity is not explicitly pinned.

## Implementation

Rank r reads `N/p + (r < N%p)` contiguous records, starting at `r*(N/p) + min(r,N%p)`. It seeks to its own byte range, so every host needs the same input file. No root process holds or sends the full dataset. Empty ranks and uneven partitions are supported.

`MPI_Bcast` shares the selected row count and `MPI_Gather` records rank hostnames. The `collective` mode aggregates each local partition then uses `MPI_Reduce` over 96 signed 64-bit counters. The `blocking` mode computes half of each partition, transfers its histogram with `MPI_Send`/`MPI_Recv`, computes the second half, and reduces that half collectively. The `overlap` mode posts the equivalent `MPI_Isend`/`MPI_Irecv`, computes the independent second half, waits before reading/reusing buffers, then performs the same reduction.

Each histogram is 24 hours x 4 counters x 8 bytes = **768 bytes**. A raw binary record is 48 bytes. Integer metre/second sums eliminate reduction-order differences. Serial, OpenMP and MPI share the same distance kernel. Fatal input errors abort the communicator.

## Measurement definitions

`summary.csv` and `trials.csv` contain strong scaling for three sizes, current OpenMP comparisons, weak scaling and overlap experiments. Logs retain warmups, checksums, hourly tables and topology. Full output is checked against the independent preprocessing reference. Subset/weak outputs are checked against serial runs of the same rows. `test_phase2.py` checks small uneven partitions, empty ranks and malformed inputs.

The reported application timer is maximum rank elapsed time, including local computation and final communication. It excludes loading, validation, process startup and diagnostic reductions. Load time is recorded separately. `load_plus_median_s` is an indicative sum, not repeated end-to-end timing. `launch_wall_s` covers an entire invocation with warmup, repeats and controls, not a single pass. Component maxima may come from different ranks and should not be summed.

Strong speedup = serial median / parallel median; efficiency = speedup / processes. Weak scaling uses floor(full rows / 8) records per process and efficiency T(1)/T(p). Ping-pong measures complete round trips on rank zero; effective one-way throughput is 2*bytes/RTT. The exact application payload of 768 bytes is included.

Overlap records isolated communication C, independent work W, and the combined post/compute/wait stage O. `hidden_raw_s = C + W - O`; the fraction is clipped to [0,1] only as a descriptive estimate. Negative estimates or values greater than C reveal overhead/measurement variation. They do not establish useful overlap. Compare blocking and nonblocking whole-application times too. At this small message size, timing noise dominates any plausible saving; nonblocking MPI does not guarantee background progress.

## Linux and future multi-node runs

With an MPI development toolchain installed:

```sh
mkdir -p build
g++ -O3 -std=c++17 -fopenmp src/taxi.cpp -o build/taxi
mpic++ -O3 -std=c++17 src/taxi_mpi.cpp -o build/taxi-mpi
mpirun -np 8 --hostfile scripts/hosts.example build/taxi-mpi data/processed/full.bin collective 5
python scripts/phase2.py --mpiexec mpirun --mpi-arg=--hostfile --mpi-arg=scripts/hosts.example
```

Replace the example hostnames and configure MPI access. For a local Open MPI run with insufficient advertised slots, add `--mpi-arg=--oversubscribe`. MS-MPI has different multi-host launcher options (`mpiexec -help`). This hostfile is not evidence of a measured cluster.

## Submission and scope

Submit the MPI code/shared kernel, build/run scripts, hostfile example, six-page PDF, two-minute MP4 and supporting results/plots. The editable report source is `scripts/report_phase2.py`; editable narration is generated in `reports/phase-2-narration.txt`.

Hybrid/GPU and RPC are optional and are not implemented here. The overall assignment requires four models/tools across all phases. OpenMP, MPI and future Hadoop total three: plan a C++ threads/atomics component or CUDA before final submission. The supplied assignment says Fall 2025 while the Phase 1 README says Fall 2026; confirm the applicable deadline separately.
