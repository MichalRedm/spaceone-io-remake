namespace Game.Robots.Framework;

using Game.API.Common;
using Game.Robots.Senses;
using System;
using System.Collections.Generic;
using System.Numerics;
using System.Threading.Tasks;

/// <summary>
/// High-fidelity human-mimicking bot powered by smooth skill curves, polar virtual cursor kinematics,
/// shared zero-drop aiming/shooting, 24-ray kinematic context steering, and trajectory-verified dashing.
/// </summary>
public class HumanoidBot : Robot
{
    public BotParameters Parameters { get; private set; } = new BotParameters();

    public VirtualCursor Cursor { get; private set; }
    public OffScreenTracker OffScreenTracker { get; private set; }
    public AimAndShootController AimController { get; } = new AimAndShootController();
    public TacticalSteering TacticalSteering { get; } = new TacticalSteering();

    // Sensors
    public SensorFleets SensorFleets { get; private set; }
    public SensorBullets SensorBullets { get; private set; }
    public SensorFish SensorFish { get; private set; }
    public SensorAbandoned SensorAbandoned { get; private set; }
    private readonly List<ISense> _sensors = new();

    // Strategies
    private readonly List<IStrategy> _strategies = new();
    public IStrategy ActiveStrategy { get; private set; }
    private long _lastStrategyChange = 0;

    /// <summary>GameTime (ms) of the last initiated boost.</summary>
    public long LastBoostTime { get; private set; }

    /// <summary>Unit direction vector of the last initiated boost.</summary>
    public Vector2 LastBoostDirection { get; private set; }

    /// <summary>Friendly-fire immunity duration (ms) for newly abandoned ships after a split.</summary>
    public int AbandonBufferMs => (HookComputer?.Hook ?? Connection?.Hook)?.AbandonBuffer ?? 120;

    /// <summary>True while the bot's most recent boost is still active.</summary>
    public bool IsBoostActive
    {
        get
        {
            if (LastBoostTime <= 0) return false;
            int dur = (HookComputer?.Hook ?? Connection?.Hook)?.BoostDuration ?? 1000;
            return (GameTime - LastBoostTime) < dur;
        }
    }

    /// <summary>True when this bot currently holds #1 on the leaderboard.</summary>
    public bool IsLeader
    {
        get
        {
            var entries = Leaderboard?.Entries;
            return entries != null && entries.Count > 0 && entries[0]?.FleetID == FleetID;
        }
    }

    public HumanoidBot() : base()
    {
        Name = "Robot";

        Cursor = new VirtualCursor(this);
        OffScreenTracker = new OffScreenTracker(this);

        _sensors.Add(SensorFleets = new SensorFleets(this));
        _sensors.Add(SensorBullets = new SensorBullets(this));
        _sensors.Add(SensorFish = new SensorFish(this));
        _sensors.Add(SensorAbandoned = new SensorAbandoned(this));

        // Escape is unified smoothly into EngageStrategy and TacticalSteering.
        _strategies.Add(new Strategies.CruisingStrategy());
        _strategies.Add(new Strategies.EngageStrategy());
    }

    protected override Task OnSpawnAsync()
    {
        if (!Parameters.IsCustom)
        {
            Parameters.ApplySkillLevel(Parameters.SkillLevel, Parameters.Playstyle, Name?.GetHashCode());
        }

        OffScreenTracker.Clear();
        Cursor.Reset();
        AimController.Reset();
        TacticalSteering.Clear();
        LastBoostTime = 0;
        LastBoostDirection = Vector2.Zero;
        ActiveStrategy = null;
        _lastStrategyChange = 0;

        Log($"HumanoidBot '{Name}' spawned (Level: {Parameters.SkillLevel:F2}, Style: {Parameters.Playstyle}, Custom: {Parameters.IsCustom})!");
        return base.OnSpawnAsync();
    }

