namespace Game.Engine.Core.Weapons
{
    using System;
    using System.Numerics;

    public class ShipWeaponBullet : ActorBody, IShipWeapon
    {
        public Fleet OwnedByFleet { get; set; }
        public long TimeDeath { get; set; }
        public long TimeBirth { get; set; }

        public float ThrustAmount { get; set; }

        public bool Consumed { get; set; }

        private Vector2 _cachedThrust;
        private float _cachedAngle;
        private float _cachedThrustAmount;
        private bool _hasCachedThrust;

        public ShipWeaponBullet()
        {
            CausesCollisions = true;
        }

        public override void Think()
        {
            base.Think();

            if (!_hasCachedThrust || Angle != _cachedAngle || ThrustAmount != _cachedThrustAmount)
            {
                _cachedAngle = Angle;
                _cachedThrustAmount = ThrustAmount;
                _cachedThrust = new Vector2(MathF.Cos(Angle), MathF.Sin(Angle)) * ThrustAmount * 10;
                _hasCachedThrust = true;
            }
            Momentum = _cachedThrust;

            if (OwnedByFleet.PendingDestruction)
                TimeDeath = World.Time;

            if (World.Time >= TimeDeath)
                PendingDestruction = true;
        }

        protected override void Collided(ICollide otherObject)
        {
            TimeDeath = World.Time;
        }

        public virtual void FireFrom(Ship ship, ActorGroup group)
        {
            World = ship.World;
            var bulletOrigin = ship.Position
                + new Vector2(MathF.Cos(ship.Angle), MathF.Sin(ship.Angle)) * ship.Size;

            var momentum =
                new Vector2(MathF.Cos(ship.Angle), MathF.Sin(ship.Angle))
                * Vector2.Distance(ship.Momentum, Vector2.Zero);


            this.Momentum = momentum;
            this.Position = bulletOrigin;

            if (World.Hook.PrecisionBullets && ship.Fleet != null && ship.Fleet.AimTarget != Vector2.Zero && ship.Fleet.AimTarget.Length() > 0.001f)
            {
                Vector2 toTarget = Vector2.Zero;
                if (World.Hook.PrecisionBulletsMinimumRange > 0)
                {
                    var minAim = Vector2.Normalize(ship.Fleet.AimTarget) * MathF.Max(ship.Fleet.AimTarget.Length(), World.Hook.PrecisionBulletsMinimumRange);

                    toTarget = (ship.Fleet.FleetCenter + minAim) - ship.Position;
                }
                else
                    toTarget = (ship.Fleet.FleetCenter + ship.Fleet.AimTarget) - ship.Position;

                var noise = 0f;
                if (ship.Fleet.Ships.Count > 1)
                    noise = ((float)Random.Shared.NextDouble() - 0.5f) * World.Hook.PrecisionBulletsNoise;

                this.Angle = MathF.Atan2(toTarget.Y, toTarget.X)
                    + noise;
            }
            else
            {
                var noise = 0f;
                if (ship.Fleet?.Ships.Count > 1)
                    noise = ((float)Random.Shared.NextDouble() - 0.5f) * World.Hook.PrecisionBulletsNoise;

                this.Angle = ship.Angle + noise;
            }

            this.OwnedByFleet = ship.Fleet;
            this.Sprite = ship.BulletSprite;
            this.Size = World.Hook.BulletSize;
            this.Color = ship.Color;

            var shipCount = Math.Max(1, ship.Fleet.Ships.Count);
            this.ThrustAmount = World.Hook.CalculateShotThrust(shipCount) * World.Hook.ShotThrustConverter;

            this.TimeBirth = World.Time;
            if (World.Hook.BulletLifeTable != null && shipCount < World.Hook.BulletLifeTable.Length)
                this.TimeDeath = World.Time + World.Hook.BulletLifeTable[shipCount];
            else
                this.TimeDeath = World.Time + (long)(World.Hook.BulletLifeB + World.Hook.BulletLifeM * shipCount);
            this.Group = group;
        }

        public bool Active => this.Exists;
    }
}
