namespace Game.Engine.Core
{
    using Game.API.Common;
    using Game.Engine.Core.Weapons;
    using System;
    using System.Numerics;

    public class Ship : ActorBody, ICollide
    {
        public virtual int HealthHitCost { get => World.Hook.HealthHitCost; }
        public virtual int MaxHealth { get => World.Hook.MaxHealth; }
        public virtual float HealthRegenerationPerFrame { get => World.Hook.HealthRegenerationPerFrame; }

        public Fleet Fleet { get; set; }

        public float Health { get; set; }

        public float ThrustAmount { get; set; }

        public float AngleMovement { get; set; }

        /// <summary>
        /// Remaining Think ticks for a newly spawned ship to ramp back up to full fleet speed.
        /// </summary>
        public int SpawnTicksRemaining { get; set; }

        /// <summary>
        /// Persistent velocity offset contributed by velocity-coupled flocking relaxation (remake units/ms).
        /// Stripped prior to propulsion steering so swarm impulses never trigger TurnRate/SpeedDip chatter.
        /// </summary>
        public Vector2 FlockVelocity { get; set; } = Vector2.Zero;

        /// <summary>
        /// Transient velocity impulse staged by <see cref="Steering.Flocking.Relaxation"/> for the current tick (remake units/ms).
        /// </summary>
        public Vector2 PendingFlockImpulse { get; set; } = Vector2.Zero;

        public bool Abandoned { get; set; }
        public Fleet AbandonedByFleet { get; set; }
        public long AbandonedTime { get; set; }

        protected bool IsOOB = false;

        public Ship()
        {
            Size = 10;
        }

        public Sprites BulletSprite
        {
            get
            {
                switch (Sprite)
                {
                    case Sprites.ship_cyan: return Sprites.bullet_cyan;
                    case Sprites.ship_blue: return Sprites.bullet_blue;
                    case Sprites.ship_green: return Sprites.bullet_green;
                    case Sprites.ship_orange: return Sprites.bullet_orange;
                    case Sprites.ship_pink: return Sprites.bullet_pink;
                    case Sprites.ship_red: return Sprites.bullet_red;
                    case Sprites.ship_yellow: return Sprites.bullet_yellow;
                    case Sprites.ship_secret: return Sprites.bullet_yellow;
                    case Sprites.ship_zed: return Sprites.bullet_red;
                    default: return Sprites.bullet;
                }
            }
        }

        public override void Init(World world)
        {
            base.Init(world);

            Health = MaxHealth;
            this.Group = this.Fleet;
        }

        public override void Destroy()
        {
            if (this.Sprite != Sprites.ship_gray)
                Boom.FromShip(this);

            base.Destroy();

            if (Fleet?.Ships?.Contains(this) ?? false)
                Fleet.Ships.Remove(this);
        }

        public void Die(Player player, Fleet fleet, ShipWeaponBullet bullet)
        {
            if (player != null)
                World.Scoring.ShipDied(player, this.Fleet?.Owner, this);

            fleet?.KilledShip(this);

            PendingDestruction = true;

            if (this.Fleet != null)
                this.Fleet.ShipDeath(player, this, bullet);
        }

        public virtual void CollisionExecute(Body projectedBody)
        {
            if (projectedBody is ShipWeaponBullet bullet)
            {
                var fleet = bullet?.OwnedByFleet;
                var player = fleet?.Owner;
                bullet.Consumed = true;

                bool takesDamage = !this.Fleet?.Owner?.IsInvulnerable ?? true;

                if (takesDamage)
                {
                    Health -= HealthHitCost;

                    if (Health <= 0)
                        Die(player, fleet, bullet);
                }
            }
        }

