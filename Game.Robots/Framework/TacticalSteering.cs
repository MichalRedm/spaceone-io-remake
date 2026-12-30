namespace Game.Robots.Framework;

using System;
using System.Collections.Generic;
using System.Numerics;

/// <summary>
/// Zero-allocation 24-ray kinematic rollout context-steering and trajectory-verified defensive dash engine.
/// Evaluates real server turn rates, speed dip, and 3-phase boost kinematics against perceived enemy volleys.
/// </summary>
public sealed class TacticalSteering
{
    private const int RayCount = 24;
    private const int MaxActiveBullets = 48;
    private const int CruiseSteps = 5;
    private const float CruiseStepMs = 120f;
    private const float CruiseSubStepMs = 60f;
    private const float BulletScanRadius = 620f;
    private const float MinFreshBulletSpeed = 0.18f;
    private const float FreshBulletAssumedSpeed = 0.24f;

    private static readonly Vector2[] Rays = CreateRays(RayCount);
    private static readonly float[] RayAngles = CreateRayAngles(RayCount);
    private static readonly float[] BoostStepSpeedMultipliers = { 0.85f, 0.735f, 0.62f, 0.48f };

    private struct VolleyPerception
    {
        public long ReadyTime;
        public long LastSeenTime;
        public bool Noticed;
        public float ErrorAngle;
    }

    private struct BulletThreat
    {
        public Vector2 Position;
        public Vector2 Velocity;
        public float Radius;
    }

    private readonly Dictionary<uint, VolleyPerception> _volleyMemory = new(64);
    private readonly List<uint> _expiredKeys = new(32);
    private readonly List<BulletThreat> _activeBullets = new(MaxActiveBullets);
    private readonly float[] _rayScores = new float[RayCount];
    private readonly int[] _rayHits = new int[RayCount];
    private readonly float[] _rayBulletDanger = new float[RayCount];

    private Vector2 _lastChosenDir = new Vector2(1f, 0f);
    private long _lastDashDecisionTime = 0;

    /// <summary>True if at least one noticed enemy bullet volley is currently approaching within scan range.</summary>
    public bool HasPerceivedThreats => _activeBullets.Count > 0;

    /// <summary>Clears perception memory, steering hysteresis, and dash throttles on respawn.</summary>
    public void Clear()
    {
        _volleyMemory.Clear();
        _expiredKeys.Clear();
        _activeBullets.Clear();
        _lastChosenDir = new Vector2(1f, 0f);
        _lastDashDecisionTime = 0;
    }

