# Physics and Kinematic Simulation Model

## 1. Kinematic Equations of Motion & Timestep

The authoritative C# simulation runs a fixed-rate tick loop with **$\Delta t = 40.0\text{ ms}$** ($25\text{ ticks/s}$, $25\text{ Hz}$), matching the original Spaceone.io server.

### Authoritative Kinematic Turning Model (`Ship.cs`, `Hook.cs`)
Entity movement is governed by **bounded angular turn-rate kinematics with cruise speed clamping, dynamic turn speed dip, and 3-phase rocket boost**:

1. **Angular Steering Deviation**:
   $$\theta_{\text{target}} = \operatorname{atan2}(u_y, u_x)$$
   $$\theta_{v, t} = \operatorname{atan2}(v_{y, t}, v_{x, t})$$
   $$\Delta\theta_t = \operatorname{wrap}_{[-\pi, \pi]}(\theta_{\text{target}} - \theta_{v, t})$$

2. **Turn Rate Limit (Fleet-Size Dependent, `Hook.CalculateTurnRate`)**:
   $$\Delta\theta_{\text{clamped}} = \operatorname{clamp}(\Delta\theta_t, -\omega_{\max}(N), +\omega_{\max}(N))$$
   $$\theta_{v, t+1} = \theta_{v, t} + \Delta\theta_{\text{clamped}}$$
   where during cruise:
   $$\omega_{\max}(N) = \begin{cases}
   \omega_{\text{base}}, & N \le 1 \text{ or } \omega_{\text{multi}} \le 0 \\
   \omega_{\text{base}} + (\omega_{\text{multi}} - \omega_{\text{base}}) \cdot \frac{N - 1}{(N - 1) + N_{1/2}}, & N > 1
   \end{cases}$$
   with `TurnRate` ($\omega_{\text{base}} = 0.150\text{ rad/tick}$), `TurnRateMulti` ($\omega_{\text{multi}} = 0.315\text{ rad/tick}$), and `TurnRateRampHalfN` ($N_{1/2} = 1.5$), giving $N=1: 0.150$, $N=2: 0.216$, $N=6: 0.277$, $N=20: 0.303\text{ rad/tick}$. During boost, `Hook.CalculateBoostTurnRate(N)` ramps smoothly from `BoostTurnRate` ($0.040\text{ rad/tick}$ at $N=1$) toward `BoostTurnRateMulti` ($0.084\text{ rad/tick}$) with half-point `TurnRateRampHalfN` ($1.5$), linearly interpolating back to $\omega_{\max}(N)$ in Phase 3.

3. **Cruise Speed & Dynamic Speed Attenuation**:
   $$s_{t+1} = V_{\text{cruise}}(N) \cdot \left(1.0 - c_{\text{dip}} \cdot \frac{|\Delta\theta_t|}{\pi}\right)$$
   where $c_{\text{dip}} = 0.300$ (`Hook.SpeedDip`, finite-clamped to $[0, 0.95]$; max $30.0\%$ speed dip on complete $180^\circ$ U-turn).

4. **3-Phase Kinematic Boost Envelope ($T_{\text{boost}} = 25\text{ ticks} = 1000\text{ ms}$, PR 7)**:
   $$V_{\text{peak}}(N_{\text{post}}) = 56.50 \cdot N_{\text{post}}^{-0.195} \cdot \text{BaseThrustConverter} \cdot \text{MaxMomentumCoefficient} \cdot (1 - \text{Burden})$$
   *(Power-law peak via `Hook.CalculateBoostPeak`, legacy log fallback when `BoostPeakExponent <= 0`.)*
   $$s(t, N_{\text{post}}) = \begin{cases}
   V_{\text{cruise}}(N) + \left(V_{\text{peak}} - V_{\text{cruise}}(N)\right) \cdot \left(\frac{t + 1}{5}\right), & 0 \le t \le 4 \quad (0 - 160\text{ ms, Immediate Surge Ramp}) \\
   0.735 \cdot V_{\text{peak}}, & 5 \le t \le 9 \quad (200 - 360\text{ ms, Sustained Burn}) \\
   V_{\text{cruise}}(N) + \left(0.735 \cdot V_{\text{peak}} - V_{\text{cruise}}(N)\right) \cdot \left(1 - \frac{t - 9}{15}\right)^{1.35}, & 10 \le t \le 24 \quad (400 - 1000\text{ ms, Convex Deceleration})
   \end{cases}$$
   - **Immediate click-tick surge**: `BoostImmediateSurge = true` matches original `Cell.cpp:9` (`ACCELERATION_END = MAX_DASH_TICKS / 5 = 5`) so `k = 0` already surges `+20%` of `(V_peak - V_cruise)`.
   - **Fleet-size boost turn rate**: `Hook.CalculateBoostTurnRate(N)` ramps smoothly from `BoostTurnRate = 0.040f` (`N=1`) toward `BoostTurnRateMulti = 0.084f` using `TurnRateRampHalfN = 1.5f`, linearly interpolating back to `CalculateTurnRate(N)` across Phase 3.
   - **Linear aim-projection split rule (`BoostSplitUseAimProjection = true`)**: Abandons the rearmost `floor(N/2)` ships ordered ascending by `dot(pos_i - splitCenter, aimDir)` (equivalent to cursor at infinite distance along the aim ray), preventing artificial ring-cuts when the cursor is inside the fleet.
   - **Boost cooldown floor**: `BoostCooldownTimeM = 0.0f`, `BoostCooldownTimeB = 1000.0f` yields an exact `26-tick = 1040 ms` floor under strict `World.Time > BoostCooldownTime` (matching 85 observed chain-boosts at `dt = 26`, 0 at `dt <= 25`).

   - **Client Visual Synchronization (`renderedObject.ts`, `ship.ts`, `emitters.json`)**:
     - *Phase 1 ($0 - 160\text{ ms}$)*: Particle sprite (`particle_ship_*`) displayed at full alpha ($1.0$), dash trail suppressed ($\alpha = 0.0$), bullet emitter idle.
     - *Phase 2 ($160 - 360\text{ ms}$)*: Steady dash trail with flame flicker, particle sprite active ($1.0$), bullet particles streamed along dash trail at lower frequency than bullets ($f = 0.08\text{ s}$ vs $0.05\text{ s}$).
     - *Phase 3 ($360 - 1000\text{ ms}$)*: Dash trail and particle sprite smoothly fade out ($1.0 \to 0.0$) over the 640ms deceleration phase, ending synchronously with the authoritative server boost.
     - *Fleet Growth & Group Synchronization*: New ships joining during boost or invulnerability inherit `groupBoostTimes`, `groupBoostEndTimes`, and `groupInvulnerableTimes` so visual phases, blinking, and overlay decays match across all fleet ships in lockstep.
     - *Invulnerability + Boost Composition*: When boosting while invulnerable, dash trails remain continuous while hull and aura pulse between full opacity and translucent phantom ($\alpha = 0.25$), with composite aura blending $\alpha = \max(\alpha_{\text{boost}}, \alpha_{\text{invuln}})$.

