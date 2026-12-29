namespace Game.Robots.Framework;

using System;
using System.Numerics;

/// <summary>
/// Shared human-like pre-aiming, flicking, and zero-drop firing controller used uniformly
/// across combat, defensive cruising shots, food collection, and post-boost abandoned-ship reclaiming.
/// </summary>
public sealed class AimAndShootController
{
    private long _flickStartTime;
    private long _abortUntil;
    private long _confirmUntil;
    private Vector2 _lockedAimOffset;
    private float _flickJitterAngle;
    private bool _hasFlickJitter;
    private long _hesitateUntil;
    private bool _rolledHesitationForShot;

    /// <summary>True while holding the aim vector awaiting server cooldown confirmation after firing.</summary>
    public bool IsConfirmingShot => _confirmUntil > 0;

    /// <summary>Resets all flick timers, confirmation holds, and per-flick jitter state.</summary>
    public void Reset()
    {
        _flickStartTime = 0;
        _abortUntil = 0;
        _confirmUntil = 0;
        _lockedAimOffset = Vector2.Zero;
        _flickJitterAngle = 0f;
        _hasFlickJitter = false;
        _hesitateUntil = 0;
        _rolledHesitationForShot = false;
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

        // 1. Brief shot-confirmation hold: keep aim and trigger active until the server resets
        // CooldownShoot (< 0.99) or 95 ms elapses so a turn-back cannot overwrite AimTarget before World.Step().
        if (_confirmUntil > 0)
        {
            if (bot.CooldownShoot < 0.99f || bot.GameTime >= _confirmUntil)
            {
                _confirmUntil = 0;
                _hasFlickJitter = false;
                _flickStartTime = 0;
                return false;
            }

            Vector2 heldTarget = bot.Position + _lockedAimOffset;
            bot.Cursor.SetTarget(heldTarget, speed: bot.Parameters.FlickAimSpeed);
            bot.ShootAt(heldTarget);
            return true;
        }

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

        // Beginners couple aim toward their current flight heading instead of snapping instant 180° backshots.
        float flightWeight = bot.Parameters.AimInFlightDirectionWeight;
        if (flightWeight > 0.02f && float.IsFinite(flightDir.X) && float.IsFinite(flightDir.Y) && flightDir.LengthSquared() > 1e-4f)
        {
            float flightAngle = MathF.Atan2(flightDir.Y, flightDir.X);
            float diff = WrapAngle(desiredAngle - flightAngle);
            desiredAngle = flightAngle + diff * (1f - flightWeight * 0.85f);
        }

        float aimRadius = MathF.Max(160f, dist);
        Vector2 aimPoint = bot.Position + new Vector2(MathF.Cos(desiredAngle), MathF.Sin(desiredAngle)) * aimRadius;

        // Under urgent dodge when CanShoot is true, only fire if already nearly aligned so we do not sacrifice evasion.
        if (deferForUrgentDodge && !bot.Cursor.IsAimedAtNextTick(bot.GameTime, aimPoint, 0.35f))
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
            long maxFlickWait = Math.Max(120L, (long)(bot.Parameters.ReactionLatencyMs * 0.75f));
            bool aligned = bot.Cursor.IsAimedAtNextTick(bot.GameTime, aimPoint, tol);
            long elapsed = bot.GameTime - _flickStartTime;

            if (aligned || (!allowAbort && elapsed >= maxFlickWait && bot.Cursor.IsAimedAtNextTick(bot.GameTime, aimPoint, MathF.Max(tol, 0.55f))))
            {
                _lockedAimOffset = aimPoint - bot.Position;
                _confirmUntil = bot.GameTime + 95;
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
