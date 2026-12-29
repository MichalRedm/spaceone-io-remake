namespace Game.Robots.Strategies;

using Game.Robots.Framework;
using System;
using System.Numerics;

/// <summary>
/// Unified combat, smooth disengagement, 24-ray bullet dodging, trajectory-verified defensive
/// breakout dashing, and selective offensive finisher dashing strategy.
/// </summary>
public class EngageStrategy : IStrategy
{
    private const float MaxEngageOffscreenDist = 540f;
    private const float BulletActivationDist = 520f;

    private uint _targetFleetId = 0;
    private float _orbitSign = 0f;
    private long _nextOrbitFlipTime = 0;

    private long _dashCommitStart = 0;
    private long _dashCommitUntil = 0;
    private Vector2 _dashDir = Vector2.Zero;
    private Vector2 _dashTarget = Vector2.Zero;
    private long _lastOffDashTime = 0;

    public float EvaluateUtility(HumanoidBot bot)
    {
        var myFleet = bot.SensorFleets.MyFleet;
        if (myFleet == null || myFleet.Ships.Count == 0)
            return -1f;

        int myShips = myFleet.Ships.Count;
        Vector2 myCenter = myFleet.Center;
        TrackedEnemy bestEnemy = null;
        float maxUtility = -1f;
        float hysteresis = 0.22f * bot.Parameters.EngageUtilityMultiplier;

        bool farFromLeader = bot.LeaderPosition.HasValue
            && Vector2.DistanceSquared(myCenter, bot.LeaderPosition.Value) > 1800f * 1800f;

        // Only engage enemies that are directly visible or recently tracked within Remake combat range.
        foreach (var enemy in bot.OffScreenTracker.TrackedEnemies)
        {
            if (enemy.Certainty <= 0.05f) continue;

            float dist = Vector2.Distance(myCenter, enemy.EstimatedPosition);
            bool eligible = enemy.IsDirectlyVisible || (enemy.Certainty >= 0.25f && dist <= MaxEngageOffscreenDist);
            if (!eligible) continue;

            // While actively hunting a distant leader, do not chase off-screen non-leader enemies.
            if (farFromLeader
                && !enemy.IsDirectlyVisible
                && bot.Parameters.LeaderHuntTendency >= 0.70f
                && (!bot.LeaderFleetID.HasValue || enemy.FleetID != bot.LeaderFleetID.Value))
            {
                continue;
            }

            float normDist = Math.Clamp(dist / MaxEngageOffscreenDist, 0f, 1f);
            float distanceUtility = 1.0f - normDist;

            float ratio = (float)myShips / Math.Max(1, enemy.ShipCount);
            float urgencyBonus = 0f;
            if (ratio < 0.65f) urgencyBonus = 0.22f;
            else if (ratio > 1.45f) urgencyBonus = 0.20f;

            // Strong leader-hunt priority inside combat range.
            float leaderBonus = 0f;
            if (bot.LeaderFleetID.HasValue && enemy.FleetID == bot.LeaderFleetID.Value)
                leaderBonus = 0.55f * bot.Parameters.LeaderHuntTendency;

            float utility = (distanceUtility + urgencyBonus + leaderBonus) * bot.Parameters.EngageUtilityMultiplier * enemy.Certainty;

            if (_targetFleetId != 0 && enemy.FleetID == _targetFleetId)
                utility += hysteresis;

            if (utility > maxUtility)
            {
                maxUtility = utility;
                bestEnemy = enemy;
            }
        }

        // Activate combat/dodging when perceived enemy bullets are actively inbound.
        if (bot.TacticalSteering.HasPerceivedThreats)
        {
            var bullets = bot.SensorBullets.VisibleBullets;
            bool hasInbound = false;
            for (int i = 0; i < bullets.Count; i++)
            {
                var b = bullets[i];
                if (b.Group == null || b.Group.Owner == myFleet.ID)
                    continue;
                Vector2 toMe = myCenter - b.Position;
                if (toMe.LengthSquared() <= BulletActivationDist * BulletActivationDist
                    && Vector2.Dot(b.Momentum, toMe) > 0f)
                {
                    hasInbound = true;
                    break;
                }
            }

            if (hasInbound && maxUtility < bot.Parameters.EngageUtilityMultiplier * 1.4f)
            {
                maxUtility = bot.Parameters.EngageUtilityMultiplier * 1.5f;
                if (bestEnemy == null)
                {
                    float bestDistSq = float.MaxValue;
                    foreach (var enemy in bot.OffScreenTracker.TrackedEnemies)
                    {
                        float dSq = Vector2.DistanceSquared(enemy.EstimatedPosition, myCenter);
                        if (dSq < bestDistSq)
                        {
                            bestDistSq = dSq;
                            bestEnemy = enemy;
                        }
                    }
                }
            }
        }

        _targetFleetId = bestEnemy?.FleetID ?? 0;
        return maxUtility;
    }