5. **Velocity Vector & Position Update**:
   $$\vec{v}_{t+1} = s_{t+1} \begin{bmatrix} \cos(\theta_{v, t+1}) \\ \sin(\theta_{v, t+1}) \end{bmatrix}$$
   $$\vec{p}_{t+1} = \vec{p}_t + \vec{v}_{t+1} \cdot \Delta t$$

---

## 2. Empirical Ground-Truth Findings (From 41 Binary Playback Sessions)

Extracted from over **3.8M ship frames**, **413k food orbs**, and **112k laser snapshots** (`reference/space1-original/server-ansible/record/playback/*`):

### Coordinate Space & Arena Geometry
- **Domain**: Square domain $[-6324.56, +6324.56]$ (total width/height $= 12,649.11\text{ units} \approx 4000\sqrt{10}$).
- **Danger Buffer**: Starts at $|X|, |Y| \ge 5574.56$ ($750.0\text{ unit}$ margin to outer boundary).
- **Physical Radiuses**: Ship hitbox radius $r_{\text{ship}} = 20\text{ units}$, Bullet radius $r_{\text{bullet}} = 30\text{ units}$, Food radius $r_{\text{food}} = 10\text{ units}$.

### Measured Velocity Profile vs. Fleet Size ($N$)
*(PR 5 `BaseThrust[N]` values below; historical pre-PR-5 values were `13.600, 11.799, 10.857, 9.778, 8.483, 7.359`.)*
| Fleet Size $N$ | Empirical Cruise ($px/\text{tick}$) | World Speed ($px/\text{s}$) | Dash Speed ($px/\text{s}$) | `BaseThrust[N]` Table Value |
| :--- | :--- | :--- | :--- | :--- |
| **1** | $14.37$ | $359.3$ | $642.7$ | $14.430$ |
| **2** | $13.81$ | $345.3$ | $549.4$ | $14.190$ |
| **3** | $12.98$ | $324.5$ | $509.9$ | $13.000$ |
| **5** | $11.56$ | $289.0$ | $500.0$ | $11.607$ |
| **10** | $9.93$ | $248.3$ | $403.1$ | $10.012$ |
| **20** | $8.53$ | $213.3$ | $325.0$ | $8.498$ |

### Projectile Velocity, Lifespan & Cooldown
- **Empirical Velocity Law (PR 8)**: Original server computes exact integer projectile speed $V_{\text{bullet}}(N) = \operatorname{round}(45 \cdot N^{-0.32})\text{ orig px/tick}$ (`Hook.Default.ShotThrust[0..100]`, fallback helper `Hook.CalculateShotThrust(N)`). Across 17 archived recordings (`111,676` unique bullets, `822` multi-packet tracks with $\Delta\text{bl} \ge 3$), unbiased multi-packet RMSE is `0.0051 orig px/tick` (`0.0693 mVW/s`, down from `5.2057 orig px/tick` / `67.7869 mVW/s` pre-PR-8), held-out test-split fresh-bullet corrected RMSE is `0.1313 orig px/tick` (`41/42` exact integer matches, `wRMSE = 0.0615`), zero velocity inheritance (`slopes ≈ 0.000`), and dashing == cruising (`median delta = 0.0272 orig px/tick`). Paired with `Hook.BulletLifeTable[N]`, bullet range $R(N) = V_{\text{bullet}}(N) \cdot (\text{BulletLifeTable}[N] / 40)$ is **strictly monotonically non-increasing** over $N = 1 \dots 50$ (`max upward jump = 0.0 px`, vs `82.86 px` pre-PR-8).
- **Speed Ratio Model**: $R(N) = \frac{V_{\text{bullet}}(N)}{V_{\text{ship}}(N)} \approx 2.0\times - 3.12\times$ across fleet sizes (`N=1: 3.12×`, `N=2: 2.54×`, `N=5: 2.33×`, `N=10: 2.20×`, `N=20: 2.00×`).
- **Unity Viewport Scale Factor Invariant (PR 5)**: `Hook.BaseThrustConverter = 0.0020032f` and `Hook.ShotThrustConverter = 0.0013021f` guarantee $\text{ShotThrustConverter} \times 10 \approx \text{BaseThrustConverter} \times 6.5 = 0.013021$ and $\text{BaseThrustConverter} \times 6.5 \times 40 = 0.520832 \approx 1000 / 1920$ (converter-to-viewport ratio `0.999997`).
- **Lifespan**: Empirical sublinear table `Hook.BulletLifeTable[N]` ($N=1: 1560\text{ ms}, N=3: 1840\text{ ms}, N=10: 2240\text{ ms}, N=20: 2640\text{ ms}, N=45: 3040\text{ ms}$), with linear regression fallback $\tau_{\text{life}} = \text{BulletLifeB} + \text{BulletLifeM} \cdot N = 1985\text{ ms} + 25\text{ ms} \cdot N$.
- **Cooldown**: Exact empirical discrete closed-form formula $K(N) = 13 + N - \lfloor \frac{N+4}{10} \rfloor \text{ ticks}$ ($\tau_{\text{cooldown}} = K(N) \cdot 40\text{ ms}$), verified across 4,467 cooldown cycles and 36,389 step frames (100.00% exact match). ($N=1: 560\text{ ms}, N=3: 640\text{ ms}, N=5,6: 720\text{ ms}, N=10: 880\text{ ms}, N=20: 1240\text{ ms}, N=50: 2320\text{ ms}$).