        public bool IsCollision(Body projectedBody)
        {
            if (PendingDestruction)
                return false;

            if (projectedBody is ShipWeaponBullet bullet)
            {
                // avoid "piercing" shots
                if (bullet.Consumed)
                    return false;

                // if it came from this fleet
                if (bullet.OwnedByFleet == this?.Fleet)
                    return false;

                // if it came from this fleet
                if (bullet.OwnedByFleet == this?.AbandonedByFleet
                    && World.Time < (this.AbandonedTime + World.Hook.AbandonBuffer))
                    return false;

                // team mode ensures that bullets of like colors do no harm
                if (World.Hook.TeamMode && bullet.Color == this.Color)
                    return false;

                // did it actually hit
                float hitRadius = this.Size + projectedBody.Size;
                if (Vector2.DistanceSquared(projectedBody.Position, this.Position) <= hitRadius * hitRadius)
                    return true;
            }

            if (!this.Abandoned)
            {
                if (projectedBody is SystemActors.CTF.Base
                    || projectedBody is SystemActors.CTF.Flag)
                {
                    float hitRadius = this.Size + projectedBody.Size;
                    return Vector2.DistanceSquared(projectedBody.Position, this.Position) <= hitRadius * hitRadius;
                }
            }

            return false;
        }

        public override void Think()
        {
            base.Think();

            if (Abandoned && (AbandonedByFleet?.PendingDestruction ?? false)) {
                Die(null, null, null);
            }

            if (Abandoned && World.Hook.AbandonedShipLifespan > 0 && World.Time >= AbandonedTime + World.Hook.AbandonedShipLifespan) {
                Die(null, null, null);
            }

            Health = Math.Max(Math.Min(Health, MaxHealth), 0) + HealthRegenerationPerFrame;

            DoOutOfBoundsRules();

            if (!Abandoned)
            {
                bool isBoosting = Fleet != null && World.Time < Fleet.BoostUntil;
                float baseCruiseSpeed = ThrustAmount * World.Hook.MaxMomentumCoefficient;

                // Strip previous tick's flocking velocity offset before computing propulsion heading
                // so swarm impulses never pollute TurnRate or trigger SpeedDip oscillation.
                Vector2 baseVel = Momentum - FlockVelocity;
                float currentSpeed = baseVel.Length();
                float targetAngle = AngleMovement;
                float currentAngle = currentSpeed > 0.0001f
                    ? MathF.Atan2(baseVel.Y, baseVel.X)
                    : targetAngle;

                // Wrapped angular steering difference in [-PI, +PI]
                float angleDiff = (targetAngle - currentAngle + MathF.PI) % (MathF.PI * 2f);
                if (angleDiff < 0f) angleDiff += MathF.PI * 2f;
                angleDiff -= MathF.PI;

                // Enforce unified fleet turn direction on sharp / near-180° turns (|angleDiff| > ~150 deg = 2.6 rad)
                // to prevent symmetry breaking where some ships turn left and others turn right, splitting the fleet
                if (MathF.Abs(angleDiff) > 2.6f && Fleet != null)
                {
                    angleDiff = Fleet.FleetTurnSign * MathF.Abs(angleDiff);
                }

                float maxTurnRate;
                float effectiveSpeed;
                int fleetSize = Math.Max(1, Fleet?.Ships?.Count ?? 1);
                float cruiseTurnRate = World.Hook.CalculateTurnRate(fleetSize);

                if (isBoosting)
                {
                    // 3-Phase Kinematic Boost Speed Profile
                    float stepTimeMs = World.Hook.StepTime > 0 ? World.Hook.StepTime : 40f;
                    float scale = World.Hook.BaseThrustConverter * World.Hook.MaxMomentumCoefficient * (1f - (Fleet?.Burden ?? 0f));
                    float vPeak = MathF.Max(baseCruiseSpeed, World.Hook.CalculateBoostPeak(fleetSize) * scale);
                    float sustainRatio = float.IsFinite(World.Hook.BoostSustainRatio)
                        ? Math.Clamp(World.Hook.BoostSustainRatio, 0.1f, 1.0f)
                        : 0.735f;
                    float vSustain = MathF.Max(baseCruiseSpeed, sustainRatio * vPeak);
                    float decelExp = float.IsFinite(World.Hook.BoostDecelExponent)
                        ? Math.Clamp(World.Hook.BoostDecelExponent, 0.25f, 4.0f)
                        : 1.35f;
                    float boostTurnRate = World.Hook.CalculateBoostTurnRate(fleetSize);

                    // Elapsed time in ticks (0.0 to 24.0)
                    long elapsedMs = World.Time - (Fleet.BoostUntil - World.Hook.BoostDuration);
                    float tBoost = Math.Clamp(elapsedMs / stepTimeMs, 0f, 24f);

                    if (tBoost <= 4f)
                    {
                        // Phase 1: Initial Surge Ramp (0 - 160ms)
                        float surgeFrac = World.Hook.BoostImmediateSurge
                            ? Math.Clamp((tBoost + 1f) / 5f, 0f, 1f)
                            : Math.Clamp(tBoost / 4f, 0f, 1f);
                        effectiveSpeed = baseCruiseSpeed + (vPeak - baseCruiseSpeed) * surgeFrac;
                        maxTurnRate = boostTurnRate;
                    }
                    else if (tBoost <= 9f)
                    {
                        // Phase 2: Sustained Jet Burn Plateau (200 - 360ms)
                        effectiveSpeed = vSustain;
                        maxTurnRate = boostTurnRate;
                    }
                    else
                    {
                        // Phase 3: Convex Exhaust Deceleration smoothly back to baseCruiseSpeed (400 - 1000ms)
                        float decelProgress = Math.Clamp((tBoost - 9f) / 15f, 0f, 1f);
                        float rem = Math.Clamp(1f - decelProgress, 0f, 1f);
                        effectiveSpeed = baseCruiseSpeed + (vSustain - baseCruiseSpeed) * MathF.Pow(rem, decelExp);
                        maxTurnRate = boostTurnRate + (cruiseTurnRate - boostTurnRate) * decelProgress;
                    }
                }
                else
                {
                    // Dynamic turn speed dip during regular cruising
                    float turnFraction = MathF.Abs(angleDiff) / MathF.PI;
                    float speedDip = float.IsFinite(World.Hook.SpeedDip) ? Math.Clamp(World.Hook.SpeedDip, 0f, 0.95f) : 0f;
                    effectiveSpeed = baseCruiseSpeed * (1.0f - speedDip * turnFraction);
                    maxTurnRate = cruiseTurnRate;
                }

                // Exponential EMA spawn ringdown matching original Cell.cpp (INTERP_TIME = 100 ms)
                // when ShipSpawnRampDecay is in (0, 1); falls back to the legacy 2-phase smoothstep +
                // sine catch-up curve when ShipSpawnRampDecay <= 0 or >= 1.
                bool wasSpawning = false;
                if (SpawnTicksRemaining > 0 && World.Hook.ShipSpawnRampTicks > 0)
                {
                    wasSpawning = true;
                    int rampTicks = World.Hook.ShipSpawnRampTicks;
                    int stepIndex = Math.Max(0, rampTicks - SpawnTicksRemaining);
                    SpawnTicksRemaining--;

                    float baseMultiplier = World.Hook.ShipAddMomentumMultiplier;
                    baseMultiplier = float.IsFinite(baseMultiplier) ? Math.Clamp(baseMultiplier, 0f, 1f) : 0f;

                    float rampDecay = World.Hook.ShipSpawnRampDecay;
                    float spawnMultiplier = 1.0f;

                    if (SpawnTicksRemaining > 0 && rampTicks >= 2)
                    {
                        if (rampDecay > 0f && rampDecay < 1f)
                        {
                            spawnMultiplier = 1.0f - (1.0f - baseMultiplier) * MathF.Pow(rampDecay, stepIndex + 1);
                        }
                        else
                        {
                            float catchupPeak = World.Hook.ShipSpawnCatchupMultiplier;
                            int fleetCount = Fleet?.Ships?.Count ?? 1;
                            int activeSteps = rampTicks - 1;
                            bool useCatchup = rampTicks >= 3 && catchupPeak > 1.0f && fleetCount > 2;
                            int slowSteps = rampTicks >= 3 ? Math.Max(1, activeSteps / 2) : activeSteps;

                            if (stepIndex < slowSteps)
                            {
                                float progress = (stepIndex + 1) / (float)(slowSteps + 1);
                                float eased = progress * progress * (3.0f - 2.0f * progress);
                                spawnMultiplier = baseMultiplier + (1.0f - baseMultiplier) * eased;
                            }
                            else if (useCatchup)
                            {
                                int catchupSteps = activeSteps - slowSteps;
                                float u = (stepIndex - slowSteps + 0.5f) / catchupSteps;
                                spawnMultiplier = 1.0f + (catchupPeak - 1.0f) * MathF.Sin(MathF.PI * u);
                            }
                        }
                    }

                    effectiveSpeed *= spawnMultiplier;
                }
                else if (SpawnTicksRemaining > 0)
                {
                    SpawnTicksRemaining = 0;
                }

                // Clamp turn rate
                float clampedDelta = Math.Clamp(angleDiff, -maxTurnRate, maxTurnRate);
                float newAngle = currentAngle + clampedDelta;

                Vector2 baseMomentum = new Vector2(
                    effectiveSpeed * MathF.Cos(newAngle),
                    effectiveSpeed * MathF.Sin(newAngle)
                );

                float velCoupling = World.Hook.FlockVelocityCoupling;
                velCoupling = float.IsFinite(velCoupling) ? Math.Clamp(velCoupling, 0f, 1f) : 0f;
                if (velCoupling > 0.0001f)
                {
                    float damping = World.Hook.FlockVelocityDamping;
                    damping = float.IsFinite(damping) ? Math.Clamp(damping, 0f, 0.95f) : 0f;
                    float maxRatio = World.Hook.FlockMaxImpulseRatio;
                    if (!(maxRatio > 0f) || float.IsInfinity(maxRatio))
                        maxRatio = 0f;

                    Vector2 nextFlock = FlockVelocity * damping + PendingFlockImpulse;
                    if (float.IsNaN(nextFlock.X) || float.IsNaN(nextFlock.Y) || float.IsInfinity(nextFlock.X) || float.IsInfinity(nextFlock.Y))
                        nextFlock = Vector2.Zero;

                    float flockSpeedRef = wasSpawning ? MathF.Max(effectiveSpeed, baseCruiseSpeed) : effectiveSpeed;
                    float maxFlockSpeed = flockSpeedRef * maxRatio;
                    if (!(maxFlockSpeed > 1e-6f))
                    {
                        nextFlock = Vector2.Zero;
                    }
                    else if (nextFlock.LengthSquared() > maxFlockSpeed * maxFlockSpeed)
                    {
                        nextFlock *= maxFlockSpeed / nextFlock.Length();
                    }

                    if (nextFlock.LengthSquared() < 1e-12f)
                        nextFlock = Vector2.Zero;

                    FlockVelocity = nextFlock;
                    PendingFlockImpulse = Vector2.Zero;
                    Momentum = baseMomentum + FlockVelocity;
                }
                else
                {
                    FlockVelocity = Vector2.Zero;
                    PendingFlockImpulse = Vector2.Zero;
                    Momentum = baseMomentum;
                }
            }
            else
            {
                float drag = float.IsFinite(World.Hook.DragAbandoned)
                    ? Math.Clamp(World.Hook.DragAbandoned, 0f, 1f)
                    : 0.975f;

                if (Momentum != Vector2.Zero)
                {
                    Vector2 nextMomentum = Momentum * drag;
                    // Clamp negligible sub-pixel velocity (< 2.5e-5 units/ms => remaining total drift < 0.04 units / 0.075 px at 1080p)
                    // so stationary abandoned ships stop setting IsDirty and emitting redundant network updates every tick.
                    const float MinAbandonedSpeedSq = 2.5e-5f * 2.5e-5f;
                    Momentum = (drag < 1f && nextMomentum.LengthSquared() < MinAbandonedSpeedSq)
                        ? Vector2.Zero
                        : nextMomentum;
                }

                if (AngularVelocity != 0)
                {
                    AngularVelocity = AngularVelocity * drag;
                    if (MathF.Abs(AngularVelocity) < 0.000001f)
                        AngularVelocity = 0;
                }
            }
        }

        private void DoOutOfBoundsRules()
        {
            if (this.Fleet != null)
            {
                IsOOB = World.DistanceOutOfBounds(this.Fleet.FleetCenter) > 0;

                // Immediate fatal destruction if ship crosses beyond the outer map boundary
                if (World.Hook.OutOfBoundsDeathLine > 0 && World.DistanceOutOfBounds(Position) >= World.Hook.OutOfBoundsDeathLine)
                {
                    Die(null, null, null);
                }
            }
        }
    }
}