    /// <summary>
    /// Updates per-volley human perception checks (reaction delay, notice roll, and angular error)
    /// and caches approaching bullets within the viewport for this tick.
    /// </summary>
    public void UpdatePerception(HumanoidBot bot)
    {
        _activeBullets.Clear();
        var myFleet = bot.SensorFleets.MyFleet;
        if (myFleet == null || myFleet.Ships.Count == 0)
            return;

        uint myFleetId = myFleet.ID;
        int myShips = myFleet.Ships.Count;
        Vector2 myCenter = myFleet.Center;
        float fleetRadius = ComputeFleetRadius(myShips);
        long now = bot.GameTime;

        var bullets = bot.SensorBullets.VisibleBullets;
        for (int i = 0; i < bullets.Count; i++)
        {
            var b = bullets[i];
            if (b.Group == null || b.Group.Owner == myFleetId)
                continue;

            if (!float.IsFinite(b.Position.X) || !float.IsFinite(b.Position.Y))
                continue;

            if (!bot.IsPointInViewport(b.Position, margin: 70f))
                continue;

            uint volleyKey = b.Group.ID != 0 ? b.Group.ID : b.ID;
            if (!_volleyMemory.TryGetValue(volleyKey, out var vp))
            {
                bool noticed = Random.Shared.NextDouble() < bot.Parameters.BulletDodgeProbability;
                float errAngle = ((float)Random.Shared.NextDouble() * 2f - 1f) * bot.Parameters.BulletDodgeAngularError;
                vp = new VolleyPerception
                {
                    ReadyTime = now + bot.Parameters.ReactionLatencyMs,
                    LastSeenTime = now,
                    Noticed = noticed,
                    ErrorAngle = errAngle
                };
            }
            else
            {
                vp.LastSeenTime = now;
            }
            _volleyMemory[volleyKey] = vp;

            if (!vp.Noticed || now < vp.ReadyTime)
                continue;

            if (_activeBullets.Count >= MaxActiveBullets)
                continue;

            Vector2 toCenter = myCenter - b.Position;
            float distSq = toCenter.LengthSquared();
            if (distSq > BulletScanRadius * BulletScanRadius || distSq < 1e-4f)
                continue;

            Vector2 vel = b.Momentum;
            if (!float.IsFinite(vel.X) || !float.IsFinite(vel.Y))
                continue;

            float velSq = vel.LengthSquared();
            if (velSq < 1e-6f)
                continue;

            // Fresh tick-0 bullets can carry sub-cruise initial momentum; floor to realistic speed along heading.
            if (velSq < MinFreshBulletSpeed * MinFreshBulletSpeed)
            {
                vel = vel * (FreshBulletAssumedSpeed / MathF.Sqrt(velSq));
                velSq = FreshBulletAssumedSpeed * FreshBulletAssumedSpeed;
            }

            float dist = MathF.Sqrt(distSq);
            float speed = MathF.Sqrt(velSq);
            float approachDot = Vector2.Dot(vel, toCenter) / (speed * dist);
            if (approachDot < -0.15f && dist > fleetRadius + 90f)
                continue;

            // Apply subtle perceived trajectory angle error for low/mid-skill bots.
            if (MathF.Abs(vp.ErrorAngle) > 0.005f)
            {
                float err = vp.ErrorAngle * 0.6f;
                float cos = MathF.Cos(err);
                float sin = MathF.Sin(err);
                vel = new Vector2(vel.X * cos - vel.Y * sin, vel.X * sin + vel.Y * cos);
            }

            _activeBullets.Add(new BulletThreat
            {
                Position = b.Position,
                Velocity = vel,
                Radius = b.Size > 0 ? b.Size : 5f
            });
        }

        _expiredKeys.Clear();
        foreach (var kvp in _volleyMemory)
        {
            if (now - kvp.Value.LastSeenTime > 1500)
                _expiredKeys.Add(kvp.Key);
        }
        for (int i = 0; i < _expiredKeys.Count; i++)
        {
            _volleyMemory.Remove(_expiredKeys[i]);
        }
    }