### Abandoned Ships & Fleet Splitting (`Hook.AbandonedShipLifespan`, `Hook.DragAbandoned`, `Hook.AbandonNoiseVelocity`, `Hook.AbandonNoiseLateralRatio`, `Hook.AbandonNoiseRotation`)
- **Empirical Invariant**: Extracted across 3,147 split ship trajectories (`analysis/datasets/abandoned_ship_experiment_results.json`) and 1,587 clean splits / 4,421 8-tick drag tracks (`run_boost_split_benchmark.py`).
- **Persistence Model**: When a fleet dashes/splits (opcode `0x19`), abandoned ships (`isSplitting`, flag 8) lose active engine thrust and drift with linear and angular damping (`DragAbandoned = 0.975f`).
- **Deceleration Dynamics**:
  - In the original game, abandoned ships experience no immediate momentum drop (instantaneous speed ratio = 1.0000 across 5,923 events). Continuous deceleration is governed solely by `DragAbandoned = 0.975f` (unbiased 8-tick empirical decay median: `0.9753` across `4,421` tracks).
- **Noise & Dispersion (PR 7 Anisotropic Calibration)**:
  - `Hook.AbandonNoiseVelocity = 0.033f` with `Hook.AbandonNoiseLateralRatio = 0.48f`: Applies uniform ship-velocity-aligned longitudinal + lateral dispersion (`dLon` in `[-A, +A]`, `dLat` in `[-r*A, +r*A]`) reproducing the longitudinal-dominated spread and natural `N`-scaling of original Spaceone.io (`lon_std > lat_std`, `CV_4t` rising with `N`). Setting `AbandonNoiseVelocity <= 0` disables noise cleanly for deterministic parity testing.
  - `Hook.AbandonNoiseRotation = 0.0004f`: Applies bimodal angular spin ($0.25 R + 0.75 R \cdot U(0,1)$ with random sign $\pm 1$) matching original WASM client bounds ($0.06 - 0.24\text{ rad/s}$), which decays to 0 alongside linear momentum under `DragAbandoned`.
- **Expiration Dynamics**:
  - Abandoned ships do **not** automatically expire after a fixed timeout in the original game; undisturbed instances survived continuously for $67+\text{ s}$ and several minutes as long as the owner was alive.
  - Destruction triggers: (1) Creator fleet / owner death ($100\%$ immediate deletion), (2) projectile collision damage, or (3) active viewport de-synchronization.
### Danger Zone & Fleet Decay Invariants (`Hook.OutOfBoundsDecayStart`, `Hook.OutOfBoundsDecayInterval*`, `Hook.OutOfBoundsDeathLine`)
- **Empirical Invariants**: Extracted across 41 WebSocket playback recordings (`analysis/experiments/01_invariants/danger_zone_decay/measure_danger_zone_decay.py` and `analysis/datasets/danger_zone_decay_results.json`).
- **Decay Start Latency**: Constant **$3000\text{ ms}$ ($87\text{ server ticks}$)** delay after entering the danger zone ($|x| > 5574.55$ or $|y| > 5574.55$) before the first ship begins decaying ($\mu = 3003.0\text{ ms}, \sigma = 33.3\text{ ms}$).
- **Decay Ordering**: **FIFO (First-In, First-Out)**. The oldest ships (lowest ID, earliest join time, index 0 of the active fleet `Ships[0]`) decay first, while newer ships gained from combat survive longer.
- **Decay Interval Dynamics**: Variable, inversely proportional to penetration depth into the danger zone ($R^2 = 0.921$):
  $$\Delta t_{\text{interval}}(u) = \max\Big(300\text{ ms}, \; 2000\text{ ms} - 1700\text{ ms} \times u\Big)$$
  where $u = \text{depth} / \text{DangerZoneWidth} \in [0, 1]$ with $\text{DangerZoneWidth} = 750.0\text{ units}$. Near the safe perimeter ($u \to 0$), ships decay every $\approx 2000\text{ ms}$, accelerating to $300\text{ ms}$ upon deep penetration.
