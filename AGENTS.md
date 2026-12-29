# AGENTS.md - Master Instructions & Context for AI Assistants

Welcome to the **Spaceone.io Remake** repository! This file serves as the primary entry point, high-level context map, and deterministic rule routing matrix for AI coding assistants.

---

## 🏛️ Project Architecture & Overview

This project remakes the classic 2D multiplayer fleet combat game **Spaceone.io** using a high-performance authoritative C# game server (based on Daud.io) and a WebGL/Pixi.js client. Gameplay sessions and original assets are preserved in `reference/space1-original/` to drive exact visual fidelity and empirical ML physics calibration in `analysis/`.

---

## 🚦 Mandatory Rule Routing Matrix

Before writing or modifying any code, consult the [**Codebase Map & Architectural Atlas**](.agents/context/codebase_map.md) to immediately locate target files without blind exploratory searches. Then identify your target area and **read the corresponding rule file FIRST**:

| When working on / modifying... | Target Paths / Globs | Mandatory File to Read FIRST | Key Invariants & Pitfalls to Check |
| :--- | :--- | :--- | :--- |
| **All Subsystems (Fast Lookup)** | `*` | [`.agents/context/codebase_map.md`](.agents/context/codebase_map.md) | • Instant symbol-to-file resolution; bypass blind recursive greps<br>• Respect search exclusions (`reference/`, `bin/`, `obj/`, `dist/`) |
| **Game Server, C# & Physics Engine** | `Game.Engine/**`, `Game.API.*/**`, `Game.Registry/**`, `Game.Util/**` | [`.agents/rules/csharp_standards.md`](.agents/rules/csharp_standards.md)<br>[`.agents/rules/game_engine_standards.md`](.agents/rules/game_engine_standards.md)<br>[`.agents/context/physics_model.md`](.agents/context/physics_model.md) | • Zero-allocation hot paths & GC pause prevention<br>• Fixed-timestep tick loop invariants<br>• Thread safety & spatial partitioning (RBush)<br>• FlatBuffers protocol synchronization |
| **Web Client, UI & Rendering** | `Game.Engine/wwwroot/**` | [`.agents/rules/client_web_standards.md`](.agents/rules/client_web_standards.md)<br>[`.agents/rules/design_standards.md`](.agents/rules/design_standards.md)<br>[`.agents/rules/typescript_standards.md`](.agents/rules/typescript_standards.md) | • 7-1 SCSS & BEM styling architecture<br>• Pixel-perfect arcade UI visual parity<br>• Pixi.js sprite atlas coordinate mapping<br>• Render interpolation & smooth camera lag<br>• Strict TS & zero implicit any |
| **Audio Engine & Procedural SFX Design** | `Game.Engine/wwwroot/src/audio/**`, `Game.Engine/wwwroot/audio/**`, `tools/sfx/**` | [`.agents/rules/audio_standards.md`](.agents/rules/audio_standards.md)<br>[`.agents/rules/typescript_standards.md`](.agents/rules/typescript_standards.md) | • Harmonic partitioning (unpitched combat bass vs pitch-locked melody)<br>• Pure Hadamard FDN hall + zero-phase EQ + LAME V0<br>• Solo + multi-voice stress-mix multimodal listening gate<br>• Zero-dependency Web Audio mixing & own-fleet coalescing |
| **Gameplay Recording & Replay Tooling** | `tools/recorder/**`, `Game.Engine/wwwroot/src/replay/**` | [`.agents/skills/gameplay-recording/SKILL.md`](.agents/skills/gameplay-recording/SKILL.md)<br>[`.agents/rules/typescript_standards.md`](.agents/rules/typescript_standards.md) | • Isolated `uv` env (`tools/recorder/.venv`)<br>• `.s1rec` observer capture + offline PixiJS/WASM MP4 render (`original render` for archived Spaceone.io)<br>• `MM:SS` / `HH:MM:SS` range trimming & 15–25s `--profile agent` clips for multimodal `read_file` |
| **Vector Graphics & Asset Engineering** | `Game.Engine/wwwroot/img/**`, `.agents/skills/vector-graphics-engineering/**` | [`.agents/skills/vector-graphics-engineering/SKILL.md`](.agents/skills/vector-graphics-engineering/SKILL.md)<br>[`.agents/rules/design_standards.md`](.agents/rules/design_standards.md) | • Retro-neon vector fidelity & multi-pass glow filters<br>• Alpha transparency & zero black background bounding boxes<br>• Perceptual visual diff verification (RMSE, IoU)<br>• Exact tile count and dimension parity with `textureMap_*.scss` |
| **Visual Reverse-Engineering & Parity** | `reference/space1-original/**`, `.agents/skills/visual-reverse-engineering/**` | [`.agents/skills/visual-reverse-engineering/SKILL.md`](.agents/skills/visual-reverse-engineering/SKILL.md) | • Quantitative human-indistinguishability validation thresholds<br>• Zero-alpha RGB normalization before diffing<br>• Automated font recognition via Chamfer distance<br>• Mandatory verification exit code 0 gate before PR |
| **Robots & AI Behaviors** | `Game.Robots/**` | [`.agents/rules/csharp_standards.md`](.agents/rules/csharp_standards.md)<br>[`.agents/rules/robot_ai_standards.md`](.agents/rules/robot_ai_standards.md) | • Context-steering vector arithmetic<br>• Flocking & fleet avoidance heuristics<br>• Genetic algorithm controller constraints |
| **Physics Analysis & ML Tuning** | `analysis/**` | [`.agents/rules/physics_tuning_standards.md`](.agents/rules/physics_tuning_standards.md) | • Ground-truth telemetry loss metrics<br>• Kinematic feature extraction & curve fitting<br>• Isolated dataset generation scripts |
| **CI & Local Verification** | Monorepo root / CI scripts | [`.agents/rules/ci_standards.md`](.agents/rules/ci_standards.md) | • Multi-toolchain build checks (`dotnet`, `npm`, `python`)<br>• Clean output verification before pushing |
| **Captain's Log & Player-Facing Changelog** | `Game.Engine/wwwroot/src/data/changelog.json` (and any player-visible PR) | [`.agents/rules/changelog_standards.md`](.agents/rules/changelog_standards.md) | • Never edit historical entries `<= 2018-11-12`<br>• Player-centric wording, no internals/bots/test worlds<br>• Lead bullet `changes[0]` ≤ 55 chars |
| **Git, Commits, CI, PRs & Issues** | Source control operations | [`.agents/skills/git-pr-workflow/SKILL.md`](.agents/skills/git-pr-workflow/SKILL.md)<br>[`.agents/rules/git_and_pr_standards.md`](.agents/rules/git_and_pr_standards.md) | • Atomic Conventional Commits (`feat(scope): ...`)<br>• Mandatory `.tmp_pr_body.md` for PR creation<br>• Hybrid issue protocol & pre-push local CI |

