# Fleet Flocking & Formation Physics Analysis

This directory contains empirical analysis scripts, kinematic experiments, and findings regarding the multi-ship flocking and formation dynamics of original Spaceone.io compared to the authoritative C# server remake.

---

## 1. Research Objectives & Motivation

The original Spaceone.io game featured distinct, highly organic fleet swarm mechanics:
1. Fleets moved as a coherent swarm without jittering or orbiting when the cursor hovered within the formation.
2. Ships packed slightly tighter around the cursor ("cursor compaction"), but only locally without collapsing small fleets into single-file lines.
3. When ships were abandoned (e.g., via dash/splitting), they naturally dispersed and fanned out along divergent trajectories without requiring artificial random impulse velocity bursts (`AbandonNoiseVelocity`).

---

## 2. Key Empirical Findings (From Playback Telemetry)

Data extracted from 41 binary playback sessions (`reference/space1-original/server-ansible/record/playback/*`) using the scripts in this directory:

### A. Local Cursor Compaction Curve (`tune_compaction_curve.py`)
- In the original game, compaction around the cursor was **subtle and localized**:
  - Baseline cruising inter-ship spacing: $\approx 34.9\text{ px}$.
  - Maximum compaction spacing at cursor ($d = 0\text{ px}$): $\approx 33.2\text{ px}$ (a maximum compression of only $\approx 5.0\%$).
  - Spatial Falloff: The compaction effect completely disappears once ships are $> 60\text{ px}$ away from the cursor.
- **Flaw in PR #23**: The earlier implementation in PR #23 applied a global `distScale` (up to 25% shrinkage over a 200px radius) across the *entire* fleet based solely on fleet centroid-to-mouse distance, causing the whole formation to unnaturally stiffen and crush together.

### B. In-Flock Velocity Variance & Micro-Movement (`measure_in_flock_velocity_variance.py`)
- In cruising fleets ($N \ge 10$, mouse $> 150\text{ px}$ away), individual ship velocity headings within the same fleet exhibit:
  - **Mean Heading Standard Deviation**: $\mathbf{5.46^\circ}$ ($\approx 0.095\text{ rad}$).
  - **95th Percentile Deviation**: $\mathbf{14.14^\circ}$ ($\approx 0.247\text{ rad}$).
- **Significance**: Ships in the original game did **not** travel with mathematically identical, perfectly parallel velocity vectors. Due to force-based (or momentum-integrated) flocking dynamics, ships possessed authentic in-flock lateral momentum.
- **Explaining Abandoned Ship Dispersion**: When ships are abandoned, flocking constraints are removed, but each ship retains its instantaneous momentum vector. Because the outer ships naturally hold outward-tilted velocity vectors ($\approx 5.5^\circ$), they naturally fan out upon abandonment. The parameter `Hook.AbandonNoiseVelocity` was previously introduced as a synthetic stopgap because the remake's ships moved with zero internal velocity variance.

---

## 3. Current Engine Architecture & Calibration

### A. Momentum-Conserving Continuous Swarm Solver (`Flocking.cs`, `Ship.cs`, `Hook.cs`) — PR 6
- When `Hook.FlockContinuousSolver` is `true` (default) and `FlockVelocityCoupling > 0.0001f`, `Game.Engine/Core/Steering/Flocking.cs` runs a single-pass, zero-allocation (`stackalloc` for `N <= 128`) continuous solver routing impulses through `Ship.PendingFlockImpulse`:
  - **Smooth pairwise repulsion**: `FlockSolidDiameter = 15.2f` ($\approx 29.2\text{ orig px}$), `FlockPushStiffness = 0.35f`, local 5% cursor modulation.
  - **Radial contact dashpot damping**: `FlockContactDamping = 0.15f` opposing closing velocity inside `FlockSolidDiameter`.
  - **Local neighbor velocity alignment**: `FlockAlignmentWeight = 0.20f` inside `FlockAlignmentRadius = 23.4f` ($\approx 45\text{ orig px}$).
  - **Saturating centroid cohesion**: `FlockCohesionWeight = 0.030f`, half-saturation `FlockCohesionDistance = 18.0f` (`N >= 3` settled ships).
  - **Exact Newton's 3rd Law**: mean internal impulse across settled ships is subtracted each tick so internal forces never drift the fleet centroid (external cursor compaction pull is excluded from the zero-mean pass).
- `Ship.Think()` strips previous-tick `Ship.FlockVelocity` before propulsion heading, retains `FlockVelocity * FlockVelocityDamping` (`0.55f`) + `PendingFlockImpulse`, clamps to `0.40f * effectiveSpeed`, and adds it to `Momentum`. Setting `FlockContinuousSolver = false` preserves the legacy multi-iteration Jacobi PBD fallback (`RelaxationLegacyPBD`).