    protected override Task AliveAsync()
    {
        // Reset shooting (strategies explicitly enable it when firing or holding confirmation).
        Connection.ControlIsShooting = false;

        // 1. Update Sensors (zero-allocation indexed loop)
        for (int i = 0; i < _sensors.Count; i++)
        {
            _sensors[i].Sense();
        }

        // 2. Update Off-Screen Belief State & Per-Volley Bullet Perception
        OffScreenTracker.Update(GameTime);
        TacticalSteering.UpdatePerception(this);

        // 3. Evaluate Strategies with hysteresis and skill-scaled distraction noise
        IStrategy bestStrategy = ActiveStrategy;
        float bestUtility = ActiveStrategy?.EvaluateUtility(this) ?? -1f;
        const float hysteresis = 0.2f;

        for (int i = 0; i < _strategies.Count; i++)
        {
            var strategy = _strategies[i];
            float utility = strategy.EvaluateUtility(this);
            if (strategy != ActiveStrategy)
                utility -= hysteresis;

            if (Parameters.PerceptualNoise > 0.001f)
            {
                float noise = (float)(Random.Shared.NextDouble() + Random.Shared.NextDouble() - 1.0) * Parameters.PerceptualNoise;
                utility += noise;
            }

            if (utility > bestUtility)
            {
                bestUtility = utility;
                bestStrategy = strategy;
            }
        }

        if (ActiveStrategy != bestStrategy)
        {
            ActiveStrategy = bestStrategy;
            _lastStrategyChange = GameTime;
        }

        // 4. Maintain locked aim vector through server cooldown reset and 1-tick ShipWeaponVolley spawn
        // so strategy switches or dodging never twist newly fired bullets off target.
        if (!AimController.TryContinueShotHold(this))
        {
            ActiveStrategy?.Execute(this);
        }

        // Emergency Danger Zone Override: if already outside arena bounds, steer decisively inward.
        if (MathF.Abs(Position.X) > EffectiveWorldSize || MathF.Abs(Position.Y) > EffectiveWorldSize)
        {
            Cursor.SetTarget(Vector2.Zero, speed: MathF.Max(Parameters.CruisingSpeed, 0.45f));
        }

        // 5. Update Polar Virtual Cursor and transmit steering vector
        Cursor.Update(GameTime);
        SteerPointRelative(Cursor.GetRelativePosition());

        return base.AliveAsync();
    }

    /// <summary>Initiates a fleet boost while recording boost timestamp and direction for abandoned-ship reclaim.</summary>
    public void TriggerBoost(Vector2 direction)
    {
        LastBoostTime = GameTime;
        if (float.IsFinite(direction.X) && float.IsFinite(direction.Y) && direction.LengthSquared() > 1e-6f)
            LastBoostDirection = Vector2.Normalize(direction);
        else
            LastBoostDirection = new Vector2(MathF.Cos(Cursor.CurrentAngle), MathF.Sin(Cursor.CurrentAngle));

        Boost();
    }

    /// <summary>Returns the abandoned-ship sprite variant corresponding to this bot's own fleet color.</summary>
    public Sprites GetAbandonedSpriteForOwnFleet()
    {
        var mySprite = SensorFleets.MyFleet?.Sprite ?? Sprites.ship_gray;
        return mySprite switch
        {
            Sprites.ship_cyan => Sprites.ship_ab_cyan,
            Sprites.ship_blue => Sprites.ship_ab_blue,
            Sprites.ship_green => Sprites.ship_ab_green,
            Sprites.ship_orange => Sprites.ship_ab_orange,
            Sprites.ship_pink => Sprites.ship_ab_pink,
            Sprites.ship_red => Sprites.ship_ab_red,
            Sprites.ship_yellow => Sprites.ship_ab_yellow,
            Sprites.ship_zed => Sprites.ship_ab_red,
            _ => Sprites.ship_gray
        };
    }

    /// <summary>Checks whether <paramref name="worldPos"/> lies within the bot's visible viewport (plus margin).</summary>
    public bool IsPointInViewport(Vector2 worldPos, float margin = 0f)
    {
        var offset = worldPos - Position;
        return MathF.Abs(offset.X) <= (Parameters.ViewportWidth * 0.5f) + margin &&
               MathF.Abs(offset.Y) <= (Parameters.ViewportHeight * 0.5f) + margin;
    }

    /// <summary>Bullet speed in Remake world units per millisecond for the current fleet size.</summary>
    public float EffectiveBulletSpeed
    {
        get
        {
            var hook = HookComputer?.Hook ?? Connection?.Hook;
            int shipCount = Math.Max(1, SensorFleets.MyFleet?.Ships.Count ?? 1);
            float thrustConverter = hook?.ShotThrustConverter ?? 0.0013021f;
            float shotThrust = hook != null
                ? hook.CalculateShotThrust(shipCount)
                : MathF.Max(1.0f, MathF.Round(45.0f * MathF.Pow(shipCount, -0.32f), MidpointRounding.AwayFromZero));

            return shotThrust * thrustConverter * 10f;
        }
    }