    /// <summary>
    /// Scores 24 steering headings via 600 ms kinematic rollouts (10 half-steps at 60 ms)
    /// incorporating real fleet turn rate, speed dip, bullet danger, wall repulsion, anti-clumping, and leader bias.
    /// </summary>
    public CruiseResult EvaluateCruise(
        HumanoidBot bot,
        Vector2 desiredInterestDir,
        float interestWeight,
        TrackedEnemy primaryTarget,
        Vector2 leaderBiasDir,
        float leaderBiasWeight)
    {
        var result = new CruiseResult
        {
            BestDirection = desiredInterestDir.LengthSquared() > 1e-4f ? Vector2.Normalize(desiredInterestDir) : _lastChosenDir,
            BestCruiseHits = 0,
            SoonestThreatMs = float.MaxValue,
            HasActiveBulletThreat = _activeBullets.Count > 0,
            MaxBulletDangerOnCurrentHeading = 0f
        };

        var myFleet = bot.SensorFleets.MyFleet;
        if (myFleet == null || myFleet.Ships.Count == 0)
            return result;

        int myShips = myFleet.Ships.Count;
        Vector2 myCenter = myFleet.Center;
        Vector2 myMomentum = myFleet.Momentum;
        var hook = bot.HookComputer?.Hook ?? bot.Connection?.Hook;

        float fleetRadius = ComputeFleetRadius(myShips);
        float cruiseSpeed = hook != null
            ? bot.HookComputer.ShipThrust(myShips) * hook.MaxMomentumCoefficient
            : 0.14f;
        float turnRate = hook != null ? hook.CalculateTurnRate(myShips) : 0.25f;
        float speedDip = hook != null && float.IsFinite(hook.SpeedDip) ? Math.Clamp(hook.SpeedDip, 0f, 0.95f) : 0.30f;

        float currentAngle = myMomentum.LengthSquared() > 1e-6f
            ? MathF.Atan2(myMomentum.Y, myMomentum.X)
            : bot.Cursor.CurrentAngle;
        Vector2 currentVelDir = new Vector2(MathF.Cos(currentAngle), MathF.Sin(currentAngle));

        Vector2 normInterest = desiredInterestDir.LengthSquared() > 1e-4f && float.IsFinite(desiredInterestDir.X) && float.IsFinite(desiredInterestDir.Y)
            ? Vector2.Normalize(desiredInterestDir)
            : currentVelDir;
        Vector2 normLeaderBias = leaderBiasDir.LengthSquared() > 1e-4f && float.IsFinite(leaderBiasDir.X) && float.IsFinite(leaderBiasDir.Y)
            ? Vector2.Normalize(leaderBiasDir)
            : Vector2.Zero;

        // Dominant incoming bullet direction for lateral-forward dodging preference (105°–130°).
        Vector2 domBulletDir = Vector2.Zero;
        if (_activeBullets.Count > 0)
        {
            Vector2 sumVel = Vector2.Zero;
            for (int b = 0; b < _activeBullets.Count; b++)
                sumVel += _activeBullets[b].Velocity;
            if (sumVel.LengthSquared() > 1e-6f)
                domBulletDir = Vector2.Normalize(sumVel);
        }

        float worldSize = bot.EffectiveWorldSize;
        float safeLimit = MathF.Max(100f, worldSize - bot.Parameters.DangerZoneBuffer);
        float hardLimit = MathF.Max(100f, worldSize - 40f);
        float dodgeScale = 0.45f + 0.85f * bot.Parameters.BulletDodgeSkill;
        float antiClumpScale = BotParameters.Lerp(0.45f, 1.0f, bot.Parameters.KitingSkill);
        float kitingSkill = bot.Parameters.KitingSkill;
        float safetyMargin = bot.Parameters.DodgeSafetyMargin;

        int currentHeadingIdx = 0;
        float bestHeadingDot = -2f;
        float maxBulletStep = turnRate * 3f; // 3 server ticks (120 ms) per cruise step

        Span<float> minDistSqs = stackalloc float[MaxActiveBullets];
        Span<float> minTimes = stackalloc float[MaxActiveBullets];
        int activeCount = _activeBullets.Count;

        for (int i = 0; i < RayCount; i++)
        {
            Vector2 ray = Rays[i];
            float rayAngle = RayAngles[i];

            float headingDot = Vector2.Dot(ray, currentVelDir);
            if (headingDot > bestHeadingDot)
            {
                bestHeadingDot = headingDot;
                currentHeadingIdx = i;
            }

            Vector2 simPos = myCenter;
            float simAngle = currentAngle;
            float bulletDanger = 0f;
            int rayHits = 0;
            Vector2 pos360 = myCenter;
            Vector2 pos600 = myCenter;

            float totalWallDanger = 0f;

            // Track per-bullet minimum squared clearance across all 10 half-steps (60..600 ms).
            for (int b = 0; b < activeCount; b++)
            {
                minDistSqs[b] = float.MaxValue;
                minTimes[b] = 600f;
            }

            for (int step = 0; step < CruiseSteps; step++)
            {
                float diff = WrapAngle(rayAngle - simAngle);
                float turnDelta = Math.Clamp(diff, -maxBulletStep, maxBulletStep);
                simAngle = WrapAngle(simAngle + turnDelta);
                float simSpeed = cruiseSpeed * (1f - speedDip * (MathF.Abs(diff) / MathF.PI));
                Vector2 stepVel = new Vector2(MathF.Cos(simAngle), MathF.Sin(simAngle)) * simSpeed;

                Vector2 midPos = simPos + stepVel * CruiseSubStepMs;
                simPos += stepVel * CruiseStepMs;
                float tMid = step * CruiseStepMs + CruiseSubStepMs;
                float tEnd = (step + 1) * CruiseStepMs;

                if (activeCount > 0)
                {
                    for (int b = 0; b < activeCount; b++)
                    {
                        var bt = _activeBullets[b];
                        Vector2 bpMid = bt.Position + bt.Velocity * tMid;
                        float dSqMid = Vector2.DistanceSquared(midPos, bpMid);
                        if (dSqMid < minDistSqs[b])
                        {
                            minDistSqs[b] = dSqMid;
                            minTimes[b] = tMid;
                        }

                        Vector2 bpEnd = bt.Position + bt.Velocity * tEnd;
                        float dSqEnd = Vector2.DistanceSquared(simPos, bpEnd);
                        if (dSqEnd < minDistSqs[b])
                        {
                            minDistSqs[b] = dSqEnd;
                            minTimes[b] = tEnd;
                        }
                    }
                }

                if (step == 2) pos360 = simPos;
                if (step == 4) pos600 = simPos;
            }

            for (int b = 0; b < activeCount; b++)
            {
                float hitRad = fleetRadius + _activeBullets[b].Radius + safetyMargin;
                float outerRad = hitRad + 45f;
                float dSq = minDistSqs[b];
                if (dSq >= outerRad * outerRad)
                    continue;

                float d = MathF.Sqrt(dSq);
                float t = minTimes[b];
                if (d < hitRad)
                {
                    rayHits++;
                    bulletDanger += 4.5f * (1.25f - t / 700f) * (1f + (hitRad - d) / MathF.Max(1f, hitRad));
                    if (t < result.SoonestThreatMs)
                        result.SoonestThreatMs = t;
                }
                else
                {
                    bulletDanger += 1.1f * (1f - (d - hitRad) / 45f) * (1.1f - t / 750f);
                }
            }

            // Wall / Danger Zone penalties evaluated at t=360 ms and t=600 ms.
            totalWallDanger += EvaluateWallDanger(pos360, safeLimit, hardLimit);
            totalWallDanger += EvaluateWallDanger(pos600, safeLimit, hardLimit);

            // Enemy fleet anti-clumping and larger-predator avoidance.
            float enemyDanger = 0f;
            foreach (var e in bot.OffScreenTracker.TrackedEnemies)
            {
                if (e.Certainty <= 0.35f) continue;
                float curDistSq = Vector2.DistanceSquared(myCenter, e.EstimatedPosition);
                if (curDistSq > 520f * 520f) continue;

                float enemyRad = ComputeFleetRadius(Math.Max(1, e.ShipCount));
                Vector2 ePos360 = e.EstimatedPosition + e.EstimatedVelocity * 360f;
                float d360 = Vector2.Distance(pos360, ePos360);

                // Hard anti-clump floor (prevents blobbing on equal/smaller fleets).
                float minSep = fleetRadius + enemyRad + 65f;
                if (d360 < minSep)
                {
                    enemyDanger += 3.8f * antiClumpScale * (1f - d360 / minSep);
                }

                // Larger enemy avoidance cone.
                if (e.ShipCount > myShips * 1.15f)
                {
                    float avoidDist = 290f + enemyRad;
                    if (d360 < avoidDist)
                    {
                        float ratioPenalty = Math.Clamp((float)e.ShipCount / Math.Max(1, myShips) - 1.0f, 0.2f, 2.5f);
                        enemyDanger += 2.2f * kitingSkill * ratioPenalty * (1f - d360 / avoidDist);
                    }
                }
            }

            // Tactical interest score.
            float score = interestWeight * MathF.Max(0f, Vector2.Dot(ray, normInterest));
            if (normLeaderBias != Vector2.Zero && leaderBiasWeight > 0f)
                score += leaderBiasWeight * Vector2.Dot(ray, normLeaderBias);

            score += 0.38f * headingDot;
            score += 0.14f * Vector2.Dot(ray, _lastChosenDir);

            // Lateral-forward bullet pass bias matching empirical human 105°–130° dodging (dot ≈ -0.25 to -0.65).
            if (domBulletDir != Vector2.Zero)
            {
                float bDot = Vector2.Dot(ray, domBulletDir);
                float passAlign = 1f - MathF.Min(1f, MathF.Abs(bDot + 0.45f) / 0.55f);
                score += 0.25f * bot.Parameters.BulletDodgeSkill * passAlign;
            }

            score -= bulletDanger * dodgeScale + totalWallDanger + enemyDanger;

            _rayScores[i] = score;
            _rayHits[i] = rayHits;
            _rayBulletDanger[i] = bulletDanger;
        }

        int bestIdx = 0;
        float bestScore = _rayScores[0];
        for (int i = 1; i < RayCount; i++)
        {
            if (_rayScores[i] > bestScore)
            {
                bestScore = _rayScores[i];
                bestIdx = i;
            }
        }

        result.BestCruiseHits = _rayHits[bestIdx];
        result.MaxBulletDangerOnCurrentHeading = _rayBulletDanger[currentHeadingIdx];

        // Gentle parabolic smoothing with neighbor rays when danger is low to keep paths organic.
        Vector2 chosenDir = Rays[bestIdx];
        if (_rayHits[bestIdx] == 0)
        {
            int prevIdx = (bestIdx - 1 + RayCount) % RayCount;
            int nextIdx = (bestIdx + 1) % RayCount;
            float s0 = _rayScores[prevIdx];
            float s1 = _rayScores[bestIdx];
            float s2 = _rayScores[nextIdx];
            float denom = s0 - 2f * s1 + s2;
            if (MathF.Abs(denom) > 1e-4f)
            {
                float offset = Math.Clamp(0.5f * (s0 - s2) / denom, -0.45f, 0.45f);
                float smoothAngle = RayAngles[bestIdx] + offset * (MathF.PI * 2f / RayCount);
                chosenDir = new Vector2(MathF.Cos(smoothAngle), MathF.Sin(smoothAngle));
            }
        }

        // Only apply organic wander noise when no active bullet threat exists so dodging stays razor sharp.
        if (_activeBullets.Count == 0 && bot.Parameters.SteeringNoiseAmplitude > 0.01f)
        {
            float noiseTime = bot.GameTime * 0.0028f + (bot.FleetID * 19.17f);
            float wanderAngle = (MathF.Sin(noiseTime) + MathF.Sin(noiseTime * 2.3f) * 0.5f) * bot.Parameters.SteeringNoiseAmplitude;
            float cos = MathF.Cos(wanderAngle);
            float sin = MathF.Sin(wanderAngle);
            chosenDir = new Vector2(chosenDir.X * cos - chosenDir.Y * sin, chosenDir.X * sin + chosenDir.Y * cos);
        }

        _lastChosenDir = chosenDir;
        result.BestDirection = chosenDir;
        return result;
    }

