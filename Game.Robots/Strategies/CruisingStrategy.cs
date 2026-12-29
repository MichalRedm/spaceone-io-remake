namespace Game.Robots.Strategies;

using Game.Robots.Framework;
using System;
using System.Numerics;

/// <summary>
/// Out-of-combat cruising strategy featuring persistent leader hunting, empty-arena travel boosting,
/// post-boost abandoned-ship cluster reclaiming, corridor food farming, and 24-ray stray-bullet dodging.
/// </summary>
public class CruisingStrategy : IStrategy
{
    private Vector2 _wanderTarget = Vector2.Zero;
    private long _lastWanderUpdate = 0;
    private bool _isHuntingLeader = false;
    private long _leaderHuntStartTime = 0;
    private long _leaderHuntDuration = 20000;
    private long _lastLeaderHuntDecision = 0;
    private long _lastTravelBoostTime = 0;
    private uint _lockedTargetId = 0;
    private bool _lockedIsAbandoned = false;

    public float EvaluateUtility(HumanoidBot bot)
    {
        return bot.Parameters.CruisingUtilityBase;
    }

    public void Execute(HumanoidBot bot)
    {
        var myFleet = bot.SensorFleets.MyFleet;
        if (myFleet == null || myFleet.Ships.Count == 0)
            return;

        int myShips = myFleet.Ships.Count;
        Vector2 myCenter = myFleet.Center;
        float safeFoodLimit = MathF.Max(100f, bot.EffectiveWorldSize - 260f);

        // 1. Persistent Leader Hunt / King Hunt state
        bool canHuntLeader = bot.LeaderPosition.HasValue
            && bot.LeaderFleetID.HasValue
            && bot.LeaderFleetID.Value != bot.FleetID;

        if (!canHuntLeader)
        {
            _isHuntingLeader = false;
        }
        else if (_isHuntingLeader)
        {
            if (bot.GameTime - _leaderHuntStartTime > _leaderHuntDuration)
            {
                _isHuntingLeader = false;
                _lastLeaderHuntDecision = bot.GameTime;
            }
        }
        else if (bot.GameTime - _lastLeaderHuntDecision > 1500)
        {
            _lastLeaderHuntDecision = bot.GameTime;
            float readiness = bot.Parameters.Playstyle.Equals("Cautious", StringComparison.OrdinalIgnoreCase)
                ? BotParameters.SmoothStep(4f, 12f, myShips)
                : (myShips >= 4 ? 1f : 0f);
            float effectiveTendency = bot.Parameters.LeaderHuntTendency * readiness;

            if (Random.Shared.NextDouble() < effectiveTendency)
            {
                _isHuntingLeader = true;
                _leaderHuntStartTime = bot.GameTime;
                _leaderHuntDuration = 18000L + (long)(Random.Shared.NextDouble() * 6000.0);
            }
        }

        // 2. Post-boost abandoned-ship cluster reclaim (after AbandonBuffer immunity expires)
        if (TryShootAbandonedCluster(bot, myCenter, myFleet.Momentum))
            return;

        // 3. Defensive shot against any visible enemy within true bullet range
        var others = bot.SensorFleets.Others;
        Game.Robots.Models.Fleet closestEnemy = null;
        float closestEnemyDistSq = float.MaxValue;
        float defShotRange = MathF.Min(bot.EffectiveBulletRange * 0.90f, 520f);
        float defShotRangeSq = defShotRange * defShotRange;

        for (int i = 0; i < others.Count; i++)
        {
            var e = others[i];
            if (!bot.IsPointInViewport(e.Center, margin: 60f)) continue;
            float dSq = Vector2.DistanceSquared(e.Center, myCenter);
            if (dSq < closestEnemyDistSq)
            {
                closestEnemyDistSq = dSq;
                closestEnemy = e;
            }
        }

        if (closestEnemy != null && closestEnemyDistSq <= defShotRangeSq)
        {
            if (bot.AimController.TryAimAndShoot(
                bot,
                closestEnemy.Center,
                closestEnemy.Momentum,
                myFleet.Momentum,
                usePredictiveLead: true,
                extraTolerance: 0f,
                allowAbort: false,
                deferForUrgentDodge: false))
            {
                return;
            }
        }

        // 4. Target Selection (abandoned ships first, then food up to TargetFleetSize)
        Vector2 leaderDir = Vector2.Zero;
        if (_isHuntingLeader && bot.LeaderPosition.HasValue)
        {
            Vector2 toLead = bot.LeaderPosition.Value - myCenter;
            if (toLead.LengthSquared() > 1f)
                leaderDir = Vector2.Normalize(toLead);
        }

        Game.Robots.Models.Ship chosenTarget = null;
        bool chosenIsAbandoned = false;
        float bestDistSq = float.MaxValue;
        bool lockedValid = false;
        Game.Robots.Models.Ship lockedShip = null;
        float lockedDistSq = float.MaxValue;

        void ConsiderList(System.Collections.Generic.IReadOnlyList<Game.Robots.Models.Ship> list, bool isAbandoned, float maxConeDist)
        {
            for (int i = 0; i < list.Count; i++)
            {
                var t = list[i];
                if (!bot.IsPointInViewport(t.Position, margin: 40f)
                    || MathF.Abs(t.Position.X) >= safeFoodLimit
                    || MathF.Abs(t.Position.Y) >= safeFoodLimit)
                {
                    continue;
                }

                Vector2 toT = t.Position - myCenter;
                float dSq = toT.LengthSquared();
                if (_isHuntingLeader && myShips >= 5 && leaderDir != Vector2.Zero)
                {
                    if (dSq > maxConeDist * maxConeDist) continue;
                    if (!isAbandoned && dSq > 1f)
                    {
                        float minDot = myShips < 12 ? 0.20f : 0.65f;
                        float dot = Vector2.Dot(toT / MathF.Sqrt(dSq), leaderDir);
                        if (dot < minDot) continue;
                    }
                }

                if (dSq < bestDistSq)
                {
                    bestDistSq = dSq;
                    chosenTarget = t;
                    chosenIsAbandoned = isAbandoned;
                }

                if (_lockedTargetId != 0 && t.ID == _lockedTargetId)
                {
                    lockedValid = true;
                    lockedShip = t;
                    lockedDistSq = dSq;
                }
            }
        }

        ConsiderList(bot.SensorAbandoned.AllVisibleAbandoned, isAbandoned: true, maxConeDist: 460f);

        if (myShips < bot.Parameters.TargetFleetSize)
        {
            ConsiderList(bot.SensorFish.AllVisibleFish, isAbandoned: false, maxConeDist: 300f);
        }

        if (chosenTarget != null)
        {
            if (lockedValid && lockedShip != null && bestDistSq >= lockedDistSq * 0.5f)
            {
                chosenTarget = lockedShip;
                chosenIsAbandoned = _lockedIsAbandoned;
            }
            else
            {
                _lockedTargetId = chosenTarget.ID;
                _lockedIsAbandoned = chosenIsAbandoned;
            }
        }
        else
        {
            _lockedTargetId = 0;
        }

        // 5. Determine destination & leader bias
        Vector2 destination;
        Vector2 leaderBiasDir = Vector2.Zero;
        float leaderBiasWeight = 0f;

        if (chosenTarget != null)
        {
            destination = bot.ClampToSafePlayableArea(chosenTarget.Position);
            if (_isHuntingLeader && leaderDir != Vector2.Zero)
            {
                leaderBiasDir = leaderDir;
                leaderBiasWeight = 0.25f;
            }

            // Shoot visible abandoned ships or food ahead while cruising toward them.
            bool shouldShootTarget = chosenIsAbandoned || (myShips > 0 && myShips < bot.Parameters.TargetFleetSize);
            float maxTargetShootRange = chosenIsAbandoned
                ? 420f
                : BotParameters.Lerp(260f, 420f, BotParameters.SmoothStep(0.05f, 0.45f, bot.Parameters.SkillLevel));
            if (shouldShootTarget && Vector2.DistanceSquared(chosenTarget.Position, myCenter) < maxTargetShootRange * maxTargetShootRange)
            {
                if (bot.AimController.TryAimAndShoot(
                    bot,
                    chosenTarget.Position,
                    chosenTarget.Momentum,
                    myFleet.Momentum,
                    usePredictiveLead: true,
                    extraTolerance: 0.04f,
                    allowAbort: true,
                    deferForUrgentDodge: true))
                {
                    return;
                }
            }
        }
        else if (_isHuntingLeader && bot.LeaderPosition.HasValue)
        {
            destination = bot.ClampToSafePlayableArea(bot.LeaderPosition.Value);
        }
        else
        {
            if (bot.IsNearDangerZone())
            {
                _wanderTarget = Vector2.Zero;
                _lastWanderUpdate = bot.GameTime;
            }
            else if (bot.GameTime - _lastWanderUpdate > 3500 || _wanderTarget == Vector2.Zero)
            {
                float roamLimit = MathF.Max(100f, bot.EffectiveWorldSize - bot.Parameters.DangerZoneBuffer - 120f);
                Vector2 randPoint = new Vector2(
                    (float)(Random.Shared.NextDouble() * 2.0 - 1.0) * roamLimit,
                    (float)(Random.Shared.NextDouble() * 2.0 - 1.0) * roamLimit);

                // Gently bias non-lone-wolf roaming toward the leader's arena sector.
                if (!bot.Parameters.IsLoneWolf && canHuntLeader && bot.LeaderPosition.HasValue)
                    _wanderTarget = Vector2.Lerp(randPoint, bot.LeaderPosition.Value, 0.45f);
                else
                    _wanderTarget = randPoint;

                _lastWanderUpdate = bot.GameTime;
            }

            destination = bot.ClampToSafePlayableArea(_wanderTarget);
        }

        Vector2 toDest = destination - myCenter;
        float distToDest = toDest.Length();
        Vector2 desiredDir = distToDest > 1e-3f ? toDest / distToDest : new Vector2(1f, 0f);

        // 6. Empty-arena travel boost (especially when traversing toward the leader!)
        Vector2 travelGoal = (_isHuntingLeader && bot.LeaderPosition.HasValue)
            ? bot.LeaderPosition.Value
            : _wanderTarget;
        if (TryTravelBoost(bot, myShips, myCenter, travelGoal, closestEnemy, closestEnemyDistSq))
            return;

        // 7. Route final cruising direction through TacticalSteering to dodge stray bullets and danger zone.
        CruiseResult cruise = bot.TacticalSteering.EvaluateCruise(
            bot,
            desiredDir,
            interestWeight: 1.0f,
            primaryTarget: null,
            leaderBiasDir: leaderBiasDir,
            leaderBiasWeight: leaderBiasWeight);

        float moveSpeed = cruise.HasActiveBulletThreat
            ? MathF.Max(bot.Parameters.CruisingSpeed, bot.Parameters.FlickAimSpeed * 0.78f)
            : bot.Parameters.CruisingSpeed;
        Vector2 moveTarget = bot.ClampToSafePlayableArea(myCenter + cruise.BestDirection * 380f);
        bot.Cursor.SetTarget(moveTarget, speed: moveSpeed);
    }