### B. Proximity-Faded Steering (`Fleet.cs`, `Hook.cs`)
- `Fleet.Think()` reads `Hook.FlockMaxConvergenceAngle` (`0.015f` rad, lowered from `0.08f` in PR 6 to stop lateral pinching) and `Hook.FlockSteeringFadeRadius` (`62.5f` remake units, scaled from `100 orig px`) to smoothly fade angular convergence to zero near the cursor.

### C. PR 6 Abandoned-Ship Dispersion Discovery (Resolved in PR 7)
- Across `2,250` abandoned ships (`455` splits), original's server applied **zero** random velocity noise on split (`|v_split| / |v_prev| = 1.000`, `angle diff = 0.00°` median). Its post-split longitudinal speed spread (`CV_4t = 0.142`, `Hstd_4t = 4.50°`) originated from freezing an active `±2.0 px/tick` period-2 server velocity oscillation (`ac1 = -0.996` for `N >= 5`) hidden on screen by original's `100 ms` client EMA. Remake does **not** inject period-2 jitter into active ships; PR 7 replaced isotropic circle noise with ship-velocity-aligned anisotropic uniform noise (`AbandonNoiseVelocity = 0.033f`, `AbandonNoiseLateralRatio = 0.48f`) and calibrated `DragAbandoned = 0.975f`.

### D. Spawn Shootback, Exponential EMA Ringdown & Lateral PBD Isolation (`Hook.cs`, `Fleet.cs`, `Ship.cs`, `Flocking.cs`)
- Direct inspection of `reference/space1-original/client/wasm-src/Cell.cpp` (`INTERP_TIME = 100 ms`, recursive EMA) plus `950` clean cruising births (`10` recordings) shows settled original ships visually trail wire coordinates by `2.5` ticks while newborns initialize at `m_fOld = m_fNew = pos(0)` (`0 ms` lag). On screen, newborns appear in the front half (`+12.37 mVW` at `N=2`, `+11.82` at `N=3..5`, `+10.37` at `N=6..10`, `+8.94` at `N=11+`), hold for 1 tick (`v_rend = 0.0x`), and sweep smoothly back along $1 - 0.56^k$ into an interior pocket (`-1.5` to `-3.0 mVW`; `-6.88 mVW` at `N=2`).
- **Remake Implementation (PR 4)**:
  - `Fleet.AddShip()` spawns joining ships (`Ships.Count > 0`) with **zero random jitter** (`ShipAddRadius` remains used only for initial `Ships.Count == 0` spawns) at `avgPosition + avgMomentum * (stepTimeMs * Hook.ShipSpawnForwardLead)` (`Hook.ShipSpawnForwardLead = 1.70f`), initial `Momentum = avgMomentum * Hook.ShipAddMomentumMultiplier` (`0.05f`), wrapped heading `MathF.Atan2(avgMomentum.Y, avgMomentum.X)`, and `SpawnTicksRemaining = Hook.ShipSpawnRampTicks` (`7` ticks / `280 ms`). Inputs are sanitized for finite/non-negative values.
  - `Ship.Think()` applies the exponential EMA ramp `1 - (1 - baseMultiplier) * Pow(ShipSpawnRampDecay, stepIndex + 1)` (`Hook.ShipSpawnRampDecay = 0.56f`; falls back to the legacy 2-phase smoothstep + `ShipSpawnCatchupMultiplier` curve when `ShipSpawnRampDecay <= 0` or `>= 1`), floors the velocity-coupled flock impulse cap at `baseCruiseSpeed` while spawning (`wasSpawning`), and sanitizes `FlockVelocityCoupling`, `FlockVelocityDamping`, and `FlockMaxImpulseRatio` (including `NaN` clamp protection).
  - `Flocking.Relaxation` isolates spawning ships (`SpawnTicksRemaining > 0`) by skipping Pass 1/Pass 2 pulls on newborns, scaling pairwise PBD push/weight onto settled ships by `Hook.ShipSpawnSettledPushScale` (`0.0f` by default), stripping longitudinal projection along `FleetMomentum` on newborns, and applying a deterministic anti-symmetric perpendicular tie-breaker for near-collinear pairs (opening `N=1->2` births smoothly diagonally).

---

## 4. Evaluated Hypotheses & Failure Modes

