# Physics Analysis & ML Tuning Standards

> [!IMPORTANT]
> **Trigger Paths**: `analysis/**`, `reference/space1-original/recordings/**`
> **When to Read**: MUST be read before authoring analysis scripts, kinematic benchmark harnesses, or parameter regression algorithms.

## 1. Core Principles & Stack
- **Ground Truth Integrity**: Never alter the raw recording datasets in `reference/space1-original/recordings/` or `reference/space1-original/server-ansible/record/playback/`.
- **Compiled WASM Over `wasm-src` C++**: While `reference/space1-original/client/wasm-src/` is useful for understanding original architecture, it may lag behind the final production release. Treat the **compiled WASM (`reference/space1-original/client/wasm/spaceone.io_wasm.{js,wasm}`) and archived/rendered gameplay recordings** as the ultimate source of truth.
- **Single Source of Truth for Binary Parsing & `Hook.Default`**:
  - Reuse `tools.recorder.original_format` via `analysis/core/` instead of duplicating binary readers.
  - Load `Hook.Default` directly from the compiled C# binary (`CSharpPhysicsBridge.dump_default_hook()` / `Game.Engine --dump-default-hook`).
- **Explicit Unit Scaling (`CoordinateScaler`)**:
  - Never copy raw pixel constants from `1920`-unit original telemetry directly into `1000`-unit remake space (`Flocking.cs`, `Fleet.cs`). Convert explicitly via `analysis/units/coordinate_scaler.py` (`ORIGINAL_PX`, `VIEWPORT_NORM`, `REMAKE_UNITS`, `mVW`).
- **Lag-Aware Clock Reconstruction & Forward Observation**:
  - Never treat raw `<III` arrival timestamps as server simulation time. Reconstruct integer server tick indices `k_i`, dropped ticks (`delta_ticks > 1`), variable arrival lag `tau_i >= 0`, and ZOH input repeats via `analysis/lag/clock_reconstructor.py`.
  - Apply wire `int32` truncation and client interpolation (`100 ms` backward lerp vs. forward dead-reckoning) forward through `ForwardObservationOperator` rather than fitting physics to absorb lag.
- **Input Signal Discipline (`dbf` vs. `bft`)**:
  - Drive simulation rollouts strictly from the server-latched unit aim direction `dbf` (`dbfx`, `dbfy`, `|dbf| = 1.0`, verified in `GameNetworking.cpp:305-382`), never from `bft` (`BoidFrontTransversal`, strictly `+90°` perpendicular to `dbf` with length `≈ 24√N`, NOT cursor offset) or future displacement angles `atan2(dy, dx)`.
- **Layered Evaluation Scorecard**:
  - Replace index-paired Euclidean position RMSE and autocorrelated AIC/BIC with `analysis/metrics/scorecard.py`: whitened 1-step velocity innovation AIC/BIC, multi-horizon centroid rollouts, permutation-invariant Wasserstein-1 on RDF/NN/aspect ratio, speed CV, heading std dev, angular chatter rate, turn phase lag, 60 FPS rendered `mVW` RMSE, and spawn shootback curve error.
- **Automated C# ↔ Python Parity Gate**:
  - Any modification mirroring live `Game.Engine` physics inside `analysis/simulator/` must pass `uv run --project analysis pytest analysis/tests/test_csharp_parity.py` (`< 1e-3` remake units across all 14 golden traces).
- **Reproducibility**: Run the `analysis/` suite inside its isolated `uv` environment (`uv run --project analysis ...`). Keep `analysis/verify_codebase_map.py` zero-dependency (stdlib only).

## 2. Declarative Code Standards (Golden Patterns)

```python
# Standard lag-aware, unit-safe evaluation & C# parity bridge
from analysis.bridge import CSharpPhysicsBridge, run_golden_parity_suite
from analysis.lag import reconstruct_server_clock
from analysis.metrics import evaluate_scorecard
from analysis.units import CoordinateScaler, UnitSpace
```

---

## 3. Anti-Pattern & Pitfall Traps