---

## 🔄 Operational Phase Gates

Every task must progress sequentially through these 5 lifecycle gates:

```
[ Gate 1: Rule & Contract Intake ] ➔ [ Gate 2: Implementation ] ➔ [ Gate 3: Local CI Verification ] ➔ [ Gate 4: Context Maintenance ] ➔ [ Gate 5: Git & PR Protocol ]
```

1. **Gate 1: Rule & Contract Intake (MANDATORY)**:
   - **Step 1 (Atlas First)**: Check [`.agents/context/codebase_map.md`](.agents/context/codebase_map.md) to identify target files and symbols directly, bypassing blind searches.
   - **Step 2 (Search Boundaries)**: Never run unbounded grep or directory searches across `reference/`, `bin/`, `obj/`, or `dist/`. For ambiguous discoveries, invoke the `research` subagent to preserve the primary context window.
   - **Step 3 (Rule Intake)**: Read the required rule files from the *Rule Routing Matrix* using `view_file`.
   - **Step 4 (Inspect Contracts)**: Inspect existing game hooks, models, or telemetry formats before altering logic.
2. **Gate 2: Implementation**:
   - Write clean, deterministic code adhering to golden patterns and avoiding anti-pattern traps in `.agents/rules/`.
3. **Gate 3: Local CI Verification**:
   - Execute all local verification commands (`dotnet build Game.Engine.sln`, client format & build, and `python analysis/verify_codebase_map.py`).
