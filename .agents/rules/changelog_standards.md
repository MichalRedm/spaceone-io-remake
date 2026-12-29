# Captain's Log & Player-Facing Changelog Standards

> [!IMPORTANT]
> **Trigger Paths**: `Game.Engine/wwwroot/src/data/changelog.json`, or **any PR introducing a player-visible change**.
> **When to Read**: MUST be read before editing `changelog.json` or finalizing any PR in Gate 4 (Context Self-Maintenance).

This rule document governs the in-game **Captain's Log** (`Game.Engine/wwwroot/src/data/changelog.json`), which is displayed directly to players in the main menu teaser (`#changelog-button`) and history modal (`#popup-changelog`).

---

## 1. Immutable Historical Archive Rule

> [!CAUTION]
> **Hard Prohibition**: Entries dated **`2018-11-12` (`Spaceone takedown`) or earlier** were written by the original Spaceone.io developer.
> **NEVER** edit, reword, fix typos in, reorder, merge, or delete any entry from `2018-11-12` through `2017-02-03`.

---

## 2. Mandatory Include vs. Exclude Decision Matrix

Before pushing a PR, evaluate whether your changes are visible or felt by players:

| Change Category | Action | Examples |
| :--- | :--- | :--- |
| **New Features / Modes / Arenas** | **MUST update** | New HUD elements, audio cues, settings, permanent game mode features, arena selector updates |
| **Physics / Balance Tuning** | **MUST update** | Player-noticeable changes to speed, turn rate, boost, split, flocking, bullet range/speed, Danger Zone |
| **Visual / UI / Audio Parity** | **MUST update** | Sprite redesigns, leaderboard/HUD styling, fonts, glow/border fixes, SFX additions |
| **Player-Felt Performance** | **MUST update** | Eliminating lag spikes, freezes, or major framerate drops in combat |
| **User-Visible Bug Fixes** | **MUST update** | Death camera bugs, reconnect failures, broken controls, wrong score/name display |
| **Internal Refactors / Chores** | **MUST skip** | Code reorganization, TypeScript/C# typing, formatting, lint fixes, dead code cleanup |
| **CI / Deps / Tooling** | **MUST skip** | GitHub Actions, Dependabot bumps, Vite/NuGet updates, `analysis/`, `tools/recorder/` |
| **Docs & Agent Governance** | **MUST skip** | `README.md`, `AGENTS.md`, `.agents/**` |
| **Tests Only** | **MUST skip** | Unit tests, parity tests, benchmark scripts |
| **Unofficial / Ambient Bot AI** | **MUST skip** | `HumanoidBot`, bot steering, personality/skill tuning, bot internals |
| **Temporary / Testing Worlds** | **MUST skip** | Ephemeral or experimental arenas (e.g., `Robo Trainer`, `Bot Hell`) that may be removed or renamed |

---

## 3. Writing & Formatting Standards

1. **Write for Players, Not Git Logs**: Translate engineering work into player-felt outcomes. Never include file names, class/method names, PR numbers, commit SHAs, or raw commit messages.
2. **Canonical Date & Order**: Use ISO-8601 UTC dates (`YYYY-MM-DD`). Keep entries strictly reverse-chronological (newest first) with no duplicate dates.
3. **Same-Day Merging Rule**: If `entries[0].date` already matches today's UTC date, append new bullets to `entries[0].changes` rather than creating a duplicate date entry.
4. **Lead Bullet Constraint (`changes[0]`)**: Because `#changelog-button` displays only `latest.changes[0]`, the **first bullet** must be the single highest-impact change and **≤ 55 characters**.
5. **Style & Length**: Sentence case, no trailing periods, 1–6 concise atomic bullets per date entry.

---

## 4. Anti-Pattern & Pitfall Traps

| Anti-Pattern Trap | Why It Fails | Golden Pattern |
| :--- | :--- | :--- |
| `"Fixed O(G*B) loop in renderer.ts"` | Exposes internal implementation details meaningless to players. | `"Eliminated freezes and lag in large fleet battles"` |
| `"Bump vite from 6.4.5 to 6.4.6 (#145)"` | Dependency chore with zero player-visible impact. | Skip entirely (`N/A — internal change` in PR body). |
| `"Improved HumanoidBot dodge steering"` | Discloses internal/unofficial bot AI and breaks immersion. | Skip entirely. |
| `"Added Bot Hell arena and tuned Robo Trainer"` | Mentions ephemeral testing arenas that may be removed. | Skip entirely. |
| Lead bullet of 90+ characters | Overflows or crowds the main menu `#changelog-button` teaser. | Keep `changes[0]` concise (≤ 55 characters). |
| Editing `2017-03-14` typo `"Bandwitdh"` | Corrupts the original developer's historical archive. | Leave all entries `<= 2018-11-12` byte-for-byte untouched. |
