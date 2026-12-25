namespace Game.Engine.Simulation;

using Game.API.Common.Models;
using System.Collections.Generic;

/// <summary>
/// Batch request payload for headless deterministic physics simulation via <c>--physics-sim</c>.
/// </summary>
public sealed class SimBatchRequest
{
    /// <summary>Scenarios to execute sequentially in isolated headless worlds.</summary>
    public List<SimScenarioRequest> Scenarios { get; set; } = new();
}

/// <summary>
/// Specification for a single deterministic simulation scenario.
/// </summary>
public sealed class SimScenarioRequest
{
    /// <summary>Logical name of the scenario.</summary>
    public string Name { get; set; } = "scenario";

    /// <summary>Explicit property overrides applied onto a cloned <see cref="Hook.Default"/>.</summary>
    public Dictionary<string, object> HookOverrides { get; set; } = new();

    /// <summary>Number of fixed ticks to advance after recording tick 0.</summary>
    public int TotalTicks { get; set; }

    /// <summary>Initial fleet center X coordinate in remake world units.</summary>
    public float StartCenterX { get; set; }

    /// <summary>Initial fleet center Y coordinate in remake world units.</summary>
    public float StartCenterY { get; set; }

    /// <summary>Initial authoritative fleet heading in radians.</summary>
    public float FleetAngle { get; set; }

    /// <summary>Initial unified turn sign (+1.0 CCW, -1.0 CW).</summary>
    public float FleetTurnSign { get; set; } = 1.0f;

    /// <summary>Optional display name for the simulated fleet.</summary>
    public string PlayerName { get; set; } = "DigitalTwin";

    /// <summary>Sprite name for simulated ships (e.g. <c>ship_cyan</c>).</summary>
    public string ShipSprite { get; set; } = "ship_cyan";

    /// <summary>Initial ships seeded directly into the fleet prior to tick 0.</summary>
    public List<SimInitialShip> InitialShips { get; set; } = new();

    /// <summary>Per-tick player inputs driving transitions <c>(tick - 1) -&gt; tick</c>.</summary>
    public List<SimTickInput> Inputs { get; set; } = new();

    /// <summary>Optional initial elapsed timestamp (ms) stamped onto tick 0 of emitted <c>.s1rec</c>.</summary>
    public uint InitialElapsedMs { get; set; } = 0;

    /// <summary>Optional output path for emitting a replayable <c>.s1rec</c> v1 archive.</summary>
    public string EmitS1RecPath { get; set; }
}

/// <summary>
/// Initial kinematic state for a single seeded ship.
/// </summary>
public sealed class SimInitialShip
{
    /// <summary>Initial X position in remake world units.</summary>
    public float X { get; set; }

    /// <summary>Initial Y position in remake world units.</summary>
    public float Y { get; set; }

    /// <summary>Initial X momentum in remake world units per millisecond.</summary>
    public float MomentumX { get; set; }

    /// <summary>Initial Y momentum in remake world units per millisecond.</summary>
    public float MomentumY { get; set; }

    /// <summary>Initial visual heading angle in radians.</summary>
    public float Angle { get; set; }

    /// <summary>Initial movement target heading angle in radians.</summary>
    public float AngleMovement { get; set; }

    /// <summary>Remaining spawn ramp ticks on the seeded ship.</summary>
    public int SpawnTicksRemaining { get; set; }

    /// <summary>True if the seeded ship starts in abandoned coasting state.</summary>
    public bool Abandoned { get; set; }
}

/// <summary>
/// Player control input applied before stepping a single simulation tick.
/// </summary>
public sealed class SimTickInput
{
    /// <summary>Zero-based input tick index driving transition <c>tick -&gt; tick + 1</c>.</summary>
    public int Tick { get; set; }

    /// <summary>Cursor aim offset X relative to fleet centroid in remake world units.</summary>
    public float AimTargetX { get; set; }

    /// <summary>Cursor aim offset Y relative to fleet centroid in remake world units.</summary>
    public float AimTargetY { get; set; }

    /// <summary>Whether boost/split is requested on this tick.</summary>
    public bool Boost { get; set; }

    /// <summary>Whether firing is requested on this tick.</summary>
    public bool Shoot { get; set; }

    /// <summary>Number of deterministic newborn ships to enqueue via <see cref="Game.Engine.Core.Fleet.EarnedShips"/>.</summary>
    public int AddShips { get; set; }