4. **Gate 4: Context Self-Maintenance**:
   - Follow [`.agents/skills/agent-maintenance/SKILL.md`](.agents/skills/agent-maintenance/SKILL.md) whenever engine mechanics, models, or roadmap items evolve.
   - For player-facing changes, update `Game.Engine/wwwroot/src/data/changelog.json` per [`.agents/rules/changelog_standards.md`](.agents/rules/changelog_standards.md).
   - **Mandatory Invariant**: Whenever adding, moving, deleting, or substantially refactoring key classes, files, or subsystems, you MUST update [`.agents/context/codebase_map.md`](.agents/context/codebase_map.md) in the same PR.
5. **Gate 5: Git & PR Protocol**:
   - Follow [`.agents/skills/git-pr-workflow/SKILL.md`](.agents/skills/git-pr-workflow/SKILL.md): Base branches on `origin/main` (`git checkout -b <branch> origin/main`), stage and commit with atomic Conventional Commits, audit commit ancestry (`git log origin/main..HEAD --oneline`), push and create PR via temporary `.tmp_pr_body.md`.

---

## ⚙️ Core CLI Tools & Build Commands

Always run these commands from their respective working directories:

| Purpose | Working Directory | Command |
| :--- | :--- | :--- |
| **Build Backend Solution** | Monorepo root | `dotnet build Game.Engine.sln` |
| **Run Game Server** | `Game.Engine` | `dotnet run` |
| **Install Client Packages** | `Game.Engine/wwwroot` | `npm install` |
| **Build Web Client** | `Game.Engine/wwwroot` | `npm run build` |
| **Format Client Code** | `Game.Engine/wwwroot` | `npm run format` |
| **Verify Codebase Map Links** | Monorepo root | `python analysis/verify_codebase_map.py` |

---

## 🚨 Operational Boundaries & Escalation

- **Always**:
  - Consult the *Mandatory Rule Routing Matrix* before writing or modifying code.
  - Treat the **compiled original WASM (`reference/space1-original/client/wasm/spaceone.io_wasm.{js,wasm}`) and rendered/archived recordings** as the ultimate source of truth for original Spaceone.io behavior. The C++ source in `reference/space1-original/client/wasm-src/` is a valuable reference, but it may not reflect the latest compiled version—always verify questionable details visually or empirically via `tools/recorder original render` / `analysis twin`.
  - Follow [git-pr-workflow](.agents/skills/git-pr-workflow/SKILL.md) for branch naming, atomic commits, pre-push commit ancestry audits (`git log origin/main..HEAD`), and PR creation via `.tmp_pr_body.md`.
  - Always base branches on `origin/main` (`git checkout -b <branch> origin/main`) to prevent dragging squash-merged commits into new PRs.
  - Verify backend compilation (`dotnet build`) and frontend bundling before committing.
- **Ask First (Human Escalation Gateways)**:
  - Introducing new native NuGet or npm dependencies.
  - Changing network serialization protocols or breaking backward compatibility.
  - Modifying core game loop tick frequency or spatial partitioning algorithms.
- **Never (Safety & Workflow Anti-Patterns)**:
  - Never commit `.env` files, secrets, tokens, or temporary debug logs.
  - Never suppress compiler warnings or linter errors to force builds to pass.
  - Never push directly to `main` without verified branch PR.

---

## 📁 Repository Layout & Navigation Map

- `AGENTS.md`: Master entry point & rule routing matrix (this file)
- `README.md`: Public project documentation
- `Game.Engine/`: Authoritative C# ASP.NET Core game server, physics simulation & WebSockets
  - `wwwroot/`: Pixi.js 2D frontend web client & game UI
- `Game.API.Common/` & `Game.API.Client/`: Shared networking contracts & API client library
- `Game.Robots/`: Autonomous bot logic, context steering & evolutionary algorithms
- `Game.Util/`: Server administration, stress testing & automation CLI tools
- `reference/space1-original/`: Original Spaceone.io assets, wasm client, decoders & telemetry recordings
- `analysis/`: Kinematic analysis scripts, physics experiments & ML parameter optimization
- `.agents/`: Agent configuration schema, rules, architectural context, and maintenance skills
  - `rules/`: Modular standards (`game_engine`, `client_web`, `design_standards`, `audio_standards`, `robot_ai`, `physics_tuning`, `ci`, `git_and_pr`, `agent_maintenance`)
  - `context/`: Deep domain context (`architecture_overview`, `physics_model`, `network_protocol`)
  - `skills/`: Project-specific skills (`git-pr-workflow`, `agent-maintenance`, `vector-graphics-engineering`, `visual-reverse-engineering`, `gameplay-recording`)