- **Hard Outer Map Boundary Collision**: The outer perimeter at $\pm 6324.55$ ($750\text{ units}$ past the danger line) constitutes a fatal boundary. Any ship crossing this threshold dies instantly on the exact tick of contact.

---

## 3. Reverse-Engineering Insights & Architectural Decisions

### Why Macro-Rescaling & Drag Tuning Were Reverted
1. **Coupling Dilemma in Continuous Drag**:
   In continuous drag systems, velocity is governed by $v_{\text{terminal}} = \frac{T \cdot \text{Drag}}{1 - \text{Drag}}$. Modifying `Drag` to tune turn radius simultaneously alters top speed, acceleration time, and follower spring dynamics. Attempting to tune drag, thrust, camera FOV, and sprite dimensions simultaneously created uncontrollable side-effects and broke visual proportions.
2. **Underlying Physics May Not Be Pure Drag**:
   Original Spaceone was compiled from Rust/C++ to WebAssembly. The true motion model may be a direct kinematic step (constant speed with bounded angular turning rates) rather than exponential drag damping.

---

## 4. Step-by-Step Reverse-Engineering Strategy

Future physics tuning will follow a modular, isolated sequence:

1. **Phase 1: Absolute Invariants (Completed)**:
   - **Bullet Lifetimes ($\tau_{\text{life}}$)**: [DONE] Fully calibrated to discrete empirical table `Hook.BulletLifeTable[N]` ($1560\text{ ms} \dots 3040\text{ ms}$) verified across 27,127 full trajectories from 41 playback sessions.
   - **Firing Cooldowns ($\tau_{\text{cooldown}}$)**: [DONE] Fully calibrated to exact discrete integer formula $K(N) = 13 + N - \lfloor \frac{N+4}{10} \rfloor \text{ ticks}$ ($\tau = K(N) \cdot 40\text{ ms}$) verified across 36,389 step frames from 41 playback sessions.
   - **Server Timestep ($\Delta t$)**: Authoritative fixed 25Hz ($40.0\text{ ms}$).
2. **Phase 2: Single-Ship Motion Model Identification**:
   - Isolate single-ship ($N=1$) turn and straight trajectories from playback data.
   - Benchmark discrete drag vs. kinematic heading velocity models to determine the true underlying motion equation before tuning multi-ship parameters.