### Naive PBD-Kinematic Coupling (Jitter Inducer)
- **Concept**: To recreate the $5.5^\circ$ heading variance and eliminate `AbandonNoiseVelocity`, the net PBD displacement vector (`FlockPush`) was directly coupled to `ship.AngleMovement` via a proportional outward bias.
- **Observed Failure**: Discrete PBD non-penetration pushes oscillate tick-by-tick as ship pairs alternate between overlapping and resolving. Coupling these discrete, unsmoothed displacements into continuous kinematic steering resulted in severe high-frequency heading jitter and visual vibration.
- **Resolution**: Reverted to preserve smooth, stable flight until a more sophisticated, continuous formulation is developed.

---

## 5. Directives for Future Research & Advanced Model Refinement

When deeper modeling and optimization are undertaken with more advanced AI models, the following problems and avenues must be investigated:

1. **Continuous Multi-Body Motion Formulation**:
   - Investigate whether original Spaceone used continuous spring-damper penalty forces (e.g. Hooke's law with velocity damping) or velocity-level impulse constraints rather than pure position projection (PBD).
   - If retaining PBD, design a low-pass filtered or momentum-integrated coupling that smoothly absorbs non-penetration impulses into momentum over time without tick-to-tick chatter.
2. **Empirical Parameter Optimization**:
   - Utilize automatic differentiation or ML curve fitting on extracted telemetry state-sequences to simultaneously calibrate:
     - Separation stiffness vs. damping.
     - Cohesion attraction profile.
     - Turn-rate coupling vs. fleet size $N$.
3. **Elimination of `AbandonNoiseVelocity`**:
   - Once authentic in-flock momentum variance ($\sigma \approx 5.5^\circ$) is achieved organically without visual jitter, verify that abandoned ship dispersion matches empirical distributions ($15\%$ speed dispersion, $11.7^\circ$ spread) and retire `AbandonNoiseVelocity`.

---

## 6. Scripts Inventory

The former flat scratch scripts (`check_orbit.py`, `custom_benchmark.py`, `local_compaction.py`, `measure_cursor_compaction.py`, `sim_compaction.py`, `sim_steering_fade.py`, `true_radius.py`) were consolidated into unified runners backed by the shared `analysis/` spine (preserved in Git history):

| Script | Purpose |
| :--- | :--- |
| `run_flocking_dissection.py` | Semi-implicit Euler residual diagnostic (close vs. far neighbors), Katz/Lukeman anisotropic force maps, and weak-form WSINDy sparse regression. |
| `run_flocking_benchmark.py` | Benchmarks `ContinuousSwarm (live PR 6)`, `PR5VelocityCoupledPBD`, `LegacyPositionPBD (coupling=0)`, and `ExperimentalSpringDamper` on the layered scorecard (Wasserstein RDF/NN/aspect, 10-tick drift error, overlap rate, speed CV, heading std, chatter). |
| `run_spawn_shootback_analysis.py` | Compares original `Cell.cpp` 60 FPS rendered newborn curves (`N=2, 3..5, 6..10, 11+`, mVW) and legacy raw wire curves against live and pre-PR-4 C# `Game.Engine --physics-sim`. |
| `measure_in_flock_velocity_variance.py` | Extracts intra-fleet heading standard deviation and 95th percentile from cruising replays. |
| `tune_compaction_curve.py` | Measures mean neighbor distance as a function of cursor distance (identifying the 5% / 60px curve). |
| `measure_fleet_radius.py` | Analyzes fleet spatial radius scaling as a function of ship count $N$. |
| `measure_flocking.py` | Legacy multi-ship flocking summary exporter. |
| `benchmark_flocking.py` | Legacy 25-step rollout benchmark retained for historical comparison. |
| `generate_flocking_report.py` | Standalone HTML Chart.js report generator. |

---

## 7. Calibration History & Current Baselines

Baselines captured using the analysis framework with **true unit aim vector `dbf`** (`GameNetworking.cpp:305-382` — `bft` is `BoidFrontTransversal`, strictly `+90°` perpendicular to `dbf` with length `≈ 24√N`, NOT cursor offset; note earlier `tune_compaction_curve.py` / `measure_in_flock_velocity_variance.py` scripts interpreted `|bft|` as cursor distance):
- **Semi-implicit Euler residual (`run_flocking_dissection.py`, 4 files, 109 slices)**: `close < 26px` (`n=30,266`): `p50=1.0, p95=1.4142, p99=1.4142`; `far > 38px` (`n=7,572`): `p50=0.0, p95=1.4142, p99=1.4142` — confirms original swarm forces acted through **velocity**, not position-only PBD.
- **WSINDy linear isotropic check (`725,271` force-map samples, `193,328` true-`dbf` weak-form rows)**: $R^2 = 0.4201$ (up from `0.0106` under perpendicular `bft`), with remaining variance driven by period-2 server velocity ripple and non-linear/constraint-projected separation.
- **Layered benchmark (`run_flocking_benchmark.py`, 18 slices, consistent `world_scale`, 2-tick smoothed original dispersion `speed_cv = 0.0584`, `heading_std = 4.373 deg`)**:
  - `RemakeVelocityCoupled (live)`: `rdf_wasserstein = 6.445`, `nn_dist_wasserstein = 3.018`, `overlap = 1.89%`, `speed_cv_sim = 0.0334` (`err_2tick = 0.0238`), `heading_std_sim = 3.804 deg` (`err_2tick = 1.393 deg`), `centroid_rmse_h10 = 17.937 orig px`, `chatter = 0.01760`.
  - `LegacyPositionPBD (coupling=0)`: `rdf_wasserstein = 6.621`, `nn_dist_wasserstein = 3.019`, `overlap = 1.33%`, `speed_cv_sim = 0.0141` (`err_2tick = 0.0453`), `heading_std_sim = 4.078 deg` (`err_2tick = 1.129 deg`), `centroid_rmse_h10 = 17.830 orig px`, `chatter = 0.01708`.
  - `ContinuousSpringDamper` (un-tuned prototype): `rdf_wasserstein = 31.217`, `nn_dist_wasserstein = 9.723`, `overlap = 2.30%`, `speed_cv_sim = 0.1656` (`err_2tick = 0.1152`), `heading_std_sim = 27.434 deg` (`err_2tick = 27.361 deg`), `centroid_rmse_h10 = 30.126 orig px`, `chatter = 0.03070`.
- **Spawn shootback (`run_spawn_shootback_analysis.py`, 950 clean births across 10 files, exact `Cell.cpp` 60 FPS rendered mVW comparison)**:
  - Summary RMSE (`t = 0..320 ms`): live **`0.778 mVW`** (all N) / **`0.442 mVW`** (`N >= 4`) vs. pre-PR-4 legacy `4.689` / `4.338`.
  - `N=2` (`43` births): `5.742` → **`1.787 mVW`** (`v_ratio RMSE`: `0.183` → **`0.035`**), settled `-11.24` → **`-5.64 mVW`** vs. original `-6.88 mVW`.
  - `N=3..5` (`212` births): `4.822` → **`0.472 mVW`** (`v_ratio RMSE`: `0.277` → **`0.030`**), `0%` backmost.
  - `N=6..10` (`317` births): `4.508` → **`0.343 mVW`** (`v_ratio RMSE`: `0.202` → **`0.022`**), `0%` backmost, exact `+10.37 mVW` entry at `t = 0 ms`.
  - `N=11+` (`378` births): `3.684` → **`0.511 mVW`** (`v_ratio RMSE`: `0.260` → **`0.026`**), `0%` backmost.
  - *Raw wire comparison (`k=0..5`, intentionally offset to compensate for `Cell.cpp` 100 ms lag vs. Remake 0 ms dead-reckoning)*: `spawn_long_offset_rmse = 11.008 orig px eq`, `spawn_v_ratio_rmse = 0.350`.
- **PR 6 Clean Zero-`isSplitting` Benchmark (`run_flocking_benchmark.py`, 48 slices, unity scale)**:
  - `ContinuousSwarm (live PR 6)`: `rdf = 4.855`, `nn = 3.623`, `aspect_ratio = 0.180`, `drift_10t_err = 3.411`, `overlap = 2.70%`, `speed_cv_sim = 0.0212` (`err_2t = 0.0370`), `heading_std_sim = 1.807°` (`err_2t = 2.793°`), `H10 = 7.392 orig px`, `chatter = 0.02080`.
  - `PR5VelocityCoupledPBD`: `rdf = 6.550`, `nn = 5.511`, `aspect_ratio = 37.317`, `drift_10t_err = 5.453`, `overlap = 2.66%`, `speed_cv_sim = 0.0400` (`err_2t = 0.0207`), `heading_std_sim = 3.194°` (`err_2t = 1.607°`), `H10 = 7.393 orig px`, `chatter = 0.02192`.
  - `LegacyPositionPBD (coupling=0)`: `rdf = 6.348`, `nn = 5.474`, `aspect_ratio = 37.600`, `drift_10t_err = 4.892`, `overlap = 1.70%`, `speed_cv_sim = 0.0061` (`err_2t = 0.0521`), `heading_std_sim = 3.791°` (`err_2t = 1.475°`), `H10 = 7.448 orig px`, `chatter = 0.02172`.
  - `ExperimentalSpringDamper`: `rdf = 11.039`, `nn = 5.772`, `aspect_ratio = 29.776`, `drift_10t_err = 25.911`, `overlap = 12.30%`, `speed_cv_sim = 0.3154`, `heading_std_sim = 39.656°`, `H10 = 18.488 orig px`, `chatter = 0.10221`.