    public void Execute(HumanoidBot bot)
    {
        var myFleet = bot.SensorFleets.MyFleet;
        if (myFleet == null || myFleet.Ships.Count == 0)
            return;

        if (_orbitSign == 0f)
            _orbitSign = (bot.FleetID % 2 == 0) ? 1f : -1f;

        int myShips = myFleet.Ships.Count;
        Vector2 myCenter = myFleet.Center;

        // Priority 1: Active dash commit window (hold flick toward verified dash vector until Boost fires).
        if (_dashCommitUntil > bot.GameTime && _dashTarget != Vector2.Zero)
        {
            bot.Cursor.SetTarget(_dashTarget, speed: bot.Parameters.FlickAimSpeed);
            if (bot.CanBoost && (bot.Cursor.IsAimedAtNextTick(bot.GameTime, _dashTarget, 0.38f) || bot.GameTime >= _dashCommitStart + 80))
            {
                bot.TriggerBoost(_dashDir);
                _dashCommitUntil = 0;
            }
            return;
        }

        TrackedEnemy target = _targetFleetId != 0 ? bot.OffScreenTracker.Get(_targetFleetId) : null;
        float dist = target != null ? Vector2.Distance(myCenter, target.EstimatedPosition) : float.MaxValue;

        // Priority 2: Compute desired tactical interest vector (smooth retreat -> spacing -> orbit -> pursuit).
        Vector2 desiredDir = myFleet.Momentum.LengthSquared() > 1e-6f
            ? Vector2.Normalize(myFleet.Momentum)
            : new Vector2(MathF.Cos(bot.Cursor.CurrentAngle), MathF.Sin(bot.Cursor.CurrentAngle));

        Vector2 leaderBiasDir = Vector2.Zero;
        float leaderBiasWeight = 0f;
        bool extremeRetreat = false;

        if (target != null && dist > 1e-3f)
        {
            Vector2 toEnemy = (target.EstimatedPosition - myCenter) / dist;
            float ratio = (float)myShips / Math.Max(1, target.ShipCount);

            if (dist < 420f && bot.GameTime >= _nextOrbitFlipTime)
            {
                _nextOrbitFlipTime = bot.GameTime + 1800L + (long)(Random.Shared.NextDouble() * 1400.0);
                float flipChance = Math.Clamp(0.28f + 0.30f * (1f - bot.Parameters.SkillLevel), 0.20f, 0.58f);
                if (Random.Shared.NextDouble() < flipChance)
                    _orbitSign = -_orbitSign;
            }

            Vector2 tangent = new Vector2(-toEnemy.Y * _orbitSign, toEnemy.X * _orbitSign);

            // Smooth extreme survival retreat (1 ship vs >=3, or 2 ships vs >=10).
            extremeRetreat = (myShips == 1 && target.ShipCount >= 3 && dist < 440f)
                || (myShips <= 2 && target.ShipCount >= 10 && dist < 380f);

            float radial;
            float tangWeight;
            if (extremeRetreat)
            {
                radial = -0.92f;
                tangWeight = 0.28f;
            }
            else
            {
                float desiredDist;
                if (ratio >= 1.35f)
                    desiredDist = bot.Parameters.PursuitDistance * 0.85f;
                else if (ratio >= 0.75f)
                    desiredDist = bot.Parameters.SafeDistance;
                else
                    desiredDist = bot.Parameters.SafeDistance * BotParameters.Lerp(1.15f, 1.45f, bot.Parameters.KitingSkill);

                radial = Math.Clamp((dist - desiredDist) / 140f, -0.85f, 0.90f);

                // Complete beginners charge eagerly toward targets (anti-clump floor in TacticalSteering still applies).
                if (bot.Parameters.SkillLevel < 0.25f)
                    radial = Math.Clamp(radial + 0.45f, -0.25f, 0.95f);

                tangWeight = MathF.Max(0.25f, 1f - MathF.Abs(radial) * 0.65f);
            }

            Vector2 combined = toEnemy * radial + tangent * tangWeight;
            if (combined.LengthSquared() > 1e-6f)
                desiredDir = Vector2.Normalize(combined);

            // Fighting-while-advancing bias toward the arena leader when not outmatched.
            if (bot.LeaderPosition.HasValue
                && bot.LeaderFleetID.HasValue
                && target.FleetID != bot.LeaderFleetID.Value
                && ratio >= 0.80f
                && bot.Parameters.LeaderHuntTendency > 0.50f)
            {
                Vector2 toLeader = bot.LeaderPosition.Value - myCenter;
                float toLeaderDistSq = toLeader.LengthSquared();
                if (toLeaderDistSq > 1f)
                {
                    leaderBiasDir = toLeader / MathF.Sqrt(toLeaderDistSq);
                    float baseBias = toLeaderDistSq > 1800f * 1800f ? 0.38f : 0.25f;
                    leaderBiasWeight = baseBias * bot.Parameters.LeaderHuntTendency;
                }
            }
        }

        CruiseResult cruise = bot.TacticalSteering.EvaluateCruise(
            bot,
            desiredDir,
            interestWeight: 1.0f,
            primaryTarget: target,
            leaderBiasDir: leaderBiasDir,
            leaderBiasWeight: leaderBiasWeight);

        // Priority 3: Trajectory-verified defensive / surround breakout dash.
        if (!bot.AimController.IsConfirmingShot
            && bot.TacticalSteering.TryEvaluateDefensiveDash(bot, in cruise, out Vector2 defDashDir))
        {
            StartDashCommit(bot, myCenter, defDashDir);
            return;
        }

        // Priority 4: Selective offensive finisher dash (only when clean, safe, and post-split stays dominant).
        if (!bot.AimController.IsConfirmingShot
            && target != null
            && target.IsDirectlyVisible
            && bot.CanBoost
            && bot.Parameters.OffensiveDashEnabled
            && myShips >= bot.Parameters.MinimumShipsToOffensiveDash
            && (myShips / 2) >= target.ShipCount * 1.1f
            && dist > 160f && dist < 390f
            && !cruise.HasActiveBulletThreat
            && bot.GameTime - _lastOffDashTime > 2600)
        {
            bool isTargetFleeing = Vector2.Dot(target.EstimatedVelocity, target.EstimatedPosition - myCenter) > 0f;
            bool worthwhile = target.ShipCount <= 6 || myShips >= target.ShipCount * 2.2f || isTargetFleeing;
            if (worthwhile && (bot.Parameters.BoostHesitancy <= 0.001f || Random.Shared.NextDouble() >= bot.Parameters.BoostHesitancy))
            {
                Vector2 toTarget = (target.EstimatedPosition - myCenter) / dist;
                Vector2 proj = myCenter + toTarget * 340f;
                float safeEdge = MathF.Max(100f, bot.EffectiveWorldSize - 260f);
                if (MathF.Abs(proj.X) < safeEdge && MathF.Abs(proj.Y) < safeEdge)
                {
                    Vector2 intercept = InterceptionMath.CalculateInterceptPoint(
                        myCenter,
                        bot.EffectiveBulletSpeed,
                        target.EstimatedPosition,
                        target.EstimatedVelocity);
                    Vector2 dashVec = intercept - myCenter;
                    if (!float.IsFinite(dashVec.X) || !float.IsFinite(dashVec.Y) || dashVec.LengthSquared() < 1e-4f)
                        dashVec = toTarget;
                    else
                        dashVec = Vector2.Normalize(dashVec);

                    _lastOffDashTime = bot.GameTime;
                    StartDashCommit(bot, myCenter, dashVec);
                    return;
                }
            }
        }

        // Priority 5: 1–2 tick pre-aim & zero-drop shot with urgent dodge protection for skilled bots.
        bool urgentDodge = cruise.HasActiveBulletThreat
            && cruise.SoonestThreatMs < 230f
            && cruise.MaxBulletDangerOnCurrentHeading >= 3.0f
            && bot.Parameters.SkillLevel >= 0.55f;

        // Priority 5a: During extreme survival retreat, harvest visible food/abandoned orbs in the forward escape cone.
        if (extremeRetreat
            && !urgentDodge
            && TryFindForwardEscapeOrb(bot, myCenter, cruise.BestDirection, 290f, out Vector2 escOrbPos, out Vector2 escOrbVel))
        {
            if (bot.AimController.TryAimAndShoot(
                bot,
                escOrbPos,
                escOrbVel,
                myFleet.Momentum,
                usePredictiveLead: true,
                extraTolerance: 0.05f,
                allowAbort: true,
                deferForUrgentDodge: true))
            {
                return;
            }
        }

        // Priority 5b: Opportunistic mid-combat dense abandoned-cluster reclaim.
        bool ownAbandonImmune = bot.LastBoostTime > 0 && (bot.GameTime - bot.LastBoostTime) < bot.AbandonBufferMs + 60;
        if (!urgentDodge
            && !ownAbandonImmune
            && bot.Parameters.ReclaimAbandonedSkill >= 0.35f
            && myShips < 22
            && (target == null || dist > 190f)
            && TryFindAbandonedCluster(bot, myCenter, 280f, out Vector2 midClusterPos, out Vector2 midClusterVel, out int midClusterCount)
            && midClusterCount >= 3)
        {
            if (bot.AimController.TryAimAndShoot(
                bot,
                midClusterPos,
                midClusterVel,
                myFleet.Momentum,
                usePredictiveLead: true,
                extraTolerance: 0.04f,
                allowAbort: true,
                deferForUrgentDodge: true))
            {
                return;
            }
        }

        // Priority 5c: Combat shot against primary target.
        if (target != null && dist <= MathF.Min(bot.EffectiveBulletRange * 0.95f, 580f))
        {
            bool aiming = bot.AimController.TryAimAndShoot(
                bot,
                target.EstimatedPosition,
                target.EstimatedVelocity,
                myFleet.Momentum,
                usePredictiveLead: true,
                extraTolerance: 0f,
                allowAbort: false,
                deferForUrgentDodge: urgentDodge);

            if (aiming)
                return;
        }

        // Priority 5d: Post-defensive-dash abandoned-ship reclaim when safe.
        if (!cruise.HasActiveBulletThreat
            && (target == null || dist > 360f)
            && bot.Parameters.ReclaimAbandonedSkill >= 0.15f
            && bot.LastBoostTime > 0
            && (bot.GameTime - bot.LastBoostTime) >= bot.AbandonBufferMs + 60
            && (bot.GameTime - bot.LastBoostTime) <= 3400)
        {
            if (TryFindAbandonedCluster(bot, myCenter, 460f, out Vector2 clusterPos, out Vector2 clusterVel, out _))
            {
                if (bot.AimController.TryAimAndShoot(
                    bot,
                    clusterPos,
                    clusterVel,
                    myFleet.Momentum,
                    usePredictiveLead: true,
                    extraTolerance: 0.08f,
                    allowAbort: true,
                    deferForUrgentDodge: true))
                {
                    return;
                }
            }
        }

        // Priority 6: Apply smooth context-steered navigation.
        float moveSpeed = cruise.HasActiveBulletThreat
            ? MathF.Max(bot.Parameters.CruisingSpeed, bot.Parameters.FlickAimSpeed * 0.78f)
            : bot.Parameters.CruisingSpeed;
        Vector2 moveTarget = bot.ClampToSafePlayableArea(myCenter + cruise.BestDirection * 380f);
        bot.Cursor.SetTarget(moveTarget, speed: moveSpeed);
    }