3. **Phase 3: Fleet Swarm & Formation Dynamics (Calibrated & Open Research)**:
   - **Model**: Momentum-conserving continuous spring-dashpot-alignment-cohesion swarm solver (`Flocking.RelaxationContinuous`, PR 6) with legacy PBD fallback (`RelaxationLegacyPBD`).
   - **Momentum-Conserving Continuous Swarm Solver (`Hook.cs`, `Flocking.cs`, `Ship.cs`, `Fleet.cs`) — PR 6**: When `Hook.FlockContinuousSolver` is `true` (default) and `FlockVelocityCoupling > 0.0001f`, `Flocking.Relaxation` executes a single-pass, zero-allocation (`stackalloc` for `N <= 128`) continuous solver combining:
     - *Smooth pairwise repulsion* (`FlockSolidDiameter = 15.2f` Remake units $\approx 29.2\text{ orig px}$, `FlockPushStiffness = 0.35f`, local 5% cursor modulation).
     - *Radial contact dashpot damping* (`FlockContactDamping = 0.15f`, opposing closing velocity inside `FlockSolidDiameter`).
     - *Local neighbor velocity alignment* (`FlockAlignmentWeight = 0.20f`, `FlockAlignmentRadius = 23.4f` Remake units $\approx 45\text{ orig px}$).
     - *Saturating centroid cohesion* (`FlockCohesionWeight = 0.030f`, `FlockCohesionDistance = 18.0f` half-saturation scale, `N >= 3` settled ships).
     - *Exact Newton's 3rd Law zero-mean* subtracted across settled ships (internal forces conserve fleet centroid momentum; external cursor compaction pull is not zero-meaned).
     - *Reduced lateral pinching*: `FlockMaxConvergenceAngle = 0.015f` (down from `0.08f`) and `FlockVelocityDamping = 0.55f` (up from `0.30f`). Setting `FlockContinuousSolver = false` preserves the legacy multi-iteration Jacobi PBD fallback (`RelaxationLegacyPBD`).
   - **In-Flock Velocity Variance & Abandoned Dispersion Discovery**:
     - *Telemetry Invariant*: Cruising fleets exhibit an internal heading standard deviation of $\sigma = 5.46^\circ$ ($95\text{th percentile} = 14.14^\circ$). Ships naturally possess non-parallel velocity vectors due to continuous internal swarm forces (`analysis/experiments/03_flocking_physics/measure_in_flock_velocity_variance.py`).
     - *Dispersion Mechanics*: Natural dispersion upon abandonment in original Spaceone is directly explained by this inherent velocity variance, indicating that synthetic `Hook.AbandonNoiseVelocity` is an artifact of zero-variance parallel kinematics.
     - *Coupling Failure Mode*: Direct per-tick coupling of discrete PBD displacement into continuous `AngleMovement` induces high-frequency chatter/jitter due to alternating relaxation oscillations, necessitating deeper continuous multi-body modeling.
   - **Future Research Directives (Advanced Model Optimization)**:
     - Formulate a continuous, smoothed multi-body swarm model (e.g. continuous spring-damper separation or low-pass filtered momentum integration) to capture the authentic $5.5^\circ$ in-flock variance without discrete chatter.
     - Apply trajectory loss minimization or ML parameter inversion against raw telemetry to concurrently tune separation stiffness, cohesion, and turn damping, paving the way to retire `AbandonNoiseVelocity`.
   - **Unified Turn Direction Synchronization**: Authoritative fleet turn sign ($\text{sign}(\Delta\theta_{\text{fleet}})$) enforces uniform angular sweep on sharp / near-$180^\circ$ U-turns ($|\Delta\theta| > 150^\circ$), completely preventing symmetry-breaking fleet splitting.
   - **Spawn "Shootback", Dead-Reckoning Lead & Lateral PBD Isolation (`Hook.cs`, `Fleet.cs`, `Ship.cs`, `Flocking.cs`)**: Newly spawned ships joining an existing fleet (`Ships.Count > 0`) spawn with zero random box jitter (`ShipAddRadius` applies only to initial `Ships.Count == 0` fleet spawns) at the arithmetic centroid plus a dead-reckoning forward lead $\beta \cdot \mathbf{V}_{\text{fl}} \cdot \text{StepTime}$ (`World.Hook.StepTime > 0 ? World.Hook.StepTime : 40`, default $40\text{ ms}$) via `Hook.ShipSpawnForwardLead` ($1.70\text{f}$), initial velocity `Hook.ShipAddMomentumMultiplier` ($0.05\times$), wrapped heading `MathF.Atan2(avgMomentum.Y, avgMomentum.X)`, and `SpawnTicksRemaining = Hook.ShipSpawnRampTicks` ($7$ ticks / $280\text{ ms}$). Direct inspection of `reference/space1-original/client/wasm-src/Cell.cpp` (`INTERP_TIME = 100 ms`, recursive EMA) shows settled original ships visually trail wire coordinates by $2.5\text{ ticks}$, whereas newborns initialize at `m_fOld = m_fNew = pos(0)` ($0\text{ ms}$ lag), popping into the front half (`+8.94` to `+12.37 mVW`) and sweeping back geometrically. Because the remake client forward dead-reckons (`interpolator.ts`, $0\text{ ms}$ lag), `Ship.Think()` applies an exponential EMA ramp $1 - (1 - m_0) \cdot r^{k+1}$ using `Hook.ShipSpawnRampDecay` ($0.56\text{f}$; falls back to legacy 2-phase smoothstep + `ShipSpawnCatchupMultiplier` $1.0\text{f}$ when `ShipSpawnRampDecay <= 0` or `>= 1`), floors the velocity-coupled flock impulse cap at `baseCruiseSpeed` while spawning (`wasSpawning`), and adds a deterministic anti-symmetric perpendicular tie-breaker for collinear overlaps (eliminating the `N=1->2` backward cliff). Across `950` clean births (`10` recordings), 60 FPS rendered `mVW` RMSE drops from `4.689` → **`0.778 mVW`** (`N >= 4`: `4.338` → **`0.442 mVW`**, `N=6..10`: **`0.343 mVW`**, `v_ratio RMSE = 0.022`, `0%` backmost for `N >= 3`). While `SpawnTicksRemaining > 0`, `Flocking.Relaxation` skips cursor compaction and straggler cohesion for spawning ships, attenuates pairwise PBD push onto settled ships by `Hook.ShipSpawnSettledPushScale` ($0.0$ by default), and strips longitudinal projection along `FleetMomentum` on newborns.
   - **Straggler Cohesion ($D_{\text{coh}}, w_{\text{coh}}$)**: Soft inward pull for ships separated beyond $D_{\text{coh}} = 80.0\text{ px}$ with $w_{\text{coh}} = 0.0056$.
   - **Collision Rate**: Reduced from $66.9\%$ (baseline) and $29.0\%$ (angular Boids) down to $3.2\%$ in 25-step turning rollouts (`analysis/datasets/flocking_model_benchmark_results.json`).
4. **Phase 4: Global Game Pacing & Viewport Alignment (Resolved in PR 5)**:
   - **Why the Previous $1.20\times$ Discrepancy Occurred**: The legacy `BaseThrust[N]` table (`13.60 * N^(-0.205)`) was ~6% low at `N=1` and ~16–20% low for `N=2..30`, which caused Phase 4 to bump `BaseThrustConverter` `0.0020 → 0.0024` (making `N=1` `+13.4%` too fast at `212.2` vs `187.1 mVW/s` and splitting velocity vs. spatial scale by `1.198×`).
   - **Unity Calibration (`Hook.cs`)**: PR 5 refits `BaseThrust[1..100]` to unbiased `|dx|/5` straight cruise across 17 archived recordings (`[1]=14.430f, [2]=14.190f, [3]=13.000f`, `[n]=19.2263*(n+1.70)^(-0.2653)` for `n=4..100`) and sets `BaseThrustConverter = 0.0020032f` and `ShotThrustConverter = 0.0013021f` (unity ratio `0.999997`). `ShotThrust[0..100]` (+ `49.12f` fallback) and the historical pre-PR-7 `BoostPeakBase`/`BoostPeakSlope` (`48.07f`/`5.99f`) were rescaled by `1.198×` to keep Remake-unit bullet and boost speeds unchanged (boost curves were subsequently calibrated in PR 7).

---

## 5. Calibration History & Remaining Empirical Findings

The following quantitative findings were uncovered using the `analysis/` physics reproduction framework across PRs 1–4 (`fix/analysis-zoom-and-hardening`, `fix/analysis-dbf-steering-vector`, `tune/flocking-radii-and-velocity-coupling`, `tune/spawn-shootback-ringdown`):