    /// <summary>
    /// Evaluates whether a defensive dash (lethal volley escape or surround/predator breakout)
    /// is warranted and verifies a safe 24-ray post-split boost corridor before authorizing it.
    /// </summary>
    public bool TryEvaluateDefensiveDash(HumanoidBot bot, in CruiseResult cruise, out Vector2 dashDir)
    {
        dashDir = Vector2.Zero;
        var myFleet = bot.SensorFleets.MyFleet;
        if (myFleet == null || myFleet.Ships.Count == 0)
            return false;

        int myShips = myFleet.Ships.Count;
        if (!bot.CanBoost || !bot.Parameters.DefensiveDashEnabled || myShips < bot.Parameters.MinimumShipsToDefensiveDash)
            return false;

        long minInterval = (long)BotParameters.Lerp(2400f, 1100f, bot.Parameters.DefensiveDashSkill);
        long surroundInterval = (long)BotParameters.Lerp(3400f, 2000f, bot.Parameters.SurroundEscapeSkill);
        if (bot.GameTime - _lastDashDecisionTime < minInterval)
            return false;

        Vector2 myCenter = myFleet.Center;

        // Trigger A: Unavoidable lethal volley on best cruising heading.
        bool triggerVolley = false;
        if (cruise.HasActiveBulletThreat && cruise.SoonestThreatMs <= 460f)
        {
            int lethalThreshold = myShips <= 5
                ? Math.Max(2, (int)MathF.Ceiling(myShips * 0.45f))
                : Math.Max(3, (int)MathF.Ceiling(myShips * 0.30f));
            triggerVolley = cruise.BestCruiseHits >= lethalThreshold
                || (cruise.BestCruiseHits >= myShips && cruise.BestCruiseHits >= 1);
        }

        // Trigger B: Multi-threat surround pinch, leader dogpile, or overwhelming predator close-in.
        bool triggerSurround = false;
        if (bot.Parameters.SurroundEscapeSkill >= 0.25f
            && myShips >= Math.Max(bot.IsLeader ? 5 : 6, bot.Parameters.MinimumShipsToDefensiveDash)
            && (bot.GameTime - _lastDashDecisionTime) >= surroundInterval)
        {
            int threatCount = 0;
            int combinedEnemyShips = 0;
            bool anyVeryClose = false;
            float largestThreatDist = float.MaxValue;
            int largestThreatShips = 0;
            Span<float> threatAngles = stackalloc float[12];
            int storedAngles = 0;

            foreach (var e in bot.OffScreenTracker.TrackedEnemies)
            {
                if (e.Certainty < 0.5f) continue;
                if (e.ShipCount < 2 && myShips > 3) continue;

                float d = Vector2.Distance(myCenter, e.EstimatedPosition);
                if (d > 440f) continue;

                threatCount++;
                combinedEnemyShips += e.ShipCount;
                if (d < 310f) anyVeryClose = true;

                if (e.ShipCount > largestThreatShips || (e.ShipCount == largestThreatShips && d < largestThreatDist))
                {
                    largestThreatShips = e.ShipCount;
                    largestThreatDist = d;
                }

                if (storedAngles < threatAngles.Length)
                {
                    Vector2 toE = e.EstimatedPosition - myCenter;
                    threatAngles[storedAngles++] = MathF.Atan2(toE.Y, toE.X);
                }
            }

            float maxSpread = 0f;
            for (int i = 0; i < storedAngles; i++)
            {
                for (int j = i + 1; j < storedAngles; j++)
                {
                    float spread = MathF.Abs(WrapAngle(threatAngles[j] - threatAngles[i]));
                    if (spread > maxSpread)
                        maxSpread = spread;
                }
            }

            float leaderMult = bot.IsLeader ? 1.25f : 1.0f;
            bool surrounded = threatCount >= 2
                && maxSpread >= 1.75f
                && combinedEnemyShips >= 10
                && (combinedEnemyShips * leaderMult) >= myShips * 1.20f
                && (anyVeryClose || cruise.HasActiveBulletThreat);

            bool predatorClose = largestThreatShips >= Math.Max(10, (int)(myShips * 1.85f))
                && largestThreatDist < 235f
                && cruise.HasActiveBulletThreat;

            triggerSurround = surrounded || predatorClose;
        }

        if (!triggerVolley && !triggerSurround)
            return false;

        if (bot.Parameters.BoostHesitancy > 0.001f && Random.Shared.NextDouble() < bot.Parameters.BoostHesitancy)
            return false;

        // 24-ray post-split boost trajectory verification (4 steps × 120 ms = 480 ms).
        var hook = bot.HookComputer?.Hook ?? bot.Connection?.Hook;
        int nPost = Math.Max(1, myShips - (myShips / 2));
        float boostPeak = hook != null ? bot.HookComputer.BoostPeakSpeed(nPost) : 0.34f;
        float boostTurnStep = (hook != null ? hook.CalculateBoostTurnRate(nPost) : 0.06f) * 3f;
        float postRadius = ComputeFleetRadius(nPost) + 14f;
        float worldBound = MathF.Max(100f, bot.EffectiveWorldSize - 200f);

        Vector2 myMomentum = myFleet.Momentum;
        float startAngle = myMomentum.LengthSquared() > 1e-6f
            ? MathF.Atan2(myMomentum.Y, myMomentum.X)
            : bot.Cursor.CurrentAngle;
        Vector2 currentVelDir = new Vector2(MathF.Cos(startAngle), MathF.Sin(startAngle));

        int bestIdx = -1;
        int bestBoostHits = int.MaxValue;
        float bestScore = float.MinValue;
        float bestCorridorScore = float.MinValue;

        for (int i = 0; i < RayCount; i++)
        {
            Vector2 ray = Rays[i];
            float rayAngle = RayAngles[i];
            Vector2 simPos = myCenter;
            float simAngle = startAngle;
            bool rejected = false;
            int boostHits = 0;
            float minEnemyClearance = 600f;

            for (int step = 0; step < BoostStepSpeedMultipliers.Length; step++)
            {
                float diff = WrapAngle(rayAngle - simAngle);
                simAngle = WrapAngle(simAngle + Math.Clamp(diff, -boostTurnStep, boostTurnStep));
                float stepSpeed = boostPeak * BoostStepSpeedMultipliers[step];
                Vector2 stepVel = new Vector2(MathF.Cos(simAngle), MathF.Sin(simAngle)) * stepSpeed;

                Vector2 midPos = simPos + stepVel * CruiseSubStepMs;
                simPos += stepVel * CruiseStepMs;
                float tMid = step * CruiseStepMs + CruiseSubStepMs;
                float tEnd = (step + 1) * CruiseStepMs;

                if (MathF.Abs(simPos.X) > worldBound || MathF.Abs(simPos.Y) > worldBound)
                {
                    rejected = true;
                    break;
                }

                for (int b = 0; b < _activeBullets.Count; b++)
                {
                    var bt = _activeBullets[b];
                    float hitRad = postRadius + bt.Radius;
                    float hitRadSq = hitRad * hitRad;
                    if (Vector2.DistanceSquared(midPos, bt.Position + bt.Velocity * tMid) < hitRadSq
                        || Vector2.DistanceSquared(simPos, bt.Position + bt.Velocity * tEnd) < hitRadSq)
                    {
                        boostHits++;
                    }
                }

                foreach (var e in bot.OffScreenTracker.TrackedEnemies)
                {
                    if (e.Certainty < 0.45f) continue;
                    float eRad = ComputeFleetRadius(Math.Max(1, e.ShipCount));
                    Vector2 ePos = e.EstimatedPosition + e.EstimatedVelocity * tEnd;
                    float d = Vector2.Distance(simPos, ePos);
                    if (d < eRad + 65f)
                    {
                        rejected = true;
                        break;
                    }
                    float clearance = d - eRad;
                    if (clearance < minEnemyClearance)
                        minEnemyClearance = clearance;
                }

                if (rejected)
                    break;
            }

            if (rejected)
                continue;

            float corridorScore = (minEnemyClearance - 110f) * 0.02f;
            float score = -boostHits * 10f + corridorScore + 0.5f * Vector2.Dot(ray, currentVelDir);

            if (score > bestScore)
            {
                bestScore = score;
                bestIdx = i;
                bestBoostHits = boostHits;
                bestCorridorScore = corridorScore;
            }
        }

        if (bestIdx < 0)
            return false;

        bool accepted;
        if (triggerVolley)
        {
            accepted = bestBoostHits <= cruise.BestCruiseHits * 0.35f && bestBoostHits < nPost;
        }
        else
        {
            accepted = bestBoostHits <= 1 && bestCorridorScore > 0f;
        }

        if (!accepted)
            return false;

        dashDir = Rays[bestIdx];
        _lastDashDecisionTime = bot.GameTime;
        return true;
    }

