# Codebase Map & Architectural Atlas - Spaceone.io Remake

> **Agent Directive**: Consult this atlas FIRST before executing any directory searches or reading long rule files. Jump directly to the relevant files below. When searching, always exclude `reference/`, `bin/`, `obj/`, `dist/`, and `node_modules/`.

---

## 🚫 Search Exclusions (High-Noise Directories)
Do NOT perform broad regex or grep searches across these directories; they contain massive recording CSVs, binary builds, or decompiled assets:
- `reference/space1-original/**` (Archived client wasm, gameplay recordings, CSV dumps)
- `**/bin/**` and `**/obj/**` (Compiled .NET assemblies and caches)
- `Game.Engine/wwwroot/dist/**` (Vite client build output)
- `Game.Engine/wwwroot/node_modules/**` (Frontend dependencies)

---

## 🧭 Subsystem & Symbol Index

### 1. Server Core & Physics (`Game.Engine/Core/` & `Game.Engine/Simulation/`)
Authoritative fixed-rate game simulation loop, entity lifecycle, and deterministic headless runner.

| File Path | Key Classes / Types | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Engine/Core/World.cs` | `World` | Master simulation room; runs `Step()` / deterministic `StepAt(uint simulationTimeMs)` (optional `enableStepTimer = true`); manages `RBush<Body>` spatial trees (`RTreeDynamic`, `RTreeStatic`), player registrations, game mode detection (`GameMode`), private world metadata/shutdown token, and actor lifecycle. |
| `Game.Engine/Core/Worlds.cs` | `Worlds` | Thread-safe `ConcurrentDictionary<string, World>` registry for public and private worlds with exact, mode, and `ArenaID` lookup helpers. |
| `Game.Engine/Core/PrivateWorldMetadata.cs` | `PrivateWorldMetadata` | Thread-safe owner token hash verification, occupancy tracking, and dual max-lifetime/idle expiration state for private worlds. |
| `Game.Engine/Core/PrivateWorldCreateRequest.cs` | `PrivateWorldCreateRequest` | Strict client DTO for private world creation (`Mode`, `Size`, `DurationMinutes`, `Bots`, `Name`). |
| `Game.Engine/Core/PrivateWorldCreateResult.cs` | `PrivateWorldCreateResult` | Outcome contract returned by `PrivateWorldManager.TryCreate`, including optional `NextSlotInSeconds` capacity hint. |
| `Game.Engine/Core/PrivateWorldManager.cs` | `PrivateWorldManager` | Hosted background service enforcing global/per-IP limits, cooldowns, owner-authorized deletion, and 5s `PeriodicTimer` TTL sweeping for private worlds. |
| `Game.Engine/Simulation/PhysicsSimContracts.cs` | `SimBatchRequest`, `SimScenarioRequest`, `SimBatchResult`, `SimTickSnapshot`, `SimShipSnapshot` | Typed JSON DTO contracts for headless deterministic physics simulation via `--physics-sim`. |
| `Game.Engine/Simulation/PhysicsSimRunner.cs` | `PhysicsSimRunner` | Executes timer-less `World.StepAt` scenarios (`--physics-sim`), dumps canonical `Hook.Default` JSON (`--dump-default-hook`), and optionally emits replayable `.s1rec` v1 archives. |
| `Game.Engine/Core/Body.cs` | `Body` : `ISpatialData` | Fundamental physics entity; position (`Position`), momentum (`Momentum`), angle, angular velocity, size, sprite ID, dirty-tracking (`IsDirty`), and spatial bounding box (`Envelope`). |
| `Game.Engine/Core/ActorBody.cs` | `ActorBody` : `Body, IActor` | Base class for interactive game actors; handles `Init(world)`, `Think()`, `Destroy()`, and spatial query collision triggers (`CausesCollisions`). |
| `Game.Engine/Core/Group.cs` | `Group` | Base logical grouping for bodies (e.g. all ships belonging to one player fleet). |
| `Game.Engine/Core/ActorGroup.cs` | `ActorGroup` : `Group, IActor` | Actor representing a group; lifecycle hooks for group-level updates. |
| `Game.Engine/Core/Player.cs` | `Player` | Player state container, authentication token, score, fleet reference, spawn management, and spectator tracking. |
| `Game.Engine/Core/Fleet.cs` | `Fleet` : `ActorGroup` | Central multi-ship fleet controller; handles shot cooldown formula (`CalculateShotCooldown`), boost timers (`BoostUntil`), fleet orientation (`FleetAngle`), aim targets, ship spawning, and weapon firing. |
| `Game.Engine/Core/Ship.cs` | `Ship` : `ActorBody, ICollide` | Individual fleet ship; manages ship health (`Health`), shield strength, thrust integration, drag, abandoned ship state, bullet sprite mapping (`BulletSprite`), and collision reactions (`Collided`). |
| `Game.Engine/Core/Food.cs` | `Food` : `ActorBody, ICollide` | Passive item entity (food/stars); spawns randomly, drifts in straight lines, decays in danger zone. |
| `Game.Engine/Core/FoodSpawner.cs` | `FoodSpawner` | Adaptive inverse-count grid stratified spawner that ensures even density distribution across dynamic arenas. |
| `Game.Engine/Core/Obstacle.cs` | `Obstacle` : `ActorBody, ICollide` | Static or drifting asteroid obstacles; collision geometry and momentum bounce response. |
| `Game.Engine/Core/Boom.cs` | `Boom` : `ActorBody` | Temporary explosion particle entity spawned when a ship dies (`FromShip`); handles drag deceleration and timed destruction. |

---

### 2. Fleet Steering & Swarm Dynamics (`Game.Engine/Core/Steering/`)
Kinematic calculations and spatial offsets for multi-ship formations.

| File Path | Key Classes / Functions | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Engine/Core/Steering/Flocking.cs` | `Flocking` | Momentum-conserving continuous spring-dashpot-alignment-cohesion swarm solver (`RelaxationContinuous`, zero-alloc for `N <= 128`, Newton's 3rd Law zero-mean across settled ships, lateral spawn isolation) plus backward-compatible `RelaxationLegacyPBD` fallback. |
| `Game.Engine/Core/Steering/FleetMath.cs` | `FleetMath` | Fleet centroid (`FleetCenterNaive`) and average momentum (`FleetMomentum`) vector calculations. |

---

### 3. Weapons & Projectiles (`Game.Engine/Core/Weapons/`)

| File Path | Key Classes / Interfaces | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Engine/Core/Weapons/IShipWeapon.cs` | `IShipWeapon` | Interface for ship weapons (`FireFrom(ship, group)`, `Active`). |
| `Game.Engine/Core/Weapons/ShipWeaponBullet.cs` | `ShipWeaponBullet` : `ActorBody, IShipWeapon` | Standard laser bullet; applies thrust, manages calibrated lifetime (`TimeDeath`), and marks consumption upon collision. |
| `Game.Engine/Core/Weapons/ShipWeaponVolley.cs` | `ShipWeaponVolley` : `IShipWeapon` | Multishot volley weapon controller. |
| `Game.Engine/Core/Weapons/FleetWeaponGeneric.cs` | `FleetWeaponGeneric` | Fleet-level weapon firing orchestrator. |

---

### 5. Game Modes & System Actors (`Game.Engine/Core/SystemActors/`)

| File Path | Key Classes | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Engine/Core/SystemActors/CTF/CaptureTheFlag.cs` | `CaptureTheFlag` : `SystemActorBase` | CTF game mode controller; tracks `Flags`, `Bases`, `Teams`, score, and custom leaderboard generation. |
| `Game.Engine/Core/SystemActors/CTF/Base.cs` | `Base` : `ActorBody` | Team CTF home base; detects flag returns and scoring events. |
| `Game.Engine/Core/SystemActors/CTF/Flag.cs` | `Flag` : `ActorBody` | CTF flag entity; handles carrying (`CarriedBy`), dropping, and return cooldowns. |
| `Game.Engine/Core/SystemActors/Leaderboard.cs` | `Leaderboard` | Leaderboard generation; aggregates top fleet scores and team standings. |
| `Game.Engine/Core/SystemActors/ObstacleTender.cs` | `ObstacleTender` | Maintains ambient obstacle density across the world arena. |
| `Game.Engine/Core/SystemActors/RobotTender.cs` | `RobotTender` | Spawns and manages autonomous AI bot populations in the arena. |
| `Game.Engine/Core/SystemActors/WorldResizer.cs` | `WorldResizer` | Dynamically expands or shrinks `WorldSize` based on active player count. |

---

### 6. Shared API, Models & Constants (`Game.API.Common/`)

| File Path | Key Classes / Enums | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.API.Common/Models/Hook.cs` | `Hook` | **The central server configuration and physics tuning hub**. Holds `BaseThrust`, `ShotThrust`, `BaseThrustConverter`, `ShotThrustConverter`, `BulletLifeTable`, `StepTime`, `CalculateShotCooldown`, `CalculateShotThrust`, `CalculateTurnRate`, `CalculateBoostPeak`, `CalculateBoostTurnRate`, `TurnRate`/`TurnRateMulti`/`TurnRateRampHalfN`, `SpeedDip`, boost/split/abandon tuning parameters, `WorldSize`, and game mode switches. |
| `Game.API.Common/Models/Sprites.cs` | `Sprites` (enum) | Enumeration of all server/client sprite IDs (`ship_cyan`, `bullet_cyan`, `boom`, `seeker_pickup`, etc.). |
| `Game.API.Common/Models/Leaderboard.cs` | `Leaderboard`, `Entry` | Leaderboard data contracts and score serializations. |
| `Game.API.Common/Models/BroadcastEvent.cs` | `BroadcastEvent` | Events broadcast to clients (kills, captures, announcements). |

---

### 7. Networking & Wire Serialization (`Game.Engine/Networking/`)

| File Path | Key Classes | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Engine/Networking/Connection.cs` | `Connection` : `IDisposable` | ASP.NET Core WebSocket connection handler. Bridges client WebSockets to `Player`/`World`, receives client inputs (`NetControlInput`), supports `?observer=1` recording sessions, and encodes `NetWorldView` packets via FlatBuffers. |
| `Game.Engine/Networking/ObserverMode.cs` | `ObserverMode` (enum) | Camera/HUD tracking modes (`PlayerId`, `PlayerName`, `FleetId`, `Leader`, `Auto`, `Point`) for observer connections. |
| `Game.Engine/Networking/ObserverTarget.cs` | `ObserverTarget` | Parses `observe:*` wire commands from `NetControlInput.SpectateControl` with POV mirroring and viewport radius bounds. |
| `Game.Engine/Networking/BodyCache.cs` | `BodyCache` | Delta compression tracker; computes body appearance/update/deletion sets sent to each client. |
| `Game.Engine/Networking/SerializedLeaderboard.cs` | `SerializedLeaderboard` | Immutable, pre-serialized `NetLeaderboard` FlatBuffers payload shared across all connections in a world. |
| `Game.Engine.Networking.FlatBuffers/game.fbs` | FlatBuffers Schema | The binary wire protocol definition: `NetWorldView`, `NetControlInput`, `NetSpawn`, `NetPing`, `NetLeaderboard`, `NetEvent`. |

---

### 8. Web Client Architecture (`Game.Engine/wwwroot/src/`)
Pixi.js WebGL client application.

| File Path | Key Classes / Modules | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Engine/wwwroot/src/core/bootstrap.ts` | Bootstrap script | Initial DOM bindings, error reporting hooks, polyfills. |
| `Game.Engine/wwwroot/src/core/game.ts` | `Game` orchestration | Main client application loop; coordinates ticker, input collection, network connection, HUD updates, and entity caching. |
| `Game.Engine/wwwroot/src/rendering/renderer.ts` | `Renderer` | PixiJS WebGL canvas setup, viewport scaling, layer containers (`pixi-layers`), and stage render passes. |
| `Game.Engine/wwwroot/src/rendering/camera.ts` | `Camera` | Smooth camera following with lag-decay interpolation and viewport scaling. |
| `Game.Engine/wwwroot/src/rendering/interpolator.ts` | `Interpolator` | Inter-tick entity kinematic interpolation and extrapolation between server network snapshots. |
| `Game.Engine/wwwroot/src/rendering/atlasLoader.ts` | `preloadAllAssets` | Headless sprite atlas, text metrics prewarm, and asset preloading. |
| `Game.Engine/wwwroot/src/rendering/fastContainers.ts` | `FastSwapContainer`, `FastParticleContainer` | O(1) swap-pop entity container and GPU-batched `SCREEN`-blended particle container bypassing `pixi-layers` per-particle sort. |
| `Game.Engine/wwwroot/src/models/cache.ts` | `Cache` | Client-side mirrored entity store (`bodies`, `groups`) indexed by ID. |
| `Game.Engine/wwwroot/src/models/textureLoader.ts` | `TextureLoader` | Pixi texture cache and sprite sheet coordinator. |
| `Game.Engine/wwwroot/src/models/textureMap.ts` | `textureMap` | Coordinate offsets and frame mappings for sprite sheet textures. |
| `Game.Engine/wwwroot/src/network/connection.ts` | `Connection` | Client WebSocket connection manager, binary FlatBuffers decoder, and heartbeat monitor. |
| `Game.Engine/wwwroot/src/ui/hud.ts` | `HUD` | In-game heads-up display: shields, boost gauge, weapon status. |
| `Game.Engine/wwwroot/src/ui/leaderboard.ts` | `Leaderboard` | High-score table, player rankings, and CTF team score displays. |
| `Game.Engine/wwwroot/src/ui/minimap.ts` | `Minimap` | Radar minimap rendering (friendly fleets, flags, bases, world bounds). |
| `Game.Engine/wwwroot/src/ui/controls.ts` | `Controls` | Mouse and keyboard input aggregator (thrust, boost, aim angle, fire). |
| `Game.Engine/wwwroot/src/ui/settings.ts` | `Settings`, `DEFAULT_SETTINGS`, `sanitizeSettings` | `localStorage` (`spaceone_settings`) preferences, top-right graphics/audio bar, and live modal synchronization. |
| `Game.Engine/wwwroot/src/ui/privateWorld.ts` | `initPrivateWorld`, `openCreateWorldModal`, `deleteOwnedPrivateWorld`, `formatCountdown` | Temporary private world creation modal, `localStorage` owner token persistence, invite link clipboard helper, and countdown formatting. |
| `Game.Engine/wwwroot/src/ui/toast.ts` | `showConnectionErrorToast`, `dismissToast` | Toast notification manager matching original Spaceone.io error toast fidelity. |
| `Game.Engine/wwwroot/src/data/changelog.json` | Captain's Log data | Curated reverse-chronological player-facing changelog archive (entries `<= 2018-11-12` immutable). |
| `Game.Engine/wwwroot/src/models/changelog.ts` | `ChangelogEntry`, `formatChangelogDate` | TypeScript interface and UTC display date formatter for Captain's Log entries. |
| `Game.Engine/wwwroot/src/ui/changelog.ts` | `initChangelog` | Renders main menu Captain's Log teaser button, semantic modal history list, and unread cookie badge. |
| `Game.Engine/wwwroot/src/data/featuredVideos.json` | Featured videos data | Default and language-gated (`de`, `es`) YouTube video IDs for the main menu embed. |
| `Game.Engine/wwwroot/src/ui/featuredVideo.ts` | `initFeaturedVideo` | Selects and mounts a localized featured YouTube gameplay embed inside `#player`. |
| `Game.Engine/wwwroot/src/audio/audioManager.ts` | `AudioManager`, `audioManager` | Native Web Audio API engine: submix buses, DynamicsCompressor, spatial culling/panning, cooldowns, and priority voice stealing. |
| `Game.Engine/wwwroot/src/audio/soundManifest.ts` | `SOUND_MANIFEST`, `SoundId`, `SoundPriority` | Vite glob audio manifest and per-cue mixing, concurrency, and variant configuration. |
| `Game.Engine/wwwroot/src/audio/gameAudio.ts` | `GameAudio` | High-level gameplay audio facade translating entity snapshots, fleet events, and UI triggers into spatialized SFX. |
| `Game.Engine/wwwroot/src/replay/virtualClock.ts` | `VirtualClock` (`isReplayMode`, `installVirtualClock`) | Deterministic virtual timeline patching `performance.now`, `Date.now`, and virtual timers during `?replay=1`. |
| `Game.Engine/wwwroot/src/replay/replayFormat.ts` | `parseReplayBuffer`, `ReplayRecorder` | Browser-side `.s1rec` v1 binary parser and in-memory packet recorder foundation for future UI replay. |
| `Game.Engine/wwwroot/src/replay/uiVisibility.ts` | `resolveUiVisibility`, `applyUiVisibility` | Presets (`player`, `spectator`, `clean`, `none`) and 15-element HUD/DOM visibility controller. |
| `Game.Engine/wwwroot/src/replay/offlineAudioCapture.ts` | `OfflineAudioCapture` | `OfflineAudioContext` sink capturing spatial SFX events and synthesizing sample-accurate stereo WAV. |
| `Game.Engine/wwwroot/src/replay/replayBridge.ts` | `ReplayController` | Typed replay bridge (`window.__spaceoneReplay`) driving stepped PixiJS rendering and audio synthesis. |
| `tools/sfx/generate_sfx.py` | Procedural SFX Generator | Deterministic NumPy/SciPy + ffmpeg synthesizer & DSP QC verifier for the 20 ambient `.mp3` assets in `Game.Engine/wwwroot/audio/`. |
| `tools/recorder/cli.py` | Gameplay Recording CLI (`python -m tools.recorder`) | CLI subcommands (`worlds`, `players`, `record`, `sessions`, `stop`, `render`, `inspect`, `export`, `frames`, plus `original list\|inspect\|render\|frames\|export`) running under `uv`. |
| `tools/recorder/capture.py` | `capture_single`, `capture_many` | Lightweight async WebSocket observer capturing `.s1rec` / `.s1rec.gz` replays with death/duration/sentinel triggers. |
| `tools/recorder/renderer.py` | `render_replay_to_mp4`, `extract_frames` | Headless Playwright Chromium + `OfflineAudioContext` + FFmpeg converter producing MP4s and keyframe PNGs. |
| `tools/recorder/format.py` | `ReplayWriter`, `read_replay`, `inspect_replay`, `is_s1rec_file` | `.s1rec` / `.s1rec.gz` v1 reader, crash-safe writer, format detector, and metadata inspector. |
| `tools/recorder/flatbuffers_wire.py` | `MiniFlatBufferBuilder`, `peek_quantum` | Zero-dependency FlatBuffers encoder/decoder matching `game.fbs`. |
| `tools/recorder/discovery.py` | `fetch_players`, `fetch_worlds`, `wait_for_matching_player` | HTTP player/bot discovery and target resolution against `/api/v1/server/players`. |
| `tools/recorder/exporter.py` | `export_trajectories` | Reconstructs delta `NetWorldView` entity states into CSV/JSONL trajectories for `analysis/`. |
| `tools/recorder/timeparse.py` | `parse_timestamp_sec`, `format_timestamp` | Parses and formats `sec` / `MM:SS` / `HH:MM:SS` timestamp ranges across remake and original commands. |
| `tools/recorder/original_format.py` | `inspect_original_recording`, `list_original_recordings`, `slice_original_stream` | Parses archived original Spaceone.io `<III` binary streams, detects playability, extracts alive spans, and slices streams. |
| `tools/recorder/original_renderer.py` | `render_original_to_mp4`, `extract_original_frames` | Deterministic offline Playwright + archived WASM + FFmpeg renderer producing player-accurate MP4s and keyframes. |
| `tools/recorder/original_exporter.py` | `export_original_trajectories` | Decodes original `0x10` WorldUpdates into CSV/JSONL trajectories for `analysis/`. |
| `tools/recorder/original_harness.html` | `window.__spaceoneOriginalReplay` | Offline HTML runner hosting `spaceone.io_wasm.{js,wasm}` with 60Hz virtual clock, `MockWebSocket`, and `Exo 2` font shim. |

---

### 9. Autonomous Bot AI (`Game.Robots/`)
Autonomous context-steering bot framework and genetic evolution controllers.

| File Path | Key Classes | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Robots/Robot.cs` | `Robot` | Base bot agent; connects to game server via WebSocket, consumes world snapshots, and transmits control inputs. |
| `Game.Robots/ContextRobot.cs` | `ContextRobot` : `Robot` | Context-steering bot; maps environment threats/desires to a radial `ContextRing` and blends steering behaviors. |
| `Game.Robots/Framework/HumanoidBot.cs` | `HumanoidBot` : `Robot` | High-fidelity human-mimicking bot with smooth C1 skill curves, polar virtual cursor, shared zero-drop aiming/shooting, 24-ray kinematic steering, and trajectory-verified dashing. |
| `Game.Robots/Framework/BotParameters.cs` | `BotParameters` | Smooth C1 skill-curve and playstyle parameter model (viewport dimensions, reaction latency, probabilistic dodging, dash gating, beginner cadence hesitation, and leader-hunt bias). |
| `Game.Robots/Framework/VirtualCursor.cs` | `VirtualCursor` | Polar angular-velocity virtual cursor preventing origin-crossing on >120° flicks, with next-tick alignment prediction (`IsAimedAtNextTick`) and skill-scaled tremor. |
| `Game.Robots/Framework/AimAndShootController.cs` | `AimAndShootController` | Shared pre-aim, kinematic lead, 2-tick `ShipWeaponVolley` spawn shot hold (`TryContinueShotHold`), tight firing alignment gates, beginner forward-arc gating, and shot-cadence hesitation controller. |
| `Game.Robots/Framework/TacticalSteering.cs` | `TacticalSteering` | Zero-allocation 24-ray 600 ms kinematic rollout steering (real turn rate, speed dip, wall/anti-clump penalties) and trajectory-verified 3-phase defensive/surround dash engine. |
| `Game.Robots/Framework/CruiseResult.cs` | `CruiseResult` | Value-type steering rollout result carrying optimal heading, predicted volley hits, threat ETA, and current-heading bullet danger. |
| `Game.Robots/Framework/OffScreenTracker.cs` | `OffScreenTracker` | Off-screen belief state tracking with time-based confidence decay and bullet origin backtracking. |
| `Game.Robots/Framework/TrackedEnemy.cs` | `TrackedEnemy` | Per-enemy belief state model storing certainty, estimated position/velocity, direct visibility, and ship count. |
| `Game.Robots/Framework/InterceptionMath.cs` | `InterceptionMath` | Kinematic quadratic lead shooting and interception solver for predictive aiming. |
| `Game.Robots/Strategies/` | `IStrategy`, `EngageStrategy`, `CruisingStrategy` | Utility-scored combat (`EngageStrategy`: unified dodging, retreat food harvest, defensive/offensive dash, mid-combat abandoned reclaim) and cruising (`CruisingStrategy`: leader hunt, travel boost, post-boost reclaim). |
| `Game.Robots/Behaviors/` | `ContextBehavior`, `Advance`, `Dodge`, `Separation`, `StayInBounds` | Modular steering components calculating directional weights and danger vectors. |
| `Game.Robots/Breeding/` | `RobotEvolutionController`, `RobotChromosome`, `RobotFitness` | Genetic algorithm tournament harness for evolving bot behavior weights. |
| `Game.Robots/Senses/` | `SensorFleets`, `SensorFlock`, `SensorWeapons` | Spatial sensory perception layers filtering local radar targets. |

---

### 10. CLI Administration & Testing (`Game.Util/`)

| File Path | Key Classes | Responsibilities & Invariants |
| :--- | :--- | :--- |
| `Game.Util/Program.cs` | `Program` | CLI entry point for server maintenance and stress tooling. |
| `Game.Util/Commands/ServerCommand.cs` | `ServerCommand` | Server status queries, configuration pushes, and world inspection. |
| `Game.Util/Commands/PlayerCommand.cs` | `PlayerCommand` | Player moderation, token issuance, and remote management. |
| `Game.Util/Commands/WorldCommand.cs` | `WorldCommand` | Dynamic world creation, hook adjustment, and reset triggers. |

---

### 11. Physics Calibration & Analysis Tooling (`analysis/`)

| File Path | Purpose & Responsibilities |
| :--- | :--- |
| `analysis/pyproject.toml` | Isolated `uv` project (`numpy`, `scipy`, `pytest`, `plotly`) for `analysis/`. |
| `analysis/cli.py` | Unified CLI (`python -m analysis dejitter\|extract-slices\|verify-parity\|identify\|mine-clips\|twin`). |
| `analysis/core/binary_reader.py` | Compatibility wrapper delegating to `tools.recorder.original_format._BinaryReader`. |
| `analysis/core/packet_parser.py` | Compatibility wrapper delegating to `tools.recorder.original_format` decoders. |
| `analysis/core/session_loader.py` | Playback iterators & `load_world_update_stream` backed by `tools.recorder.original_format`. |
| `analysis/core/dataset_extractor.py` | Ingestion of raw recordings into structured kinematic trajectory datasets. |
| `analysis/core/kinematics.py` | Angle wrapping and trajectory RMSE utilities (legacy linear-drag helper deprecated). |
| `analysis/units/coordinate_scaler.py` | Explicit `ORIGINAL_PX <-> VIEWPORT_NORM <-> REMAKE_UNITS` conversions & bounded `orig_camera_zoom(N)`. |
| `analysis/lag/clock_reconstructor.py` | Paxson lower-convex-hull server tick & variable arrival-lag estimator with ZOH repeat tagging. |
| `analysis/lag/observation_operator.py` | Wire `int32` truncation + original backward lerp (`100 ms`) & remake forward dead-reckoning models. |
| `analysis/telemetry/regime_slicer.py` | Session-split extractor across 6 canonical regimes (`n1_cruise_turn`, `boost_split`, `multi_small_cruise`, `multi_large_cruise`, `multi_hard_uturn`, `spawn_shootback_births`). |
| `analysis/simulator/state.py` | `HookConfig` (loaded from C# `Hook.Default`), `ShipState`, `FleetState`, `TickControl`. |
| `analysis/simulator/components.py` | Swappable `Steering`, `Propulsion`, `BoostSplit`, `Flocking` (`RemakePositionPBD`, `VelocityCoupledXPBD`, `ContinuousSpringDamper`), and `Lifecycle` components. |
| `analysis/simulator/engine.py` | `FleetSimulator` mirroring exact `World.StepAt` lifecycle order (including 1-tick boost activation quirk). |
| `analysis/bridge/csharp_runner.py` | Subprocess bridge executing `Game.Engine --dump-default-hook` & `--physics-sim`. |
| `analysis/bridge/verify_parity.py` | 14-scenario Golden-Trace Parity Gate verifying C# $\leftrightarrow$ Python `< 1e-3` units. |
| `analysis/metrics/scorecard.py` | Layered scorecard: 1-step innovation AIC/BIC, rollout horizons, Wasserstein RDF/NN/aspect, speed CV, heading std, chatter rate, phase lag, 60 FPS rendered mVW RMSE, and spawn shootback curve error. |
| `analysis/identification/force_maps.py` | Katz/Lukeman 2D moving-frame anisotropic pairwise force maps. |
| `analysis/identification/wsindy_flocking.py` | Weak-form sparse regression (`WSINDy` / `STRidge`) for interacting particle flocking laws. |
| `analysis/identification/optimizer.py` | Two-stage teacher-forced + rollout parameter optimizer. |
| `analysis/recorder_bridge/digital_twin.py` | Golden clip miner, OOB-safe Digital Twin `.s1rec` builder (C# or Python), and `ffmpeg` side-by-side / 50%-alpha overlay MP4 comparator. |
| `analysis/experiments/01_invariants/` | Ground-truth measurement scripts: bullet lifetimes, bullet speeds (incl. `analysis/experiments/01_invariants/bullet_speeds/run_bullet_speed_benchmark.py`), shot cooldowns, abandoned lifetimes, and danger zone decay. |
| `analysis/experiments/02_movement_models/` | Trajectory tracking (`compare_trajectories.py`, true `dbf` inputs), model zoo tuner (`model_tuner.py`, default `dbf` inputs & innovation AIC/BIC), `run_movement_benchmark.py` (unbiased `\|dx\|/5` cruise & held-out turning H15 vs. pre-PR-5 legacy), and `run_boost_split_benchmark.py` (split rule comparison, held-out boost rollouts, abandon dispersion/drag, and cooldown floor vs. pre-PR-7 legacy). |
| `analysis/experiments/03_flocking_physics/run_flocking_dissection.py` | Semi-implicit Euler residual test, force maps, and WSINDy dissection runner. |
| `analysis/experiments/03_flocking_physics/run_flocking_benchmark.py` | Layered scorecard comparison of `ContinuousSwarm (live PR 6)`, `PR5VelocityCoupledPBD`, `LegacyPositionPBD (coupling=0)`, and `ExperimentalSpringDamper`. |
| `analysis/experiments/03_flocking_physics/run_spawn_shootback_analysis.py` | Original `Cell.cpp` 60 FPS rendered newborn curves (`mVW`) and raw wire curves vs. live and pre-PR-4 C# `Game.Engine`. |
| `analysis/experiments/03_flocking_physics/README.md` | Flocking formation dynamics, spawn shootback findings, and calibration history. |
| `analysis/tests/` | Automated `pytest` suite covering lag recovery, unit scaling, simulator invariants, C# parity, metrics/WSINDy, and Digital Twin `.s1rec` validity. |
| `analysis/verify_codebase_map.py` | Zero-dependency stdlib validator verifying every file path in this atlas exists. |

---

## 🔄 Core Architectural Data Flows

### A. Client Input to Server Kinematics
```
[User Input (Mouse/Keys)]
    │
    ▼
Game.Engine/wwwroot/src/ui/controls.ts (Captures angle, boost, shoot)
    │
    ▼
Game.Engine/wwwroot/src/network/connection.ts (Encodes NetControlInput FlatBuffer)
    │  (WebSocket Binary Frame)
    ▼
Game.Engine/Networking/Connection.cs (OnControlInput parses packet)
    │
    ▼
Game.Engine/Core/Fleet.cs (Applies AimTarget, BoostRequested, ShootRequested)
    │
    ▼
Game.Engine/Core/Ship.cs (Calculates thrust, drag, angle in FixedTick)
    │
    ▼
Game.Engine/Core/World.cs (Integrates positions, rebuilds RBush spatial index)
```

### B. World State Synchronization to WebGL Canvas
```
Game.Engine/Core/World.cs (FixedTick updates bodies)
    │
    ▼
Game.Engine/Networking/BodyCache.cs (Calculates appearance/update/deletion delta)
    │
    ▼
Game.Engine/Networking/Connection.cs (Serializes NetWorldView FlatBuffer)
    │  (WebSocket Binary Frame)
    ▼
Game.Engine/wwwroot/src/network/connection.ts (Decodes NetWorldView)
    │
    ▼
Game.Engine/wwwroot/src/models/cache.ts (Stores incoming body snapshots)
    │
    ▼
Game.Engine/wwwroot/src/rendering/interpolator.ts (Computes smooth 60fps lerp)
    │
    ▼
Game.Engine/wwwroot/src/rendering/renderer.ts (Draws Pixi.js sprites on WebGL canvas)
```
