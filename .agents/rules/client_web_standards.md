# Web Client & Rendering Standards

> [!IMPORTANT]
> **Trigger Paths**: `Game.Engine/wwwroot/**`
> **When to Read**: MUST be read before modifying the Pixi.js renderer, client networking, HUD components, or asset pipelines.

## 1. Core Principles & Stack
- **Framework**: HTML5 Canvas / WebGL via Pixi.js (`pixi.js`, `pixi-layers`, `pixi-particles`).
- **Styling**: Modular SCSS (7-1 directory pattern: `abstracts/`, `base/`, `components/`, `layout/`, `views/`) adhering to strict BEM naming methodology and design system tokens specified in [`.agents/rules/design_standards.md`](./design_standards.md).
- **Render Interpolation**: The client receives snapshot updates from the server and must interpolate entity positions and rotations smoothly across render frames to prevent stuttering.
- **Sprite Atlas Precision**: All ship skins, projectiles, foods, and particles must map to texture atlases (`reference/space1-original/assets/atlas/`) with exact UV frame boundaries.
- **Input Handling**: Capture mouse position and keyboard events, computing normalized heading vectors and firing state for WebSocket transmission.

## 2. Declarative Code Standards (Golden Patterns)

```javascript
// Frame interpolation for smooth movement
const alpha = (now - lastServerUpdate) / serverTickInterval;
interpolatedX = prevX + (targetX - prevX) * Math.min(1.0, alpha);
sprite.position.set(interpolatedX, interpolatedY);

// Sprite creation from preloaded texture atlas
const shipTexture = PIXI.Texture.from('Ship_Red.png');
const shipSprite = new PIXI.Sprite(shipTexture);
shipSprite.anchor.set(0.5, 0.5);
```

---

## 3. Anti-Pattern & Pitfall Traps

| Anti-Pattern Trap | Why It Fails | Golden Pattern |
| :--- | :--- | :--- |
| **Snapping positions directly on packet receive** | Results in jarring visual jitter whenever network packets arrive unevenly. | Store previous & current server states; interpolate position smoothly using render delta-time. |
| **Loading loose images individually** | Increases HTTP requests and breaks batch rendering in WebGL. | Pack textures into consolidated sprite atlases (`.json` + `.png`) and load via cache. |
| **Direct DOM manipulation inside render loop** | Forces layout reflows on every 60 FPS frame, degrading framerate. | Update canvas UI via Pixi.js display objects; keep HTML DOM changes to out-of-loop events. |
| **Using raw network `fleetID` directly for own-fleet visibility checks** | When a player dies, network `fleetID` resets to 0 while dying ships linger in cache, causing the player's own username to briefly flash on screen. | Track `ownFleetID` separately, retaining the player's last alive fleet ID through death until respawning or explicitly spectating. |
| **Injecting ephemeral arena IDs into browser address bar on world join** | Overwriting `window.location.hash` with ephemeral random arena IDs (`#xK92Lp`) causes bookmarks, page reloads, and server restarts to lose the player's intended game mode (e.g. RoboTrainer) and trigger false "Invalid Arena" modals. | Keep URL clean or use stable mode hashes (`#robo`); only encode instance IDs in shareable clipboard links (`#robo:xK92Lp`) and persist mode in `localStorage`. |
| **Treating `reference/space1-original/client/wasm-src/` C++ as final truth** | The archived C++ source may not correspond to the latest production build of Spaceone.io. | Cross-check visual and kinematic behavior against the **compiled WASM** (`tools/recorder original render` / `analysis twin`) and archived recordings. |

---

## 4. Code Documentation & Coordinate Clarity Standards

All rendering, networking, physics interpolation, and UI modules in `Game.Engine/wwwroot/src` must adhere to [`.agents/rules/typescript_standards.md`](./typescript_standards.md) Section 15.

### Key Documentation Guidelines for Client Modules:
1. **Coordinate System Disambiguation**:
   - Always state whether positions/velocities are in **World Coordinates** (game arena coordinates, center $(0,0)$, boundary $\pm \text{worldSize}$) or **Screen / Viewport Coordinates** (canvas pixel space $[0, \text{width}] \times [0, \text{height}]$).
2. **Kinematic Projection Units**:
   - Document time units (e.g. `performance.now()` in ms, FlatBuffers `DefinitionTime` in ms), velocities (pixels per ms), and angular velocities (radians per ms).
3. **Display Object & Memory Lifecycles**:
   - Document container attachment (`customContainer.addChild`), display layer assignment (`parentGroup`), and explicit teardown (`destroy({ children: true, texture: false })`).
4. **Theme & Atlas Mapping**:
   - Document SCSS selector matching semantics and atlas texture frame retrieval paths (`PIXI.Texture.from(...)`).

