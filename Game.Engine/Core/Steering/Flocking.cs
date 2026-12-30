namespace Game.Engine.Core.Steering
{
    using System;
    using System.Numerics;

    public static class Flocking
    {
        /// <summary>
        /// Computes intra-fleet swarm velocity impulses. Uses the single-pass momentum-conserving
        /// continuous spring-dashpot-alignment-cohesion solver when <see cref="Game.API.Common.Models.Hook.FlockContinuousSolver"/>
        /// is enabled and velocity coupling is active; otherwise falls back to legacy multi-iteration PBD.
        /// Routes a <see cref="Game.API.Common.Models.Hook.FlockVelocityCoupling"/> fraction of displacement
        /// through <see cref="Ship.PendingFlockImpulse"/> (zero position snap at 1.0).
        /// Zero-allocation for fleets up to 128 ships.
        /// </summary>
        public static void Relaxation(Fleet fleet)
        {
            var ships = fleet?.Ships;
            if (ships == null)
                return;

            int count = ships.Count;
            if (count < 2)
            {
                for (int i = 0; i < count; i++)
                    ships[i].PendingFlockImpulse = Vector2.Zero;
                return;
            }

            var hook = fleet.World?.Hook;
            if (hook == null)
                return;

            float solidDiameter = hook.FlockSolidDiameter;
            if (!float.IsFinite(solidDiameter) || solidDiameter <= 0.001f)
            {
                for (int i = 0; i < count; i++)
                    ships[i].PendingFlockImpulse = Vector2.Zero;
                return;
            }

            float velocityCoupling = float.IsFinite(hook.FlockVelocityCoupling)
                ? Math.Clamp(hook.FlockVelocityCoupling, 0f, 1f)
                : 0f;
            float stepTimeMs = hook.StepTime > 0 ? hook.StepTime : 40f;

            if (hook.FlockContinuousSolver && velocityCoupling > 0.0001f)
            {
                RelaxationContinuous(fleet, hook, solidDiameter, velocityCoupling, stepTimeMs);
            }
            else
            {
                RelaxationLegacyPBD(fleet, hook, solidDiameter, velocityCoupling, stepTimeMs);
            }
        }

        private static void RelaxationContinuous(
            Fleet fleet,
            Game.API.Common.Models.Hook hook,
            float solidDiameter,
            float velocityCoupling,
            float stepTimeMs)
        {
            var ships = fleet.Ships;
            int count = ships.Count;

            float pushStiffness = float.IsFinite(hook.FlockPushStiffness) && hook.FlockPushStiffness > 0f
                ? hook.FlockPushStiffness
                : 0f;
            float contactDamping = float.IsFinite(hook.FlockContactDamping)
                ? Math.Clamp(hook.FlockContactDamping, 0f, 1f)
                : 0f;
            float alignWeight = float.IsFinite(hook.FlockAlignmentWeight)
                ? Math.Clamp(hook.FlockAlignmentWeight, 0f, 1f)
                : 0f;
            float alignRadius = float.IsFinite(hook.FlockAlignmentRadius) && hook.FlockAlignmentRadius > 0.001f
                ? hook.FlockAlignmentRadius
                : 0f;
            float alignRadiusSq = alignRadius * alignRadius;
            float cohesionWeight = float.IsFinite(hook.FlockCohesionWeight) && hook.FlockCohesionWeight > 0f
                ? hook.FlockCohesionWeight
                : 0f;
            float cohesionScale = float.IsFinite(hook.FlockCohesionDistance) && hook.FlockCohesionDistance > 1f
                ? hook.FlockCohesionDistance
                : 1f;
            float compactionRadius = float.IsFinite(hook.FlockCursorCompactionRadius) && hook.FlockCursorCompactionRadius > 0.001f
                ? hook.FlockCursorCompactionRadius
                : 0f;
            float compactionRadiusSq = compactionRadius * compactionRadius;
            float cursorPull = float.IsFinite(hook.FlockCursorPullStrength) && hook.FlockCursorPullStrength > 0f
                ? hook.FlockCursorPullStrength
                : 0f;
            int spawnRampTicks = hook.ShipSpawnRampTicks;
            float settledPushScale = float.IsFinite(hook.ShipSpawnSettledPushScale) && hook.ShipSpawnSettledPushScale > 0f
                ? hook.ShipSpawnSettledPushScale
                : 0f;
            float invStepMs = 1f / stepTimeMs;

            float momSq = fleet.FleetMomentum.LengthSquared();
            Vector2 fleetForward = momSq > 1e-8f
                ? fleet.FleetMomentum / MathF.Sqrt(momSq)
                : new Vector2(MathF.Cos(fleet.FleetAngle), MathF.Sin(fleet.FleetAngle));

            Vector2 center = fleet.FleetCenter;
            Vector2 mousePos = center + fleet.AimTarget;

            Span<Vector2> intImp = count <= 128 ? stackalloc Vector2[count] : new Vector2[count];
            Span<Vector2> extImp = count <= 128 ? stackalloc Vector2[count] : new Vector2[count];
            Span<Vector2> alignVelSum = count <= 128 ? stackalloc Vector2[count] : new Vector2[count];
            Span<int> alignCount = count <= 128 ? stackalloc int[count] : new int[count];

            intImp.Clear();
            extImp.Clear();
            alignVelSum.Clear();
            alignCount.Clear();

            // Pass 1: Per-ship local cursor compaction (external) & saturating centroid cohesion (internal)
            for (int i = 0; i < count; i++)
            {
                if (ships[i].SpawnTicksRemaining > 0)
                    continue;

                Vector2 pos = ships[i].Position;

                if (compactionRadius > 0.001f && cursorPull > 0f)
                {
                    Vector2 toMouse = mousePos - pos;
                    float distSq = toMouse.LengthSquared();
                    if (distSq < compactionRadiusSq && distSq > 0.001f)
                    {
                        float dist = MathF.Sqrt(distSq);
                        float pull = cursorPull * (1f - (dist / compactionRadius));
                        extImp[i] += (toMouse / dist) * (pull * invStepMs);
                    }
                }

                if (count >= 3 && cohesionWeight > 0f)
                {
                    Vector2 toCenter = center - pos;
                    float distSq = toCenter.LengthSquared();
                    if (distSq > 1e-6f)
                    {
                        float dist = MathF.Sqrt(distSq);
                        float mag = cohesionWeight * (dist / (dist + cohesionScale));
                        intImp[i] += (toCenter / dist) * (mag * invStepMs);
                    }
                }
            }

            // Pass 2: Single-pass pairwise smooth repulsion + radial contact dashpot + local alignment
            float solidDiameterSq = solidDiameter * solidDiameter;
            for (int i = 0; i < count; i++)
            {
                Vector2 posA = ships[i].Position;
                Vector2 momA = ships[i].Momentum;
                int spawnA = ships[i].SpawnTicksRemaining;

                for (int j = i + 1; j < count; j++)
                {
                    Vector2 posB = ships[j].Position;
                    Vector2 rVec = posB - posA;
                    float distSq = rVec.LengthSquared();
                    bool checkRepulsion = distSq < solidDiameterSq;
                    bool checkAlign = alignWeight > 0f && alignRadius > 0.001f && distSq < alignRadiusSq;

                    if (!checkRepulsion && !checkAlign)
                        continue;

                    Vector2 momB = ships[j].Momentum;
                    int spawnB = ships[j].SpawnTicksRemaining;

                    if (checkRepulsion)
                    {
                        Vector2 midPoint = (posA + posB) * 0.5f;
                        float localScale = compactionRadius > 0.001f
                            ? 0.95f + 0.05f * Math.Clamp(Vector2.Distance(midPoint, mousePos) / compactionRadius, 0f, 1f)
                            : 1f;
                        float pairD = solidDiameter * localScale;

                        if (distSq < pairD * pairD)
                        {
                            Vector2 normal;
                            float overlap;
                            float smooth;
                            if (distSq <= 0.001f)
                            {
                                float angle = i * 2.39996323f + j;
                                normal = new Vector2(MathF.Cos(angle), MathF.Sin(angle));
                                overlap = pairD;
                                smooth = 1f;
                            }
                            else
                            {
                                float dist = MathF.Sqrt(distSq);
                                normal = rVec / dist;
                                overlap = pairD - dist;
                                smooth = 1f - (dist / pairD);
                            }

                            float dispMag = pushStiffness * overlap * (0.5f + 0.5f * smooth);
                            if (contactDamping > 0f && spawnA <= 0 && spawnB <= 0)
                            {
                                float relVelN = Vector2.Dot(momB - momA, normal);
                                if (relVelN < 0f)
                                    dispMag += (-relVelN * stepTimeMs) * contactDamping;
                            }

                            Vector2 rawPush = normal * dispMag;
                            intImp[i] += AttenuateSpawnPush(-rawPush, spawnA, spawnB, spawnRampTicks, settledPushScale, fleetForward, i, j, out _) * invStepMs;
                            intImp[j] += AttenuateSpawnPush(rawPush, spawnB, spawnA, spawnRampTicks, settledPushScale, fleetForward, j, i, out _) * invStepMs;
                        }
                    }

                    if (checkAlign && spawnA <= 0 && spawnB <= 0)
                    {
                        Vector2 dv = momB - momA;
                        alignVelSum[i] += dv;
                        alignCount[i]++;
                        alignVelSum[j] -= dv;
                        alignCount[j]++;
                    }
                }
            }

            // Pass 3: Alignment average + exact Newton's 3rd Law zero-mean on settled ships
            if (alignWeight > 0f)
            {
                for (int i = 0; i < count; i++)
                {
                    if (alignCount[i] > 0)
                        intImp[i] += (alignVelSum[i] / alignCount[i]) * alignWeight;
                }
            }

            int settledCount = 0;
            Vector2 sumInt = Vector2.Zero;
            for (int i = 0; i < count; i++)
            {
                if (ships[i].SpawnTicksRemaining <= 0)
                {
                    sumInt += intImp[i];
                    settledCount++;
                }
            }
            if (settledCount >= 2)
            {
                Vector2 meanInt = sumInt / settledCount;
                for (int i = 0; i < count; i++)
                {
                    if (ships[i].SpawnTicksRemaining <= 0)
                        intImp[i] -= meanInt;
                }
            }

            // Pass 4: Commit to PendingFlockImpulse & optional fractional position split
            for (int i = 0; i < count; i++)
            {
                Vector2 totalImp = intImp[i] + extImp[i];
                if (!float.IsFinite(totalImp.X) || !float.IsFinite(totalImp.Y))
                {
                    ships[i].PendingFlockImpulse = Vector2.Zero;
                    continue;
                }

                if (velocityCoupling < 0.9999f)
                    ships[i].Position += totalImp * (stepTimeMs * (1f - velocityCoupling));

                ships[i].PendingFlockImpulse = totalImp * velocityCoupling;
            }
        }

        private static void RelaxationLegacyPBD(
            Fleet fleet,
            Game.API.Common.Models.Hook hook,
            float solidDiameter,
            float velocityCoupling,
            float stepTimeMs)
        {
            var ships = fleet.Ships;
            int count = ships.Count;

            float pushStiffness = hook.FlockPushStiffness;
            float cohesionDistance = hook.FlockCohesionDistance;
            float cohesionWeight = hook.FlockCohesionWeight;
            int iterations = Math.Max(1, hook.FlockRelaxationIterations);
            int spawnRampTicks = hook.ShipSpawnRampTicks;
            float settledPushScale = float.IsFinite(hook.ShipSpawnSettledPushScale) && hook.ShipSpawnSettledPushScale > 0f
                ? hook.ShipSpawnSettledPushScale
                : 0f;
            float compactionRadius = hook.FlockCursorCompactionRadius;
            float compactionRadiusSq = compactionRadius * compactionRadius;
            float cursorPull = hook.FlockCursorPullStrength;

            float momSq = fleet.FleetMomentum.LengthSquared();
            Vector2 fleetForward = momSq > 1e-8f
                ? fleet.FleetMomentum / MathF.Sqrt(momSq)
                : new Vector2(MathF.Cos(fleet.FleetAngle), MathF.Sin(fleet.FleetAngle));

            Span<Vector2> workPos = count <= 128 ? stackalloc Vector2[count] : new Vector2[count];
            Span<Vector2> displacements = count <= 128 ? stackalloc Vector2[count] : new Vector2[count];
            Span<float> weights = count <= 128 ? stackalloc float[count] : new float[count];

            for (int i = 0; i < count; i++)
                workPos[i] = ships[i].Position;

            Vector2 mousePos = fleet.FleetCenter + fleet.AimTarget;

            for (int iter = 0; iter < iterations; iter++)
            {
                displacements.Clear();
                weights.Clear();

                // 1. Local Cursor Compaction (Spatial Pull) in scaled remake units.
                if (compactionRadius > 0.001f && cursorPull > 0f)
                {
                    for (int i = 0; i < count; i++)
                    {
                        if (ships[i].SpawnTicksRemaining > 0)
                            continue;

                        Vector2 toMouse = mousePos - workPos[i];
                        float distSq = toMouse.LengthSquared();
                        if (distSq < compactionRadiusSq && distSq > 0.001f)
                        {
                            float dist = MathF.Sqrt(distSq);
                            float pull = cursorPull * (1.0f - (dist / compactionRadius));
                            workPos[i] += (toMouse / dist) * pull;
                        }
                    }
                }

                // 2. Soft straggler cohesion bounding towards fleet centroid
                if (cohesionWeight > 0.00001f && count >= 3)
                {
                    Vector2 center = fleet.FleetCenter;
                    for (int i = 0; i < count; i++)
                    {
                        if (ships[i].SpawnTicksRemaining > 0)
                            continue;

                        Vector2 toCenter = center - workPos[i];
                        float distSq = toCenter.LengthSquared();
                        if (distSq > cohesionDistance * cohesionDistance)
                        {
                            float dist = MathF.Sqrt(distSq);
                            Vector2 pull = (toCenter / dist) * ((dist - cohesionDistance) * cohesionWeight);
                            workPos[i] += pull;
                        }
                    }
                }

                // 3. Pairwise solid-disc non-penetration pass with local mouse proximity compaction
                float solidDiameterSq = solidDiameter * solidDiameter;
                for (int i = 0; i < count; i++)
                {
                    var posA = workPos[i];
                    int spawnA = ships[i].SpawnTicksRemaining;

                    for (int j = i + 1; j < count; j++)
                    {
                        var posB = workPos[j];
                        var rVec = posB - posA;
                        float distSq = rVec.LengthSquared();
                        if (distSq >= solidDiameterSq)
                            continue;

                        Vector2 midPoint = (posA + posB) * 0.5f;
                        float distToMouse = Vector2.Distance(midPoint, mousePos);
                        float localScale = compactionRadius > 0.001f
                            ? 0.95f + 0.05f * Math.Clamp(distToMouse / compactionRadius, 0.0f, 1.0f)
                            : 1.0f;
                        float pairSolidDiameter = solidDiameter * localScale;

                        Vector2 rawPush;
                        if (distSq < pairSolidDiameter * pairSolidDiameter && distSq > 0.001f)
                        {
                            float dist = MathF.Sqrt(distSq);
                            float overlap = pairSolidDiameter - dist;
                            float smooth = 1.0f - (dist / pairSolidDiameter);
                            rawPush = (rVec / dist) * (overlap * 0.5f * pushStiffness * (0.5f + 0.5f * smooth));
                        }
                        else if (distSq <= 0.001f)
                        {
                            float angle = (float)(i * 2.39996323f + j);
                            rawPush = new Vector2(MathF.Cos(angle), MathF.Sin(angle)) * (pairSolidDiameter * 0.5f * pushStiffness);
                        }
                        else
                        {
                            continue;
                        }

                        int spawnB = ships[j].SpawnTicksRemaining;
                        displacements[i] += AttenuateSpawnPush(-rawPush, spawnA, spawnB, spawnRampTicks, settledPushScale, fleetForward, i, j, out float weightA);
                        displacements[j] += AttenuateSpawnPush(rawPush, spawnB, spawnA, spawnRampTicks, settledPushScale, fleetForward, j, i, out float weightB);
                        weights[i] += weightA;
                        weights[j] += weightB;
                    }
                }

                // Apply accumulated pairwise displacements onto the working buffer
                for (int i = 0; i < count; i++)
                {
                    if (weights[i] > 0.001f)
                    {
                        workPos[i] += displacements[i] / MathF.Max(1.0f, MathF.Sqrt(weights[i]));
                    }
                }
            }

            float invStepMs = velocityCoupling / stepTimeMs;
            for (int i = 0; i < count; i++)
            {
                Vector2 totalDisp = workPos[i] - ships[i].Position;
                if (float.IsNaN(totalDisp.X) || float.IsNaN(totalDisp.Y) || float.IsInfinity(totalDisp.X) || float.IsInfinity(totalDisp.Y))
                {
                    ships[i].PendingFlockImpulse = Vector2.Zero;
                    continue;
                }

                if (velocityCoupling < 0.9999f)
                    ships[i].Position += totalDisp * (1.0f - velocityCoupling);

                ships[i].PendingFlockImpulse = velocityCoupling > 0.0001f
                    ? totalDisp * invStepMs
                    : Vector2.Zero;
            }
        }

        private static Vector2 AttenuateSpawnPush(
            Vector2 rawPush,
            int selfSpawnRem,
            int otherSpawnRem,
            int rampTicks,
            float settledPushScale,
            Vector2 fleetForward,
            int selfIndex,
            int otherIndex,
            out float weight)
        {
            if (selfSpawnRem <= 0 && otherSpawnRem <= 0)
            {
                weight = 1f;
                return rawPush;
            }

            // Isolate settled ships from spawn overlap pushes and scale weight equally so settled-settled PBD isn't diluted.
            if (selfSpawnRem <= 0)
            {
                float rampProgress = rampTicks > 0
                    ? Math.Clamp(1f - (otherSpawnRem / (float)rampTicks), 0f, 1f)
                    : 1f;
                float scale = rampProgress * settledPushScale;
                weight = scale;
                return rawPush * scale;
            }

            // Resolve spawn overlaps strictly laterally along fleetForward so settled ships
            // spread newborns into side pockets rather than ejecting them behind the fleet.
            float rawSq = rawPush.LengthSquared();
            Vector2 latPush = rawPush - fleetForward * Vector2.Dot(rawPush, fleetForward);
            if (rawSq > 1e-8f && latPush.LengthSquared() < 1e-4f * rawSq)
            {
                float parity = (((selfIndex ^ otherIndex) & 1) == 0) ? 1f : -1f;
                float order = selfIndex > otherIndex ? 1f : -1f;
                float sign = parity * order;
                Vector2 perp = new Vector2(-fleetForward.Y, fleetForward.X);
                latPush = perp * (sign * MathF.Sqrt(rawSq) * 0.35f);
            }

            weight = 1f;
            return latPush;
        }
    }
}