    /// <summary>Optional custom elapsed timestamp (ms) stamped onto the emitted <c>.s1rec</c> frame.</summary>
    public uint? ElapsedMs { get; set; }
}

/// <summary>
/// Batch simulation output returned by <c>--physics-sim</c>.
/// </summary>
public sealed class SimBatchResult
{
    /// <summary>Snapshot of <see cref="Hook.Default"/> from the exact running engine binary.</summary>
    public Hook DefaultHookSnapshot { get; set; }

    /// <summary>Per-scenario simulation traces.</summary>
    public List<SimScenarioResult> Results { get; set; } = new();
}

/// <summary>
/// Full authoritative trace for one simulated scenario.
/// </summary>
public sealed class SimScenarioResult
{
    /// <summary>Scenario identifier.</summary>
    public string Name { get; set; }

    /// <summary>Fixed timestep duration in milliseconds.</summary>
    public int StepTimeMs { get; set; }

    /// <summary>Emitted <c>.s1rec</c> output path if requested.</summary>
    public string EmittedS1RecPath { get; set; }

    /// <summary>Snapshots for ticks <c>0..TotalTicks</c>.</summary>
    public List<SimTickSnapshot> Ticks { get; set; } = new();
}

/// <summary>
/// Fleet and ship state captured at one fixed simulation tick.
/// </summary>
public sealed class SimTickSnapshot
{
    /// <summary>Discrete tick index (0 = initial seeded state).</summary>
    public int Tick { get; set; }

    /// <summary>Canonical world time in milliseconds.</summary>
    public uint TimeMs { get; set; }

    /// <summary>Computed fleet centroid X in remake world units.</summary>
    public float FleetCenterX { get; set; }

    /// <summary>Computed fleet centroid Y in remake world units.</summary>
    public float FleetCenterY { get; set; }

    /// <summary>Mean fleet momentum X in remake world units per millisecond.</summary>
    public float FleetMomentumX { get; set; }

    /// <summary>Mean fleet momentum Y in remake world units per millisecond.</summary>
    public float FleetMomentumY { get; set; }

    /// <summary>Authoritative fleet heading angle in radians.</summary>
    public float FleetAngle { get; set; }

    /// <summary>Authoritative unified fleet turn sign (+1.0 or -1.0).</summary>
    public float FleetTurnSign { get; set; }

    /// <summary>True when <c>world.Time &lt; fleet.BoostUntil</c>.</summary>
    public bool IsBoosting { get; set; }

    /// <summary>Snapshots of active and fleet-originating abandoned ships sorted by ID.</summary>
    public List<SimShipSnapshot> Ships { get; set; } = new();
}

/// <summary>
/// Per-ship authoritative state snapshot.
/// </summary>
public sealed class SimShipSnapshot
{
    /// <summary>World-unique entity ID.</summary>
    public uint Id { get; set; }

    /// <summary>Current authoritative X coordinate in remake world units.</summary>
    public float X { get; set; }

    /// <summary>Current authoritative Y coordinate in remake world units.</summary>
    public float Y { get; set; }

    /// <summary>Last committed anchor X coordinate used for client dead-reckoning.</summary>
    public float OriginalX { get; set; }

    /// <summary>Last committed anchor Y coordinate used for client dead-reckoning.</summary>
    public float OriginalY { get; set; }

    /// <summary>Velocity X in remake world units per millisecond.</summary>
    public float MomentumX { get; set; }

    /// <summary>Velocity Y in remake world units per millisecond.</summary>
    public float MomentumY { get; set; }

    /// <summary>Visual facing angle in radians.</summary>
    public float Angle { get; set; }

    /// <summary>Angular velocity in radians per millisecond.</summary>
    public float AngularVelocity { get; set; }

    /// <summary>Timestamp in milliseconds when anchor state was committed.</summary>
    public uint DefinitionTime { get; set; }

    /// <summary>Remaining spawn shootback ramp ticks.</summary>
    public int SpawnTicksRemaining { get; set; }

    /// <summary>True if the ship has been abandoned.</summary>
    public bool Abandoned { get; set; }

    /// <summary>Bitmask of <see cref="Game.Engine.Core.Fleet.ShipModeEnum"/> flags.</summary>
    public byte Mode { get; set; }
}
