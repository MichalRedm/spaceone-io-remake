# Physics Analysis, Kinematics & Reverse Engineering Framework

This directory contains research scripts, binary telemetry decoders, simulation test harnesses, and automated calibration routines to reverse-engineer and match the **Spaceone.io Remake** C# simulation against authentic gameplay session recordings (`reference/space1-original/server-ansible/record/playback/`).

---

## 📂 Architecture & Tooling

All physics reproduction tooling runs in an isolated `uv` environment (`analysis/pyproject.toml`):

```powershell
uv sync --project analysis
uv run --project analysis pytest analysis/tests -v
uv run --project analysis python -m analysis verify-parity
uv run --project analysis python -m analysis dejitter 2LTLT1~F --max-packets 3000
uv run --project analysis python -m analysis mine-clips --regime spawn_shootback_births --top-k 5
uv run --project analysis python -m analysis twin --recording 2LTLT1~F --start 1:30 --end 1:45 -o recordings/twin_eval
```

```
analysis/
├── pyproject.toml                               # Isolated uv project (numpy, scipy, pytest, plotly)
├── cli.py / __main__.py                         # Unified CLI (`python -m analysis`)
├── core/                                        # Compatibility wrappers delegating to tools.recorder.original_format
├── units/coordinate_scaler.py                   # Explicit ORIGINAL_PX <-> VIEWPORT_NORM <-> REMAKE_UNITS scaler
├── lag/
│   ├── clock_reconstructor.py                   # Paxson lower-convex-hull server tick & variable lag estimator
│   └── observation_operator.py                  # int32 truncation + original 100 ms lerp / remake dead-reckoning
├── telemetry/regime_slicer.py                   # Session-split slicer across 6 canonical physics regimes
├── simulator/                                   # Composable Python fleet simulator mirroring World.StepAt
├── bridge/                                      # Headless C# Game.Engine bridge & 14-scenario Golden-Trace Parity Gate
├── metrics/scorecard.py                         # Layered scorecard (1-step AIC/BIC, W1 RDF/NN, CV, chatter, 60 FPS mVW)
├── identification/                              # Katz/Lukeman force maps, weak-form WSINDy, two-stage optimizer
├── recorder_bridge/digital_twin.py              # Clip miner + Digital Twin .s1rec + ffmpeg hstack/overlay comparator
├── experiments/
│   ├── 01_invariants/                           # Phase 1: absolute invariants (lifetimes, speeds, cooldowns, decay)
│   ├── 02_movement_models/                      # Phase 2: movement model zoo (true dbf inputs & innovation AIC)
│   └── 03_flocking_physics/                     # Phase 3: unified dissection, benchmark & spawn shootback runners
├── tests/                                       # Automated pytest suite (including C# <-> Python parity gate)
└── verify_codebase_map.py                       # Zero-dependency stdlib path checker for codebase_map.md
```

---

## 📦 Binary Playback Protocol & Dataset Specification

The authentic recordings in `reference/space1-original/server-ansible/record/playback/*` are raw WebSocket network capture streams recorded directly on the original game server.

### 1. Frame Structure
Each frame in a `.playback` file consists of a 12-byte header followed by a variable-length binary payload:
```
[ High Timestamp (uint32) | Low Timestamp (uint32) | Payload Length (uint32) ]
[ Payload (N bytes) ... ]
```

### 2. Variable Header & Message Types
The payload begins with a variable-length vbyte header:
- Header bytes containing message sequence markers.
- `0x10`: **World Update** (primary game state packet containing fleets, cells, projectiles, and food).
- `0x11`: **Ping / Heartbeat**.
- `0x12`: **Leaderboard / Scoreboard Update**.

### 3. World Update (0x10) Schema
- `shouldRenderLeader` (uint8) & `(leader_x, leader_y)` (float32).
- `numValidBoids` (uint16), `isDangerZone` (uint8), `cooldownPerc` (float64), `foodForNextBoid` (uint8).
- `numFleets` (uint32) $\to$ List of Fleets:
  - `id` (uint32), `fleetSizeOnServer` (uint16), `(bcx, bcy)` (int32 centroid), `flags` (isDashing bitmask), `selectedSet` (ship skin).
  - List of Cells (Ships and Bullets):
    - `id` (uint32), `x, y` (int32), `velX, velY` (int16), `size` (uint8), `isBullet` (bool).
- `numOtherCells` (uint32) $\to$ List of Food Orbs (`id, x, y, size, color`).
- `borders` $\to$ Arena bounds (`minX, minY, maxX, maxY, deadMinX, deadMinY, deadMaxX, deadMaxY`).

---

## 📊 Empirical Telemetry Ground Truth (Spaceone.io)

Extracted from over **3.8M ship frames**, **413k food orbs**, and **112k laser snapshots** across 41 authentic server sessions:

### 1. Coordinate Space & Arena Geometry
- **Server Tick Interval**: $\Delta t = 40.0\text{ ms}$ ($25\text{ ticks/s}$, $25\text{ Hz}$).
- **Arena Boundaries**: Square domain $[-6324.56, +6324.56]$ (total width/height $= 12,649.11\text{ units} \approx 4000\sqrt{10}$).
- **Danger Zone / Decay Zone**: Starts at $|X|, |Y| \ge 5574.56$ ($750.0\text{ unit}$ safe-to-death margin).

### 2. Physical Hitbox Radiuses
- **Ship Hitbox Radius**: $r_{\text{ship}} = 20\text{ units}$ (Diameter $= 40\text{ units}$).
- **Bullet / Laser Hitbox Radius**: $r_{\text{bullet}} = 30\text{ units}$ (Diameter $= 60\text{ units}$).
- **Food / Fish Radius**: $r_{\text{food}} = 10\text{ units}$ (Diameter $= 20\text{ units}$).

### 3. Empirical Kinematic Lookup Tables

#### Ship Cruise & Dash Speeds vs. Fleet Size ($N$):
| Fleet Size ($N$) | Empirical Cruise ($px/\text{tick}$) | World Speed ($px/\text{s}$) | Dash Speed ($px/\text{s}$) | `BaseThrust[N]` Table Value |
| :--- | :--- | :--- | :--- | :--- |
| **1** | $13.60$ | $340.0$ | $642.7$ | $13.600$ |
| **2** | $13.04$ | $326.0$ | $549.4$ | $11.799$ |
| **3** | $12.04$ | $301.0$ | $509.9$ | $10.857$ |
| **5** | $11.31$ | $282.8$ | $500.0$ | $9.778$ |
| **10** | $10.00$ | $250.0$ | $403.1$ | $8.483$ |
| **20** | $9.22$ | $230.5$ | $325.0$ | $7.359$ |

#### Projectile Lifespan & Velocity Benchmarks (PR 8):
- **Bullet Speed Formula**: Exact empirical integer speed $V_{\text{bullet}}(N) = \operatorname{round}(45 \cdot N^{-0.32})\text{ orig px/tick}$ (`Hook.Default.ShotThrust[0..100]`, verified via `analysis/experiments/01_invariants/bullet_speeds/run_bullet_speed_benchmark.py`: multi-packet unbiased RMSE `0.0051 orig px/tick` / `0.0693 mVW/s`, held-out test `41/42` exact integer matches, `0.0 px` upward range jumps).
- **Cruise Ratio**: $v_{\text{bullet}} / v_{\text{ship}} \approx 2.0\times - 3.12\times$.
- **Bullet Lifespan ($\tau_{\text{life}}$)**: Sublinear table `Hook.BulletLifeTable[N]` ($N=1: 1560\text{ ms}, N=3: 1840\text{ ms}, N=10: 2240\text{ ms}, N=20: 2640\text{ ms}, N=45: 3040\text{ ms}$), with continuous fallback $\tau = 1985 + 25 \cdot N\text{ ms}$.
- **Shot Cooldown ($\tau_{\text{cooldown}}$)**: Discrete formula $K(N) = 13 + N - \lfloor \frac{N+4}{10} \rfloor\text{ ticks}$ ($\tau = K(N) \cdot 40\text{ ms}$), verified across 4,467 cooldown cycles and 36,389 frames (100.00% exact match). ($N=1: 560\text{ ms}, N=3: 640\text{ ms}, N=5,6: 720\text{ ms}, N=10: 880\text{ ms}, N=20: 1240\text{ ms}, N=50: 2320\text{ ms}$).

---

## 🧠 Key Findings & Architectural Conclusions

### Why Simultaneous Macro-Rescaling Failed
1. **Coupled Physics & Drag Mechanics**:
   In Daud.io-based engines, a ship's velocity is not set directly; it is the steady-state equilibrium of thrust and continuous drag:
   $$v_{\text{terminal}} = \frac{T \cdot \text{Drag}}{1 - \text{Drag}}$$
   When attempting to rescale world coordinates, zoom, sprite sizes, and speed simultaneously, modifying thrust multipliers or drag constants produced compounding side-effects:
   - Increasing drag made turn arcs too sharp and snapped heading unnaturally.
   - Adjusting converters without accounting for camera FOV distorted visual speed across screen pixels.
   - Bullets (which set velocity directly) became disconnected from ship momentum, causing boosted ships to outrun their own fire or triggering premature mid-air explosion animations.

2. **Verified Discrete Fixed-Timestep Kinematics (Not Pure Drag)**:
   Original Spaceone was built in Rust/C++ compiled to WebAssembly at a fixed 25 Hz (`40 ms`) tick. Empirical analysis confirmed that ship movement uses heading-oriented kinematic velocity with bounded turn rates and speed-dip rather than pure exponential drag damping.

