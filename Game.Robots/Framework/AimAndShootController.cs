namespace Game.Robots.Framework;

using System;
using System.Numerics;

/// <summary>
/// Shared human-like pre-aiming, flicking, and zero-drop firing controller used uniformly
/// across combat, defensive cruising shots, food collection, and post-boost abandoned-ship reclaiming.
/// </summary>
public sealed class AimAndShootController
{
    private enum ShotConfirmState
    {
        None = 0,
        AwaitingCooldownReset = 1,
        HoldingForVolleySpawn = 2
    }

    private ShotConfirmState _confirmState;
    private long _flickStartTime;
    private long _abortUntil;
    private long _confirmUntil;
    private long _cooldownResetGameTime;
    private Vector2 _lockedAimOffset;
    private float _flickJitterAngle;
    private bool _hasFlickJitter;
    private long _hesitateUntil;
    private bool _rolledHesitationForShot;

    /// <summary>True while holding the aim vector awaiting server cooldown confirmation and volley spawn.</summary>
    public bool IsConfirmingShot => _confirmState != ShotConfirmState.None;

    /// <summary>Resets all flick timers, confirmation holds, and per-flick jitter state.</summary>
    public void Reset()
    {
        _confirmState = ShotConfirmState.None;
        _flickStartTime = 0;
        _abortUntil = 0;
        _confirmUntil = 0;
        _cooldownResetGameTime = 0;
        _lockedAimOffset = Vector2.Zero;
        _flickJitterAngle = 0f;
        _hasFlickJitter = false;
        _hesitateUntil = 0;
        _rolledHesitationForShot = false;
    }

    /// <summary>
    /// Maintains the locked aim vector across the server's 2-tick firing pipeline:
    /// tick T0 consumes ShootRequested, resets CooldownShoot, and queues ShipWeaponVolley;
    /// tick T0+1 executes ShipWeaponVolley.Think() using Fleet.AimTarget to spawn bullets.
    /// Returns <c>true</c> while claiming the cursor for this tick.
    /// </summary>
    public bool TryContinueShotHold(HumanoidBot bot)
    {
        if (bot == null || _confirmState == ShotConfirmState.None)
            return false;

        if (_confirmState == ShotConfirmState.AwaitingCooldownReset)
        {
            if (bot.CooldownShoot < 0.99f)
            {
                // Server tick T0 accepted the shot and queued ShipWeaponVolley;
                // hold locked aim through tick T0+1 so bullets fire on target.
                _confirmState = ShotConfirmState.HoldingForVolleySpawn;
                _cooldownResetGameTime = bot.GameTime;
                _confirmUntil = bot.GameTime + 110;
                HoldLockedAim(bot, keepTrigger: false);
                return true;
            }

            if (bot.GameTime >= _confirmUntil)
            {
                ClearConfirmHold();
                return false;
            }

            HoldLockedAim(bot, keepTrigger: true);
            return true;
        }

        // HoldingForVolleySpawn: release once server GameTime advances to T0+1 (volley has fired)
        // or the safety timeout expires.
        if (bot.GameTime > _cooldownResetGameTime || bot.GameTime >= _confirmUntil)
        {
            ClearConfirmHold();
            return false;
        }

        HoldLockedAim(bot, keepTrigger: false);
        return true;
    }

    private void HoldLockedAim(HumanoidBot bot, bool keepTrigger)
    {
        Vector2 heldTarget = bot.Position + _lockedAimOffset;
        bot.Cursor.SetTarget(heldTarget, speed: MathF.Max(bot.Parameters.FlickAimSpeed, 0.95f));
        if (keepTrigger)
            bot.ShootAt(heldTarget);
    }

    private void ClearConfirmHold()
    {
        _confirmState = ShotConfirmState.None;
        _confirmUntil = 0;
        _cooldownResetGameTime = 0;
        _hasFlickJitter = false;
        _flickStartTime = 0;
    }