    /// <summary>Maximum bullet travel range in Remake world units for the current fleet size.</summary>
    public float EffectiveBulletRange
    {
        get
        {
            var hook = HookComputer?.Hook ?? Connection?.Hook;
            int shipCount = Math.Max(1, SensorFleets.MyFleet?.Ships.Count ?? 1);
            int lifeMs = hook != null
                ? HookComputer.BulletLife(shipCount)
                : 1560;
            return EffectiveBulletSpeed * lifeMs;
        }
    }

    public Vector2? LeaderPosition
    {
        get
        {
            var entries = Leaderboard?.Entries;
            if (entries != null && entries.Count > 0)
            {
                var first = entries[0];
                if (first != null && first.FleetID != FleetID && first.Position != Vector2.Zero)
                    return first.Position;
            }
            return null;
        }
    }

    public uint? LeaderFleetID
    {
        get
        {
            var entries = Leaderboard?.Entries;
            if (entries != null && entries.Count > 0)
            {
                var first = entries[0];
                if (first != null && first.FleetID != FleetID)
                    return first.FleetID;
            }
            return null;
        }
    }

    /// <summary>Computes a human-jittered predictive aim point in world coordinates.</summary>
    public Vector2 ComputeHumanAimPoint(Vector2 targetPos, Vector2 targetVel)
    {
        var interceptPoint = InterceptionMath.CalculateInterceptPoint(Position, EffectiveBulletSpeed, targetPos, targetVel);
        var predictedAimPoint = Vector2.Lerp(targetPos, interceptPoint, Parameters.PredictiveAimFactor);

        if (Parameters.AimJitter > 0.001f)
        {
            var toAim = predictedAimPoint - Position;
            float dist = toAim.Length();
            if (dist > 0.001f)
            {
                float baseAngle = MathF.Atan2(toAim.Y, toAim.X);
                float jitter = (float)(Random.Shared.NextDouble() * 2.0 - 1.0) * Parameters.AimJitter;
                float jitteredAngle = baseAngle + jitter;
                predictedAimPoint = Position + new Vector2(MathF.Cos(jitteredAngle), MathF.Sin(jitteredAngle)) * dist;
            }
        }

        return predictedAimPoint;
    }

    public float EffectiveWorldSize => WorldSize > 0 ? (float)WorldSize : 3000f;

    public Vector2 ClampToSafePlayableArea(Vector2 worldPos, float buffer = -1f)
    {
        if (buffer < 0) buffer = Parameters.DangerZoneBuffer;
        float max = Math.Max(100f, EffectiveWorldSize - buffer);
        return new Vector2(
            Math.Clamp(worldPos.X, -max, max),
            Math.Clamp(worldPos.Y, -max, max));
    }

    public bool IsNearDangerZone(float buffer = -1f)
    {
        if (buffer < 0) buffer = Parameters.DangerZoneBuffer;
        float limit = Math.Max(100f, EffectiveWorldSize - buffer);
        return MathF.Abs(Position.X) > limit || MathF.Abs(Position.Y) > limit;
    }

    public Vector2 GetDangerZoneRepulsion(float buffer = -1f)
    {
        if (buffer < 0) buffer = Parameters.DangerZoneBuffer;
        float limit = Math.Max(100f, EffectiveWorldSize - buffer);
        Vector2 repulsion = Vector2.Zero;

        if (Position.X > limit)
            repulsion.X = -(Position.X - limit);
        else if (Position.X < -limit)
            repulsion.X = (-limit - Position.X);

        if (Position.Y > limit)
            repulsion.Y = -(Position.Y - limit);
        else if (Position.Y < -limit)
            repulsion.Y = (-limit - Position.Y);

        if (MathF.Abs(Position.X) > EffectiveWorldSize || MathF.Abs(Position.Y) > EffectiveWorldSize)
        {
            var toCenter = -Position;
            if (toCenter.LengthSquared() > 0.001f)
                repulsion += Vector2.Normalize(toCenter) * 3000f;
        }

        return repulsion;
    }

    public override void ShootAt(Vector2 target)
    {
        if (CanShoot)
        {
            // Bypass Robot.ShootAt to keep VirtualCursor steering authoritative.
            Connection.ControlIsShooting = true;
        }
    }
}