1. **Semi-Implicit Euler Proof (Velocity-Coupled Flocking Implemented in PR 3)**:
   - Across `114,561` close-neighbor ship frames ($d_{\min} < 26\text{ px}$) vs. `18,925` far-neighbor frames ($d_{\min} > 38\text{ px}$), the residual $\|(\mathbf{x}_k - \mathbf{x}_{k-1}) - \mathbf{v}_k\|_2$ has identical percentiles `[P50=1.000, P75=1.000, P90=1.414, P95=1.414, P99=1.414]` (strictly bounded by `int32` wire truncation $\sqrt{2}$).
   - Live `Flocking.cs` now routes displacement through velocity (`FlockVelocityCoupling = 1.0f`, `Damping = 0.30f`, `MaxImpulseRatio = 0.40f`) with zero position teleport.
   - Fresh `run_flocking_dissection.py` (`4` files, `109` slices, `725,271` force-map samples, `193,328` true-`dbf` weak-form rows) yields linear isotropic WSINDy $R^2 = 0.4201$ (jumping from `0.0106` once the swapped `bft`→`dbf` bug was fixed), with the remaining variance driven by period-2 server velocity ripple and non-linear/constraint-projected separation.
2. **Exponential EMA Spawn Shootback Ringdown (Calibrated in PR 4 to `Cell.cpp` 60 FPS Rendering)**:
   - Across `950` clean cruising births (`10` recordings), exact `Cell.cpp` recursive EMA rendering (`INTERP_TIME = 100 ms`) shows newborns popping in near the front half (`+12.37 mVW` at `N=2`, `+11.82` at `N=3..5`, `+10.37` at `N=6..10`, `+8.94` at `N=11+`) and sweeping backward along $v_{\text{rend}}(k) \approx 1 - 0.56^k$.
   - Live C# Remake (`ShipSpawnForwardLead = 1.70f`, `ShipAddMomentumMultiplier = 0.05f`, `ShipSpawnRampDecay = 0.56f`, `ShipSpawnRampTicks = 7`, `ShipSpawnCatchupMultiplier = 1.0f`) achieves **60 FPS rendered `mVW` RMSE = `0.778` (all N) / `0.442` (`N >= 4`)** vs. pre-PR-4 legacy `4.689` / `4.338` (`N=2`: `5.742` → `1.787`, `N=3..5`: `4.822` → `0.472`, `N=6..10`: `4.508` → `0.343`, `N=11+`: `3.684` → `0.511`, `0%` backmost for `N >= 3`).
   - *Wire vs. Rendered Trade-off*: Because Remake uses forward dead-reckoning (`0 ms` lag) while original `Cell.cpp` lags settled ships by `2.5` ticks, raw server-wire curve error is intentionally higher (`spawn_long_offset_rmse = 11.008 orig px eq`, `spawn_v_ratio_rmse = 0.350`) to match what players actually see on screen.
3. **Internal Swarm Velocity Dispersion — Partially Closed by Live Velocity-Coupled Flocking (PR 3)**:
   - Raw original `0x10` wire packets include a `±2.0 px/tick` period-2 velocity ripple (`lag-1 autocorr = -0.578`, `lag-2 = +0.848`) that the original WASM client's `INTERP_TIME = 100 ms` low-pass filtered on screen; 2-tick smoothed original dispersion on the 18-slice true-`dbf` benchmark is `speed_cv_orig_2tick = 0.0584` and `heading_std_orig_2tick = 4.373°`.
   - Live `RemakeVelocityCoupled` (`FlockVelocityCoupling = 1.0f`, `Damping = 0.30f`, `MaxImpulseRatio = 0.40f`, scaled radii `37.5f`/`0.25f`/`62.5f`) improves `rdf_wasserstein` from `6.621` → **`6.445`**, cuts `speed_cv_abs_error_2tick` from `0.0453` → **`0.0238`** (`speed_cv_sim = 0.0334` vs. legacy `0.0141`), and preserves zero spawn-shootback regression (`spawn_long_offset_rmse = 4.571`).
   - On Digital Twin `2LTLT1~F` `90s..102s`, `rdf_wasserstein` improved `3.20` → **`3.07`**, `speed_cv_2tick` jumped `0.0018` → **`0.0172`**, and `angular_chatter_sim` dropped **13×** (`0.00094` → **`0.000072`**).
4. **Protocol Clarification (`dbf` vs. `bft`) & Scaled Spatial Radii (Resolved in PR 2 & PR 3)**:
   - Verified in `GameNetworking.cpp:305-382` & `Fleet.cpp:181-208`: `dbf` is unit aim direction (`|dbf| = 1.0`, jumping up to `142°` in 1 tick); `bft` (`BoidFrontTransversal`) is strictly `+90°` perpendicular to `dbf` with length `≈ 24√N` (not cursor offset).
   - Scaled radii (`FlockCursorCompactionRadius = 37.5f`, `FlockCursorPullStrength = 0.25f`, `FlockSteeringFadeRadius = 62.5f`, `FlockMaxConvergenceAngle = 0.08f`) now live on `Hook.Default` instead of hardcoded constants in `Flocking.cs`/`Fleet.cs`.
