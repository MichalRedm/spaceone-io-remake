---
name: gameplay-recording
description: Record live Spaceone.io Remake gameplay to lossless .s1rec streams, inspect/export telemetry trajectories, and render deterministic player-accurate MP4 videos (for both Remake .s1rec and archived Original Spaceone.io binary recordings) for human playback or multimodal AI analysis.
---

# Gameplay Recording & Replay Toolkit

Use this skill whenever you need to capture gameplay videos or binary telemetry sessions, convert archived **original Spaceone.io** recordings (`reference/space1-original/server-ansible/record/playback/*`) into MP4s or keyframes, evaluate `HumanoidBot` / `ContextRobot` behavior visually, inspect physics/flocking/VFX/audio behavior via multimodal `read_file`, or produce human-watchable gameplay clips.

---

## 1. Environment & Prerequisites

The toolkit lives in `tools/recorder/` and manages its own isolated Python environment via `uv`:

```powershell
# First-time setup (creates tools/recorder/.venv and installs Playwright Chromium if missing)
uv sync --project tools/recorder
uv run --project tools/recorder playwright install chromium

# Required once whenever client TypeScript/SCSS changes (renderer serves dist/ offline)
cd Game.Engine/wwwroot && npm run build && cd ../..
```

All commands below assume execution from the repository root using:
```powershell
uv run --project tools/recorder python -m tools.recorder <subcommand> ...
```

---

## 2. Two-Stage Architecture (`.s1rec` & Original Captures -> `.mp4`)

1. **Remake Capture (`.s1rec` / `.s1rec.gz`)**: Connects via WebSocket (`/api/v1/connect?world=...&observer=1`) as a passive zero-overhead observer (does not count toward `PlayerCount` or `SpectatorCount` and never switches targets on death). Writes timestamped `NetQuantum` FlatBuffer packets + JSON metadata header.
2. **Remake Offline Render (`.mp4` / PNG frames)**: Launches headless Playwright Chromium with `?replay=1`, injects `.s1rec` packets into the **real PixiJS WebGL client + DOM HUD + `AudioManager` (`OfflineAudioContext`)** on a deterministic virtual clock, and muxes frames + sample-accurate stereo SFX via `ffmpeg`. **No running game server is required during `render` or `frames`.**
3. **Original Spaceone.io Offline Render (`original render` / `original frames`)**: Reads archived Maestro-framed binary recordings (`reference/space1-original/server-ansible/record/playback/*`), serves the archived **original Spaceone.io WebAssembly client** (`spaceone.io_wasm.{js,wasm}` + `assets/`) offline in headless Chromium on a 60Hz deterministic virtual clock + `MockWebSocket`, and encodes authentic player-viewport `.mp4` videos (video-only, since original Spaceone.io had no audio). Top-level `render`, `inspect`, `frames`, and `export` auto-detect `.s1rec` vs. original playback files automatically.

---

## 3. Command Reference

### Discover Worlds & Active Players/Bots
```powershell
# List worlds/arenas
uv run --project tools/recorder python -m tools.recorder worlds --server http://localhost:5000

# List active players & bots with PlayerID, FleetID, score, ship count, color
uv run --project tools/recorder python -m tools.recorder players --server http://localhost:5000 --world default

# Alternative C# CLI discovery
dotnet run --project Game.Util -- --server http://localhost:5000 server connections --world default
```

### Record Live Gameplay (`record`)
- **Tracking targets**:
  - `--player-id <idPrefix>` / `--player-name <name>` / `--fleet-id <id>`: Track a specific player/bot (defaults to **POV mode** `--pov`, locking onto their `PlayerID` across deaths/respawns and mirroring HUD cooldowns, fleet size, own name, tracking arrows, and kill banners; pass `--no-pov` for detached spectator view).
  - `--leader`: Dynamically follow the #1 arena leader (with 3s hysteresis).
  - `--auto`: Classic spectator auto-follow.
  - `--point X,Y`: Fixed world camera coordinate.
  - `--top N` / `--all-players`: Record multiple fleets concurrently in one command (`--output-dir recordings/`).
  - `--wait-for-target <sec>`: Poll until a bot/player connects before starting.
