# Agent Context Self-Maintenance Standards

> [!IMPORTANT]
> **Trigger Paths**: `.agents/**`
> **When to Read**: MUST be read upon completing features, changing tech stack dependencies, evolving physics models, or closing architectural debts.

To maintain `.agents/` as the single authoritative Source of Truth, all AI assistants must proactively maintain and refine documentation, schema context, and rules.

## Mandatory Maintenance Triggers

| Trigger Event | Action Required | Target File(s) |
| :--- | :--- | :--- |
| **Player-Facing Feature / Fix / Physics Change** | Add/merge a concise player-facing bullet (skip refactors, CI, bots, test worlds). | `Game.Engine/wwwroot/src/data/changelog.json` (per `.agents/rules/changelog_standards.md`) |
| **Major Feature Completed** | Mark task as `[x]`, add upcoming roadmap items, update objective. | `.agents/project_context.md` |
| **Dependency / Stack Change** | Document new library conventions, configs, or patterns. | Relevant rule in `.agents/rules/` |
| **Physics Model / API Evolution** | Update kinematic specs, network contracts, or equations. | `.agents/context/` |
| **Recurring Pitfall Resolved** | Add declarative guardrails and anti-pattern table rows. | Relevant rule in `.agents/rules/` |
| **CI / Build Modification** | Update local verification checklist and commands. | `.agents/rules/ci_standards.md` |

## Standard Maintenance Procedure
1. Review modified files (`git diff --stat`).
2. Update corresponding `.agents/context/` or `.agents/rules/` files.
3. Update `Repository Status` in `.agents/project_context.md`.
4. Stage and commit `.agents/` updates alongside feature code.