5. **Camera Zoom Verified Constant (`GameRendering.cpp:394-395`) — No `game.ts` Change Needed**:
   - The original WASM C++ source (`reference/space1-original/client/wasm-src/GameRendering.cpp:394-395`) hardcodes `f = 1;` immediately after the legacy Agar.io power-law expression, and `GameRendering.h:71` scales purely by screen resolution (`max(height / 1080.0, width / 1920.0)`). Alive-player zoom in original Spaceone.io was constant `1.0` regardless of fleet size $N$ (only spectator mode uses `m_SpecCamera.zoom`), matching the remake's constant `zoom = 1000` in `Game.Engine/wwwroot/src/core/game.ts`.
6. **Subtle 1-Tick Boost Activation Asymmetry (`Fleet.cs` vs. `Ship.cs`)**:
   - Discovered by the C# $\leftrightarrow$ Python Golden-Trace Parity Gate: `Fleet.Think()` evaluates `isBoosting = World.Time < BoostUntil` *before* updating `BoostUntil` on trigger, whereas `Ship.Think()` re-evaluates it *after*, skipping `SpeedDip` on the activation tick itself.
7. **Unified Movement, Unity Converters & Fleet-Size Turn Rate (Calibrated in PR 5)**:
   - Refit `Hook.BaseThrust[1..100]`, restored unity viewport converters (`BaseThrustConverter = 0.0020032f`, `ShotThrustConverter = 0.0013021f`, `ratio = 0.999997`), and introduced `Hook.CalculateTurnRate(int shipCount)` (`TurnRate = 0.150f`, `TurnRateMulti = 0.315f`, `TurnRateRampHalfN = 1.5f`, `SpeedDip = 0.300f`).
   - *Benchmarks (`run_movement_benchmark.py`, 17 recordings)*: Straight-cruise RMSE across 33 `N` values dropped `0.4485 → 0.0973 orig px/tick` (`5.84 → 1.267 mVW/s`; `N=1` error `+13.40% → +0.43%`). Out-of-sample 15-tick turning rollout `H15` across `107` held-out test windows dropped **`39.30 → 19.92 orig px`** (`20.47 → 10.38 mVW`, **-49.3%**; after PR 6 continuous swarm solver, `39.53 → 19.77 orig px` on the refreshed benchmark).
   - *Cross-checks*: Spawn shootback rendered `mVW` RMSE improved further (`0.778 → 0.582` all `N`, `N=2: 1.787 → 0.943`, `N >= 4: 0.461`, `N=6..10: 0.344`). 18-slice flocking benchmark improved `H10` (`17.94 → 13.378`), `speed_cv_abs_error_2tick` (`0.0238 → 0.0182`), and `overlap` (`0.0189 → 0.0172`); `rdf_wasserstein` (`7.025`) and `nn_dist_wasserstein` (`4.966`) reflect removal of the artificial `1.198×` velocity-scale inflation (spatial `FlockSolidDiameter` remains queued for PR 6). Digital Twin `2LTLT1~F` `90..102s` achieved `H10 = 4.58 orig px` (`H25 = 11.03`). All 10/10 parity scenarios pass (`max_pos_err <= 6.37e-5`, `max_vel_err <= 1.07e-6`).
8. **Momentum-Conserving Continuous Swarm Solver & Abandoned-Dispersion Root Cause (PR 6)**:
   - Forensics across 17 archived recordings (126 train / 115 held-out test clean zero-`isSplitting` slices) revealed true pairwise repulsion cutoff `28–29 orig px` (`15.2` Remake units), local alignment (`R = 45 orig px = 23.4`), gentle saturating cohesion, and excessive lateral pinching under `FlockMaxConvergenceAngle = 0.08f`.
   - **Abandoned-Ship Dispersion Root Cause (PR 7 Handoff)**: Across `2,250` abandoned ships (`455` splits), original's server applied **zero** random velocity noise on split (`|v_split|/|v_prev| = 1.000`, `angle diff = 0.00°` median). Its post-split longitudinal spread (`CV_4t = 0.142`, `Hstd_4t = 4.50°`) came from freezing an active `±2.0 px/tick` period-2 server velocity oscillation (`ac1 = -0.996` for `N >= 5`) hidden by original's `100 ms` client EMA. Remake intentionally does **not** inject period-2 jitter into active ships; PR 7 should calibrate `AbandonNoiseVelocity` (anisotropic longitudinal `CV_4t ≈ 0.142` + gentle `Hstd_4t ≈ 4.5°`).
   - *Data hygiene fix*: Filtered `isSplitting` cells from active fleet timelines in `regime_slicer.py` and `digital_twin.py`.
   - *Benchmarks (`run_flocking_benchmark.py`, 48 clean slices)*: vs. `PR5VelocityCoupledPBD`, `ContinuousSwarm (live PR 6)` cuts `rdf_wasserstein` `6.550 → 4.855` (`-25.9%`), `nn_dist_wasserstein` `5.511 → 3.623` (`-34.3%`), `aspect_ratio_wasserstein` `37.317 → 0.180`, `drift_10t_abs_error` `5.453 → 3.411` (`-37.4%`), and `angular_chatter` `0.02192 → 0.02080` (`-5.1%`). Trade-off: smoother dashpot + alignment yields lower simulated `speed_cv` (`0.0212` vs `0.0400`) and `heading_std` (`1.807°` vs `3.194°`).
   - *Cross-checks*: `run_movement_benchmark.py` turning `H15` improved further (`19.92 → 19.77 orig px`, `N=11+: 9.04 → 8.83`). Spawn shootback (`950` births) stayed tight (`N >= 4: 0.466 mVW`, all-`N: 0.686`, `N=6..10: 0.351`, `0%` backmost for `N >= 3`). Digital Twin `2FOXH6~P`: cruise `331.58..343.58` achieved `rdf = 1.437`, `nn = 1.784`, `overlap = 0.0%`, `H10 = 3.21 orig px` (`H25 = 3.29`); U-turn `48.14..60.14` achieved `rdf = 2.523`, `nn = 2.315`, `overlap = 0.0%`, `H25 = 14.24 orig px`. All **12/12** parity scenarios pass (`max_pos_err <= 1.18e-4`, `max_vel_err <= 6.17e-7`).