    private void StartDashCommit(HumanoidBot bot, Vector2 myCenter, Vector2 dir)
    {
        if (!float.IsFinite(dir.X) || !float.IsFinite(dir.Y) || dir.LengthSquared() < 1e-6f)
            return;

        _dashDir = Vector2.Normalize(dir);
        _dashTarget = myCenter + _dashDir * 350f;
        _dashCommitStart = bot.GameTime;
        _dashCommitUntil = bot.GameTime + 140;
        bot.Cursor.SetTarget(_dashTarget, speed: bot.Parameters.FlickAimSpeed);
    }

    private static bool TryFindForwardEscapeOrb(
        HumanoidBot bot,
        Vector2 myCenter,
        Vector2 escapeDir,
        float maxRange,
        out Vector2 orbPos,
        out Vector2 orbVel)
    {
        orbPos = Vector2.Zero;
        orbVel = Vector2.Zero;
        if (!float.IsFinite(escapeDir.X) || !float.IsFinite(escapeDir.Y) || escapeDir.LengthSquared() < 1e-4f)
            return false;

        Vector2 normEscape = Vector2.Normalize(escapeDir);
        float safeLimit = MathF.Max(100f, bot.EffectiveWorldSize - 260f);
        float minRangeSq = 15f * 15f;
        float maxRangeSq = maxRange * maxRange;

        bool SearchList(System.Collections.Generic.IReadOnlyList<Game.Robots.Models.Ship> list, out Vector2 bestPos, out Vector2 bestVel)
        {
            bestPos = Vector2.Zero;
            bestVel = Vector2.Zero;
            float bestDistSq = float.MaxValue;
            bool found = false;

            for (int i = 0; i < list.Count; i++)
            {
                var item = list[i];
                if (!float.IsFinite(item.Position.X) || !float.IsFinite(item.Position.Y))
                    continue;
                if (!bot.IsPointInViewport(item.Position, margin: 40f)
                    || MathF.Abs(item.Position.X) >= safeLimit
                    || MathF.Abs(item.Position.Y) >= safeLimit)
                {
                    continue;
                }

                Vector2 toOrb = item.Position - myCenter;
                float dSq = toOrb.LengthSquared();
                if (dSq < minRangeSq || dSq > maxRangeSq || dSq >= bestDistSq)
                    continue;

                float dot = Vector2.Dot(toOrb / MathF.Sqrt(dSq), normEscape);
                if (dot <= 0.65f)
                    continue;

                bestDistSq = dSq;
                bestPos = item.Position;
                bestVel = float.IsFinite(item.Momentum.X) && float.IsFinite(item.Momentum.Y)
                    ? item.Momentum
                    : Vector2.Zero;
                found = true;
            }

            return found;
        }

        if (SearchList(bot.SensorAbandoned.AllVisibleAbandoned, out orbPos, out orbVel))
            return true;

        return SearchList(bot.SensorFish.AllVisibleFish, out orbPos, out orbVel);
    }