---

## 🎯 Reverse-Engineering Roadmap & Current Status

Physics reconstruction progresses in strict isolated stages using the Hybrid Dual-Engine framework (`Game.Engine --physics-sim` + composable Python `analysis/` spine + Digital Twin `.s1rec` / MP4 comparison):

```
[ Phase 1: Absolute Invariants ] ➔ [ Phase 2: Core Movement Model ] ➔ [ Phase 3: Fleet & Follower Dynamics ] ➔ [ Phase 4: Viewport & Pacing ]
```

### Phase 1: Absolute Invariants (Easiest, Absolute Units) — DONE
- **Bullet Lifespan & Range**: Calibrated to discrete empirical table `Hook.BulletLifeTable[N]` ($1560\text{ ms} - 3040\text{ ms}$) verified across 27,127 full shots (`analysis/datasets/bullet_lifetime_experiment_results.json`).
- **Bullet Speeds (PR 8)**: Calibrated to `round(45 * N^-0.32)` orig px/tick (`Hook.CalculateShotThrust`), verified via `run_bullet_speed_benchmark.py` (`0.0051 orig px/tick` multi-packet RMSE, `0.0 px` upward range jump over `N=1..50`).
- **Cooldown Times**: Calibrated to exact discrete formula $K(N) = 13 + N - \lfloor \frac{N+4}{10} \rfloor\text{ ticks}$ ($\tau = K(N) \cdot 40\text{ ms}$) verified across 4,467 cooldown events (`analysis/datasets/shot_cooldown_experiment_results.json`).
- **Tick Frequency**: Fixed 25 Hz ($40\text{ ms}$) protocol synchronization.

### Phase 2: Core Movement Model (Model B) — CALIBRATED & PARITY-VERIFIED (PR 5)
- Single-ship and multi-ship cruise (`BaseThrust[1..100]`), unity viewport converters (`BaseThrustConverter = 0.0020032`, `ShotThrustConverter = 0.0013021`, ratio `0.999997`), fleet-size turn rate (`Hook.CalculateTurnRate`, `TurnRate = 0.150`, `TurnRateMulti = 0.315`, `TurnRateRampHalfN = 1.5`), and `SpeedDip = 0.300` are implemented in `Game.Engine` and mirrored in `analysis/simulator/` with `< 1e-3` C# ↔ Python golden-trace parity across 14 canonical scenarios.
- `run_movement_benchmark.py` verifies unbiased `|dx|/5` cruise RMSE (`0.4485 → 0.0973 orig px/tick`) and held-out 15-tick turning rollout `H15` (`39.53 → 19.77 orig px` after PR 6 momentum conservation; PR 5 initial snapshot was `39.30 → 19.92`).
- `run_boost_split_benchmark.py` verifies PR 7 linear aim-projection split selection (`95.95%` ship / `84.56%` exact pre-split `t0-1`, `0/1587` ring-cut candidates), held-out boost rollouts (`H10: 69.85 → 43.14 orig px`, `H25: 86.68 → 76.08 orig px`), `DragAbandoned = 0.975`, anisotropic abandon noise (`0.033`, lateral ratio `0.48`), and the `1040 ms` cooldown floor.
- `compare_trajectories.py` and `model_tuner.py` drive rollouts from server-latched true `dbf` unit aim direction (with optional `--input-mode bft` legacy comparison; note `bft` is the `90°`-perpendicular front bar, NOT cursor offset).

### Phase 3: Fleet Swarm & Follower Dynamics — CALIBRATED (PR 6 & PR 7)
- De-jittered clock reconstruction (`analysis/lag/`), zero-`isSplitting` regime slicing (`analysis/telemetry/`), layered game-feel scorecards (`analysis/metrics/`), Katz/Lukeman anisotropic force maps + WSINDy identification (`analysis/identification/`), and Digital Twin side-by-side MP4 comparison (`analysis/recorder_bridge/`) are in place.
- Velocity-coupled flocking (PR #149), exponential EMA spawn shootback ringdown (PR #150), momentum-conserving continuous swarm solver (PR #153), and boost/split/abandon-dispersion calibration + `#152` fallbacks (PR 7) are complete.

### Phase 4: Viewport, Camera & Visual Pacing — RESOLVED
- Alive-player camera zoom was verified constant `1.0` in `GameRendering.cpp:394-395` (PR #147), matching the remake's `zoom = 1000`.
- The Phase 4 `1.20×` velocity/viewport mismatch was resolved in PR 5 by refitting `BaseThrust[1..100]` and restoring unity converters (`BaseThrustConverter = 0.0020032`, `ShotThrustConverter = 0.0013021`).
- Ship visual sprite scale was calibrated from `3.1`/`2.8`/`2.2` to `2.81` (`28.10 mVW` vs original `Cell.cpp` `28.134 mVW`, `-0.12%`) in PR 8.