    private bool TryShootAbandonedCluster(HumanoidBot bot, Vector2 myCenter, Vector2 myMomentum)
    {
        if (bot.Parameters.ReclaimAbandonedSkill < 0.15f || bot.LastBoostTime <= 0)
            return false;

        long sinceBoost = bot.GameTime - bot.LastBoostTime;
        if (sinceBoost < bot.AbandonBufferMs + 60 || sinceBoost > 3600)
            return false;

        var abandoned = bot.SensorAbandoned.AllVisibleAbandoned;
        if (abandoned.Count == 0)
            return false;

        var ownSprite = bot.GetAbandonedSpriteForOwnFleet();
        const float maxDistSq = 500f * 500f;
        int seedIdx = -1;
        float bestScore = float.MaxValue;

        for (int i = 0; i < abandoned.Count; i++)
        {
            var a = abandoned[i];
            if (!bot.IsPointInViewport(a.Position, margin: 40f)) continue;
            float dSq = Vector2.DistanceSquared(a.Position, myCenter);
            if (dSq > maxDistSq) continue;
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

        Vector2 clusterCenter = sumPos / count;
        Vector2 clusterVel = sumVel / count;

        return bot.AimController.TryAimAndShoot(
            bot,
            clusterCenter,
            clusterVel,
            myMomentum,
            usePredictiveLead: true,
            extraTolerance: 0.04f,
            allowAbort: true,
            deferForUrgentDodge: true);
    }

    private bool TryTravelBoost(
        HumanoidBot bot,
        int myShips,
        Vector2 myCenter,
        Vector2 goal,
        Game.Robots.Models.Fleet closestEnemy,
        float closestEnemyDistSq)
    {
        if (!bot.CanBoost || bot.Parameters.TravelBoostTendency <= 0.10f || bot.AimController.IsConfirmingShot)
            return false;

        int minShips = bot.Parameters.SkillLevel >= 0.80f ? 10 : 12;
        if (myShips < minShips)
            return false;

        if (bot.LastBoostTime > 0 && (bot.GameTime - bot.LastBoostTime) < 3200)
            return false;

        if (bot.TacticalSteering.HasPerceivedThreats)
            return false;

        if (closestEnemy != null && closestEnemyDistSq < 580f * 580f)
            return false;

        long minInterval = (long)BotParameters.Lerp(4200f, 1900f, bot.Parameters.TravelBoostTendency);
        if (bot.GameTime - _lastTravelBoostTime < minInterval)
            return false;

        Vector2 toGoal = goal - myCenter;
        float distSq = toGoal.LengthSquared();
        if (distSq <= 750f * 750f || !float.IsFinite(toGoal.X) || !float.IsFinite(toGoal.Y))
            return false;

        Vector2 travelDir = toGoal / MathF.Sqrt(distSq);
        Vector2 projected = myCenter + travelDir * 350f;
        float safeEdge = MathF.Max(100f, bot.EffectiveWorldSize - bot.Parameters.DangerZoneBuffer - 150f);
        if (MathF.Abs(projected.X) > safeEdge || MathF.Abs(projected.Y) > safeEdge)
            return false;

        Vector2 travelTarget = myCenter + travelDir * 360f;
        if (!bot.Cursor.IsAimedAtNextTick(bot.GameTime, travelTarget, 0.35f))
            return false;

        if (Random.Shared.NextDouble() >= bot.Parameters.TravelBoostTendency)
        {
            _lastTravelBoostTime = bot.GameTime - (minInterval / 2); // Re-evaluate smoothly without spamming
            return false;
        }

        _lastTravelBoostTime = bot.GameTime;
        bot.TriggerBoost(travelDir);
        return true;
    }
}