    private static bool TryFindAbandonedCluster(
        HumanoidBot bot,
        Vector2 myCenter,
        float maxRange,
        out Vector2 clusterCenter,
        out Vector2 clusterVel,
        out int clusterCount)
    {
        clusterCenter = Vector2.Zero;
        clusterVel = Vector2.Zero;
        clusterCount = 0;

        var abandoned = bot.SensorAbandoned.AllVisibleAbandoned;
        if (abandoned.Count == 0)
            return false;

        var ownSprite = bot.GetAbandonedSpriteForOwnFleet();
        float maxRangeSq = maxRange * maxRange;
        int seedIdx = -1;
        float bestScore = float.MaxValue;

        for (int i = 0; i < abandoned.Count; i++)
        {
            var a = abandoned[i];
            if (!bot.IsPointInViewport(a.Position, margin: 40f)) continue;
            float dSq = Vector2.DistanceSquared(a.Position, myCenter);
            if (dSq > maxRangeSq) continue;
            // Strongly prefer own recently dropped abandoned ships.
            float score = a.Sprite == ownSprite ? dSq * 0.35f : dSq;
            if (score < bestScore)
            {
                bestScore = score;
                seedIdx = i;
            }
        }

        if (seedIdx < 0)
            return false;

        Vector2 seedPos = abandoned[seedIdx].Position;
        Vector2 sumPos = Vector2.Zero;
        Vector2 sumVel = Vector2.Zero;
        int count = 0;
        const float clusterRadSq = 110f * 110f;

        for (int i = 0; i < abandoned.Count; i++)
        {
            var a = abandoned[i];
            if (Vector2.DistanceSquared(a.Position, seedPos) <= clusterRadSq)
            {
                sumPos += a.Position;
                sumVel += a.Momentum;
                count++;
            }
        }

        if (count == 0)
            return false;

        clusterCenter = sumPos / count;
        clusterVel = sumVel / count;
        clusterCount = count;
        return true;
    }
}