| Anti-Pattern Trap | Why It Fails | Golden Pattern |
| :--- | :--- | :--- |
| **Overfitting to single short trajectory** | Yields physics parameters that fail under different fleet sizes or turning angles. | Calibrate across session-split slices from all 6 canonical regimes (`analysis/telemetry/regime_slicer.py`). |
| **Feeding future displacement or perpendicular `bft` as steering input** | Leaks ground truth or steers fleets `90°` sideways (`bft` is `BoidFrontTransversal`, length `≈ 24√N`). | Drive models strictly from true unit aim direction `dbf` (`dbfx`, `dbfy`). |
| **Copying `orig px` radii unscaled into `Hook.cs`/`Flocking.cs`** | `1920` orig units vs `1000` remake units inflates radii by `1.6x-1.9x`. | Convert via `CoordinateScaler` and report metrics in `mVW`. |
| **Using index-paired L2 loss for multi-ship flocking** | Rewards collapsing ships toward the centroid (zero-flocking baseline with 66.9% overlaps beats PBD on `pos_rmse`). | Optimize Wasserstein-1 on RDF/NN spacing + overlap violation + speed CV/heading std. |
| **Computing AIC/BIC on cumulative open-loop position errors** | Lag-1 autocorrelation `> 0.95` inflates effective degrees of freedom by `> 10x`. | Use `compute_innovation_aic_bic` on masked 1-step velocity innovations. |
| **Ignoring server tick granularity & arrival jitter** | Mixes packet bursts/stalls with physics equations. | De-jitter with `reconstruct_server_clock` and evaluate at `Hook.StepTime` (`40 ms`). |
| **Hardcoding tuned constants in multiple places** | Leads to parameter drift between physics engine, Python mirror, and docs. | Pull `Hook.Default` via `--dump-default-hook` and guard with `verify_parity.py`. |

---

## 4. Multimodal Visual & Digital Twin Verification Loop

Pair quantitative scorecard evaluation in `analysis/` with direct multimodal video inspection of **synchronized Original vs. Remake Digital Twin clips** via [`.agents/skills/gameplay-recording/SKILL.md`](../skills/gameplay-recording/SKILL.md):

1. **Mine Golden Original Clips**:
   - Use `uv run --project analysis python -m analysis mine-clips --regime <regime> --duration 15 --top-k 5` to locate low-jitter, zero-drop slices (`spawn_shootback_births`, `multi_hard_uturn`, `multi_large_cruise`, etc.).
2. **Generate Synchronized Digital Twin Side-by-Side & 50% Overlay Clips**:
   - Run `uv run --project analysis python -m analysis twin --recording <id> --start MM:SS --end MM:SS -o recordings/twin_eval` (optionally `--apply-jitter` or `--speed 0.5`).
   - This re-centers the fleet at `(0, 0)` with safe non-OOB bounds, feeds identical `dbf`/boost/birth stimuli into headless C# `Game.Engine --physics-sim --emit-s1rec` (or a Python prototype), renders both original WASM and remake PixiJS MP4s offline via `tools/recorder`, and produces `side_by_side.mp4`, `overlay_50.mp4`, and `scorecard.json`.
3. **Side-by-Side Visual & Numeric Cross-Check**:
   - Inspect `recordings/twin_eval/side_by_side.mp4` (and `overlay_50.mp4`) directly via `read_file` alongside `scorecard.json` before proposing any gameplay tuning changes.
4. **Live Arena Validation**:
   - After modifying `Game.Engine` physics in a `tune/...` PR, re-run `verify-parity`, regenerate Digital Twin clips, and capture controlled `HumanoidBot` matches with `tools/recorder record --profile agent`.

> [!NOTE]
> **Original Client Visual Caveats (Do Not Confuse With Server Physics)**:
> When inspecting original WASM renders (`original render`), keep three authentic original-client quirks in mind:
> 1. **Ship Interpolation vs. Bullet Extrapolation (~100 ms mismatch)**: Ships interpolate backwards over `INTERP_TIME = 100 ms`, whereas bullets are extrapolated forward client-side (`vel / 40.0 * dt`), so bullet explosions often appear ahead of the visually lagged target ship.
> 2. **Recorded Network Jitter**: Archived sessions were captured client-side with real WebSocket arrival timestamps; packet-gap spikes (`> 60 ms`) cause client-extrapolated bullets to visually overshoot before deletion packets arrive.
> 3. **Delayed Bullet Fade-In (320 ms / ~160 ms head visibility)**: `Cell::DrawBulletWithTrail` fades bullets in over 8 server ticks (`320 ms`) and scales head opacity by `alpha / 8` while `alpha < 0.5`, making newly fired bullets nearly invisible (`1.5%–4.7%`) for the first `120–160 ms`.
> Always verify exact spawn, muzzle, and impact coordinates via `original export` or `analysis/`.