9. **Boost Envelope, Linear Aim-Projection Split Selection, Anisotropic Abandon Dispersion & Cooldown (PR 7)**:
   - *Split Selection Experiment (`1,587` clean splits)*: Empirically proved Idea 2 (`dot(pos - center, aimDir)` half-space projection, equivalent to cursor at infinity) over Idea 1 (finite-radius Euclidean distance to cursor). Pre-split (`t0-1`): `95.95%` ship accuracy / `84.56%` exact (`t0`: `98.69% / 95.02%`; `N>=10`: `96.84% / 77.03%`; sharp turns `>35°`: `97.18% / 89.61%`), vs `R=30` (`80.43% / 44.93%`, `N>=10`: `9.57%` exact) and `R=60` (`89.64% / 64.27%`). Ring-cut candidates (`R=30` beating `inf` by `>=2` ships): **`0 / 1,587`**. Replaced LINQ allocation in `Fleet.Think()` with zero-alloc `stackalloc` stable insertion sort.
   - *Boost Envelope & Turn Rate (`206` train / `107` held-out test boosts, live C# `Game.Engine --physics-sim`)*: Switched `Hook.CalculateBoostPeak` to `56.50 * N_post^(-0.195)`, immediate 5-step surge (`(tBoost+1)/5` matching `Cell.cpp:9`), `BoostSustainRatio = 0.735f`, convex Phase 3 decel `(1-prog)^1.35`, and `Hook.CalculateBoostTurnRate(N)` (`0.040f -> 0.084f`). Held-out test errors dropped: `speed_RMSE: 6.675 → 5.185 orig px/t` (`-22.3%`), `H10: 69.85 → 43.14 orig px` (`-38.2%`), `H25: 86.68 → 76.08 orig px` (`-12.2%`), `turn_H25: 107.34 → 99.79 orig px`.
   - *Cooldown & Abandoned Drift*: Hard cooldown floor is `26 ticks = 1040 ms` across all `N` (`85` chain-boosts at `dt=26`, `0` at `dt<=25`), matched via `BoostCooldownTimeM = 0.0f`, `BoostCooldownTimeB = 1000.0f`. Unbiased 8-tick abandoned drag median is `0.9753` (`4,421` tracks) -> `DragAbandoned = 0.975f`. Anisotropic abandon noise (`AbandonNoiseVelocity = 0.033f`, `AbandonNoiseLateralRatio = 0.48f`) replaces isotropic circle noise to reproduce longitudinal-dominated spread and `N`-scaling.
   - *Parity & Issue #152*: Synced legacy `N > 100` fallbacks in `Game.Robots/HookComputer.cs` and `Game.Engine/wwwroot/src/models/worldConfig.ts` (`Closes #152`). Golden-Trace Parity Gate expanded to **14/14** scenarios (`< 1e-3`).
10. **Empirical Bullet Speeds, Bot Boost Units & Ship Sprite Scale Parity (PR 8)**:
    - *`ShotThrust[0..100]` (`Hook.cs`, `ShipWeaponBullet.cs`, `HookComputer.cs`, `HumanoidBot.cs`, `worldConfig.ts`)*: Replaced temporary PR 5 `49.121 * N^-0.2633` with `round(45 * N^-0.32)` via shared `Hook.CalculateShotThrust(N)` (`ShotThrustConverter = 0.0013021f` unchanged). Across 17 recordings (`111,676` unique bullets), multi-packet unbiased server speed RMSE dropped **`5.2057 → 0.0051 orig px/tick`** (`67.7869 → 0.0693 mVW/s`, `239` unambiguous tracks), held-out test corrected RMSE dropped **`5.0168 → 0.1313 orig px/tick`** (`41/42` exact integer matches, `wRMSE = 0.0615`), and `R(N)` across `N=1..50` has **`0.0 px` upward jumps** (vs `82.86 px`). Client `worldConfig.ts:getShipCountFromSpeed` now uses midpoint tie-breaking on flat integer plateaus and inverse exponent `3.125` (`1 / 0.32`).
    - *`Game.Robots/HookComputer.BoostPeakSpeed` Unit Fix*: Converted return value to Remake `units/ms` (`Hook.CalculateBoostPeak(N) * BaseThrustConverter * MaxMomentumCoefficient`), aligning `ContextBehavior.cs:43`, `RoboMath.ProjectClosest`, and `ParallelRoboMath.ProjectClosest` (`boostSpeed * min(maxTime, BoostDuration)` with `pLen <= 10.0f` guard).
    - *Ship Visual Sprite Scale (`textureMap_{high,medium,low}.scss`, `fx.ts`, `tuner.ts`, `tuner.html`)*: Calibrated ship hulls, dead ships, upgrades, `ship_grey`, `ship_purple`, `particle_ship_*`, and `ship_*_boost` from `3.1`/`2.8`/`2.2` to **`size: 2.81`** (`28.10 mVW` vs original `Cell.cpp:270-272` `28.134 mVW`, `-0.12%`, preserving `ship_ab_*` `tile: { size: 128; }` in `high`/`medium`).