    private static float EvaluateWallDanger(Vector2 pos, float safeLimit, float hardLimit)
    {
        float danger = 0f;
        float ax = MathF.Abs(pos.X);
        float ay = MathF.Abs(pos.Y);

        if (ax > hardLimit || ay > hardLimit)
            return 30f;

        if (ax > safeLimit)
        {
            float t = (ax - safeLimit) / MathF.Max(1f, hardLimit - safeLimit);
            danger += 6f * t * t;
        }
        if (ay > safeLimit)
        {
            float t = (ay - safeLimit) / MathF.Max(1f, hardLimit - safeLimit);
            danger += 6f * t * t;
        }
        return danger;
    }

    private static float ComputeFleetRadius(int shipCount) => 10f + 9.5f * MathF.Sqrt(Math.Max(1, shipCount));

    private static Vector2[] CreateRays(int count)
    {
        var rays = new Vector2[count];
        float step = (MathF.PI * 2f) / count;
        for (int i = 0; i < count; i++)
        {
            float angle = i * step;
            rays[i] = new Vector2(MathF.Cos(angle), MathF.Sin(angle));
        }
        return rays;
    }

    private static float[] CreateRayAngles(int count)
    {
        var angles = new float[count];
        float step = (MathF.PI * 2f) / count;
        for (int i = 0; i < count; i++)
            angles[i] = i * step;
        return angles;
    }

    private static float WrapAngle(float angle)
    {
        while (angle > MathF.PI) angle -= MathF.PI * 2f;
        while (angle < -MathF.PI) angle += MathF.PI * 2f;
        return angle;
    }
}