    /// <summary>
    /// Attempts to pre-aim and fire at <paramref name="targetPos"/> using smooth polar cursor tracking,
    /// deterministic kinematic lead, low-skill flight-direction coupling, and a brief shot confirmation hold.
    /// Returns <c>true</c> while claiming the cursor for this tick.
    /// </summary>
    public bool TryAimAndShoot(
        HumanoidBot bot,
        Vector2 targetPos,
        Vector2 targetVel,
        Vector2 flightDir,
        bool usePredictiveLead = true,
        float extraTolerance = 0f,
        bool allowAbort = false,
        bool deferForUrgentDodge = false)
    {
        if (bot == null)
            return false;

        if (!float.IsFinite(targetPos.X) || !float.IsFinite(targetPos.Y))
            return false;

        if (!float.IsFinite(targetVel.X) || !float.IsFinite(targetVel.Y))
            targetVel = Vector2.Zero;

        // 1. 2-phase shot-confirmation hold: keep aim locked through T0 (cooldown reset) and T0+1 (volley spawn).
        if (TryContinueShotHold(bot))
            return true;

        // 2. Opportunistic abort refractory window (food / abandoned-ship targets only).
        if (allowAbort && bot.GameTime < _abortUntil)
        {
            _flickStartTime = 0;
            _hasFlickJitter = false;
            return false;
        }

        // 3. Tight time-based pre-aim gate: CooldownShoot ramps UP from 0.0 (just fired) to 1.0 (ready).
        var hook = bot.HookComputer?.Hook ?? bot.Connection?.Hook;
        int shipCount = Math.Max(1, bot.SensorFleets.MyFleet?.Ships.Count ?? 1);
        int cooldownMs = hook != null ? hook.CalculateShotCooldown(shipCount) : 720;
        float remainingMs = (1f - Math.Clamp(bot.CooldownShoot, 0f, 1f)) * cooldownMs;
        bool readyOrPreAiming = bot.CanShoot || (!bot.Shooting && remainingMs <= bot.Parameters.PreAimWindowMs);

        if (!readyOrPreAiming)
        {
            _flickStartTime = 0;
            _hasFlickJitter = false;
            _rolledHesitationForShot = false;
            return false;
        }

        // 3b. Beginner shot-cadence hesitation (zero effect for Skilled/Pro where FireHesitationChance == 0).
        if (bot.Parameters.FireHesitationChance > 0.01f)
        {
            if (bot.GameTime < _hesitateUntil)
            {
                _flickStartTime = 0;
                _hasFlickJitter = false;
                return false;
            }

            if (bot.CanShoot && !_rolledHesitationForShot)
            {
                _rolledHesitationForShot = true;
                if (Random.Shared.NextDouble() < bot.Parameters.FireHesitationChance)
                {
                    _hesitateUntil = bot.GameTime + 220L + (long)(Random.Shared.NextDouble() * 340.0);
                    _flickStartTime = 0;
                    _hasFlickJitter = false;
                    return false;
                }
            }
        }

        // 4. Urgent dodge deferral: never pre-aim early into a lethal volley.
        if (deferForUrgentDodge && !bot.CanShoot)
        {
            _flickStartTime = 0;
            _hasFlickJitter = false;
            return false;
        }

        // 5. Range sanity check.
        Vector2 toRaw = targetPos - bot.Position;
        float rawDistSq = toRaw.LengthSquared();
        float maxRange = bot.EffectiveBulletRange * 1.05f;
        if (rawDistSq < 1f || rawDistSq > maxRange * maxRange)
        {
            _flickStartTime = 0;
            _hasFlickJitter = false;
            return false;
        }

        // 6. Kinematic lead + stable per-flick jitter + low-skill flight-direction coupling.
        Vector2 vel = usePredictiveLead ? targetVel : Vector2.Zero;
        Vector2 intercept = usePredictiveLead
            ? InterceptionMath.CalculateInterceptPoint(bot.Position, bot.EffectiveBulletSpeed, targetPos, vel)
            : targetPos;
        if (!float.IsFinite(intercept.X) || !float.IsFinite(intercept.Y))
            intercept = targetPos;

        Vector2 predicted = Vector2.Lerp(targetPos, intercept, bot.Parameters.PredictiveAimFactor);
        Vector2 toAim = predicted - bot.Position;
        float dist = toAim.Length();
        if (dist < 1e-3f)
            return false;

        if (!_hasFlickJitter)
        {
            _flickJitterAngle = ((float)Random.Shared.NextDouble() * 2f - 1f) * bot.Parameters.AimJitter;
            _hasFlickJitter = true;
        }

        float desiredAngle = MathF.Atan2(toAim.Y, toAim.X) + _flickJitterAngle;

        // Beginners struggle with wide off-axis / backwards flick shots; only shoot targets within
        // their comfortable forward arc instead of firing sideways into empty space.
        float flightWeight = bot.Parameters.AimInFlightDirectionWeight;
        if (flightWeight > 0.05f && float.IsFinite(flightDir.X) && float.IsFinite(flightDir.Y) && flightDir.LengthSquared() > 1e-4f)
        {
            float flightAngle = MathF.Atan2(flightDir.Y, flightDir.X);
            float offAxis = MathF.Abs(WrapAngle(desiredAngle - flightAngle));
            float maxBeginnerArc = BotParameters.Lerp(MathF.PI, 1.05f, flightWeight);
            if (offAxis > maxBeginnerArc)
            {
                _flickStartTime = 0;
                _hasFlickJitter = false;
                return false;
            }
        }

        float aimRadius = MathF.Max(260f, dist);
        Vector2 aimPoint = bot.Position + new Vector2(MathF.Cos(desiredAngle), MathF.Sin(desiredAngle)) * aimRadius;

        // Under urgent dodge when CanShoot is true, only fire if already nearly aligned so we do not sacrifice evasion.
        if (deferForUrgentDodge && !bot.Cursor.IsAimedAtNextTick(bot.GameTime, aimPoint, 0.22f))
        {
            return false;
        }

        // 7. Claim cursor and evaluate firing alignment against the angle that Update() will transmit this tick.
        bot.Cursor.SetTarget(aimPoint, speed: bot.Parameters.FlickAimSpeed);

        if (bot.CanShoot)
        {
            if (_flickStartTime == 0)
                _flickStartTime = bot.GameTime;

            float tol = bot.Parameters.FiringAngleTolerance + extraTolerance;
            long maxFlickWait = Math.Max(260L, (long)(bot.Parameters.ReactionLatencyMs * 1.4f));
            bool aligned = bot.Cursor.IsAimedAtNextTick(bot.GameTime, aimPoint, tol);
            long elapsed = bot.GameTime - _flickStartTime;

            if (aligned || (!allowAbort && elapsed >= maxFlickWait && bot.Cursor.IsAimedAtNextTick(bot.GameTime, aimPoint, MathF.Max(tol, 0.18f))))
            {
                _lockedAimOffset = aimPoint - bot.Position;
                _confirmState = ShotConfirmState.AwaitingCooldownReset;
                _cooldownResetGameTime = 0;
                _confirmUntil = bot.GameTime + 160;
                bot.ShootAt(aimPoint);
                _rolledHesitationForShot = false;
                _flickStartTime = 0;
                _hasFlickJitter = false;
                return true;
            }

            if (allowAbort && elapsed >= maxFlickWait)
            {
                _abortUntil = bot.GameTime + 350;
                _rolledHesitationForShot = false;
                _flickStartTime = 0;
                _hasFlickJitter = false;
                return false;
            }
        }
        else
        {
            // Keep flick timeout unset during pre-aim so cooldown waits never trigger premature aborts.
            _flickStartTime = 0;
        }

        return true;
    }

    private static float WrapAngle(float angle)
    {
        while (angle > MathF.PI) angle -= MathF.PI * 2f;
        while (angle < -MathF.PI) angle += MathF.PI * 2f;
        return angle;
    }
}