- **Termination triggers**:
  - `--duration <sec>`: Fixed duration (`0` = indefinite until Ctrl+C / `stop`).
  - `--wait-for-spawn`: Start the recording timer once the target spawns alive *(note: static obstacles/bases already inside the pre-spawn viewport are delta-compressed by `BodyCache` and won't be re-sent on spawn; omit `--wait-for-spawn` and trim with `render --start` if capturing static CTF bases/obstacles in a fixed spawn zone)*.
  - `--stop-on-death` + `--post-death-delay 1.5`: Stop automatically after the tracked player dies (capturing trailing explosion/death audio).
  - `--stop-on-disconnect`: Stop if the tracked player disconnects.
  - `--background --session <name>`: Run capture detached in the background; stop cleanly later with `stop`.
- **Output & Render flags**:
  - `-o <path.s1rec|path.s1rec.gz|path.mp4>`: Saving to `.s1rec` skips MP4 rendering for ultra-fast capture; saving to `.mp4` captures `.s1rec` and renders `.mp4` automatically (use `--no-keep-replay` to discard intermediate `.s1rec`).
  - `--profile agent` (`960x540`, 30fps, CRF 24), `--profile human` (`1280x720`, 30fps, CRF 20), `--profile hd` (`1920x1080`, 60fps, CRF 18).
  - `--viewport WxH`, `--fps`, `--crf`, `--no-audio`, `--audio-volume 0..100`, `--graphics high|medium|low`, `--zoom <worldUnits>`.
  - `--ui-preset player|spectator|clean|none` + `--ui-show` / `--ui-hide` over all 15 keys: `leaderboard, arenaRecord, names, ownName, fleetSize, cooldown, autofire, trackingArrows, killBanner, scorePopups, dangerZone, ctfHud, fpsHud, vignette, deathMenu`.
  - `--overlay-info`: Burn a compact developer telemetry bar (timestamp, server tick, fleet ID, ship count, camera coords).

### Manage & Stop Background Captures (`sessions` / `stop`)
```powershell
# List active & stale background sessions (--prune cleans dead session metadata)
uv run --project tools/recorder python -m tools.recorder sessions --prune

uv run --project tools/recorder python -m tools.recorder stop --session my_match
uv run --project tools/recorder python -m tools.recorder stop --all
```

### Offline Conversion, Keyframes, Inspection & Trajectory Export
Both `--start` and `--end` (and `--timestamps`) accept plain seconds (`12.5`) or `MM:SS` / `HH:MM:SS` (`02:15`, `0:10:30.5`) across all offline commands:

```powershell
# Re-render .s1rec offline at any viewport, speed, trim window, or UI preset
uv run --project tools/recorder python -m tools.recorder render recordings/match.s1rec -o recordings/fight_slowmo.mp4 --profile agent --start 0:12 --end 0:18 --speed 0.5 --overlay-info

# Inspect metadata, duration, alive spans, fleet IDs, and kill announcements
uv run --project tools/recorder python -m tools.recorder inspect recordings/match.s1rec

# Export reconstructed per-tick entity kinematics to CSV or JSONL for analysis/
uv run --project tools/recorder python -m tools.recorder export recordings/match.s1rec -o recordings/traj.csv --tracked-only --ships-only

# Extract crisp PNG frames or a tiled contact sheet (supports --start / --end trimming)
uv run --project tools/recorder python -m tools.recorder frames recordings/match.s1rec -o recordings/frames --start 0:10 --end 0:20 --interval 2.0 --contact-sheet
```

### Original Spaceone.io Archive Conversion (`original`)
Convert archived original Spaceone.io recordings (`reference/space1-original/server-ansible/record/playback/*`) via the archived WASM frontend. Short recording IDs (e.g. `2LTLT1~F`) resolve automatically, and top-level `inspect`/`render`/`frames`/`export` also auto-detect original files:

```powershell
# Catalog playable original recordings (skips 0-byte/handshake-only captures unless --all)
uv run --project tools/recorder python -m tools.recorder original list
uv run --project tools/recorder python -m tools.recorder original list --detailed

# Inspect alive segments, borders, player names, dash counts, and kill announcements
uv run --project tools/recorder python -m tools.recorder original inspect 2LTLT1~F

# Render a trimmed slice at agent resolution with dev telemetry overlay (supports MM:SS)
uv run --project tools/recorder python -m tools.recorder original render 2LTLT1~F -o recordings/orig_clip.mp4 --profile agent --start 1:30 --end 1:50 --overlay-info

# Render slow-motion or distraction-free low graphics at a specific viewport
uv run --project tools/recorder python -m tools.recorder original render 2LTLT1~F -o recordings/orig_slow.mp4 --viewport 1280x720 --graphics low --start 10:00 --end 10:06 --speed 0.5 --no-fadeout

# Extract keyframes / contact sheet from a trimmed original window
uv run --project tools/recorder python -m tools.recorder original frames 2LTLT1~F -o recordings/orig_frames --start 1:30 --end 1:42 --interval 2.0 --contact-sheet --profile agent

# Export original WorldUpdate entity kinematics to CSV or JSONL
uv run --project tools/recorder python -m tools.recorder original export 2LTLT1~F -o recordings/orig_traj.csv --start 1:30 --end 1:50 --tracked-only --ships-only
```

Original-specific flags:
- `--graphics high|medium|low`: Maps directly to `window.core.setGraphics(...)` (`low` hides starfield, glow, trails, and particles for clean kinematic observation).
- `--no-fadeout`: Suppresses the black death/spawn fadeout overlay when inspecting spawn/death transitions.
- `--allow-remote-fonts`: Fetches Google Fonts `Exo 2` online (offline default uses a local `@font-face` fallback so `FontDetect` still renders the Leaderboard deterministically offline).

---

## 4. Multimodal AI Clip Guidelines

When recording clips for the AI agent to watch via `read_file`:
- **Optimal Clip Length**: Keep clips between **15 and 25 seconds** (`--duration 20`). Longer videos bloat token budgets; split long sessions into multiple focused `.mp4` renders via `--start` / `--end`.
- **Optimal Preset**: Always prefer **`--profile agent`** (`960x540 @ 30fps`, CRF `24`, ~2–4 MB per 20s clip) for routine multimodal reviews, and use **`--speed 0.5 --overlay-info`** on a trimmed 4–6s slice when inspecting fast micro-mechanics (bullet spawn muzzle offset, ship separation bounce, turn curvature).
- **Pair Video + Data**: Keep the `.s1rec` file! Watch the `.mp4` with `read_file` to spot behavioral/visual issues, then run `export` on the exact same `.s1rec` to inspect exact numeric coordinates/velocities in Python.

---

## 5. Agentic Playbooks

### Playbook A: Physics Tuning & Visual Parity
1. Start the game server (`dotnet run --project Game.Engine`) in the background.
2. Spawn test bots (e.g. `HumanoidBot` or a scripted calibration bot):
   ```powershell
   dotnet run --project Game.Util -- --server http://localhost:5000 player robots --world default --type-name Game.Robots.Framework.HumanoidBot --replicas 4 --name PhysBot
   ```
3. Record the top 2–3 fleets concurrently for 20s:
   ```powershell
   uv run --project tools/recorder python -m tools.recorder record --top 3 --duration 20 --profile agent --ui-preset clean --overlay-info --output-dir recordings/phys_run1
   ```
4. Inspect each `.mp4` via multimodal `read_file` alongside `export ... --ships-only` CSV trajectories against `reference/space1-original/recordings/` (`analysis/`).
5. Re-render interesting 5-second maneuvers at `0.5x` slow motion (`render ... --start 8 --end 13 --speed 0.5`).

### Playbook B: Bot AI Behavior Evaluation (`HumanoidBot` / `ContextRobot`)
1. Spawn bots with targeted parameters (`--level`, `--playstyle`, or `--bot-params`):
   ```powershell
   dotnet run --project Game.Util -- --server http://localhost:5000 player robots --world default --type-name Game.Robots.Framework.HumanoidBot --name EvalPro --level 0.9 --playstyle Aggressive
   ```
2. Record waiting automatically for the bot to connect and spawn, stopping cleanly if it dies:
   ```powershell
   uv run --project tools/recorder python -m tools.recorder record --player-name EvalPro --wait-for-target 15 --wait-for-spawn --stop-on-death --duration 25 --profile agent --overlay-info -o recordings/eval_pro.mp4
   ```
3. Watch `recordings/eval_pro.mp4` via `read_file` to verify aiming lead, bullet dodging, danger-zone avoidance, and boost split timing.

### Playbook C: Rendering, Viewport, UI & Spatial Audio Verification
Render one `.s1rec` across multiple viewports and UI settings without restarting the game:
```powershell
uv run --project tools/recorder python -m tools.recorder render recordings/match.s1rec -o recordings/hd.mp4 --profile hd
uv run --project tools/recorder python -m tools.recorder render recordings/match.s1rec -o recordings/clean_1000x500.mp4 --viewport 1000x500 --ui-preset clean --no-audio
```
Open the `.mp4` with `read_file` to verify PixiJS glow/particles, DOM HUD scaling, and spatialized stereo Web Audio SFX timing.

### Playbook D: Reproducible Bug Capture & PR Evidence
1. Reproduce the bug while recording `--duration 15` (or `--background --session repro` followed by `stop`).
2. Render a crisp `--profile agent` or `human` MP4 slice trimming directly around the anomaly (`--start ... --end ...`), inspect via `read_file`, and embed/reference results in your walkthrough.

### Playbook E: Original vs. Remake Physics Visual & Digital Twin Comparison
1. Mine clean, low-jitter original gameplay segments by physics regime:
   ```powershell
   uv run --project analysis python -m analysis mine-clips --regime multi_steady_far_cursor --duration 15 --top-k 5
   uv run --project analysis python -m analysis mine-clips --regime spawn_shootback_births --duration 12 --top-k 5
   ```
   *(Or manually inspect archived captures with `uv run --project tools/recorder python -m tools.recorder original list --detailed` and `original inspect 2LTLT1~F`.)*
2. Generate synchronized **Original vs. Remake Digital Twin** MP4 clips (`orig.mp4`, `remake_twin.mp4`, `side_by_side.mp4`, `overlay_50.mp4`) and numeric `scorecard.json` driven by the **exact same player inputs**:
   ```powershell
   uv run --project analysis python -m analysis twin --recording 2LTLT1~F --start 1:30 --end 1:45 -o recordings/twin_eval --profile agent
   # Optional: test variable estimated arrival lag or prototype a Python flocking law
   uv run --project analysis python -m analysis twin --recording 2LTLT1~F --start 1:30 --end 1:45 -o recordings/twin_jitter --apply-jitter --speed 0.5
   ```
3. Inspect `recordings/twin_eval/side_by_side.mp4` and `recordings/twin_eval/overlay_50.mp4` directly via multimodal `read_file` alongside `recordings/twin_eval/scorecard.json`.

> [!NOTE]
> **Original Client Visual Caveats**: Original WASM renders faithfully reproduce three client-side quirks from the archived game: (1) ships lag `~100 ms` via `INTERP_TIME = 100 ms` while bullets extrapolate forward (`vel / 40.0 * dt`), so explosions may appear ahead of lagged target ships; (2) archived packet-arrival jitter causes bullets to overshoot during network spikes; and (3) bullets fade in over `320 ms` (with `alpha / 8` head attenuation for the first `120–160 ms`), making shots appear late after firing. Cross-check exact coordinates with `original export`.
