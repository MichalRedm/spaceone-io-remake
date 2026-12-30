namespace Game.Engine.Core
{
    using System;
    using System.Linq;
    using System.Numerics;
    using Game.API.Common;

    public class Robot : Player
    {
        public bool AutoSpawn { get; set; } = true;

        public Fleet ExcludeFleet { get; set; } = null;

        private long SpawnTimeAfter = 0;
        public bool OneLifeOnly { get; set; } = false;
        public bool AttackRobots { get; set; } = false;
        public int ShipSize { get; set; } = 10;

        public Robot() : base()
        {
        }

        protected override Fleet CreateFleet(string color)
        {
            return new RobotFleet
            {
                Owner = this,
                Caption = this.Name,
                Color = color,
                ShipSize = ShipSize
            };
        }


        public override void CreateDestroy()
        {
            base.CreateDestroy();

            if (!IsAlive)
            {
                if (AutoSpawn && World.Time > SpawnTimeAfter)
                    this.Spawn(Name, ShipSprite, "green", "");
            }
        }

        protected override void OnDeath(Player player = null)
        {
            base.OnDeath(player);

            if (OneLifeOnly) { 
                PendingDestruction = true;
            } else { 
                var delay = (World.Hook.BotRespawnDelay * World.AdvertisedPlayerCount) + 1;
                delay = delay < World.Hook.BotMaxRespawnDelay ? delay : World.Hook.BotMaxRespawnDelay;
                SpawnTimeAfter = World.Time + delay;
            }
        }

        public override void Think()
        {
            if (!IsAlive)
                return;

            var myCenter = this.Fleet.FleetCenter;
            var myFleetId = this.Fleet.ID;

            Player targetPlayer = null;
            float bestPlayerDistSq = float.MaxValue;
            var worldPlayers = GetWorldPlayers(World);
            for (int i = 0; i < worldPlayers.Count; i++)
            {
                var p = worldPlayers[i];
                if (p == this || !p.IsAlive)
                    continue;
                if (ExcludeFleet != null && (p.Fleet == ExcludeFleet || (p as Robot)?.ExcludeFleet == ExcludeFleet))
                    continue;
                if (p.Fleet == null || p.Fleet.Ships == null || p.Fleet.Ships.Count == 0)
                    continue;
                if (!AttackRobots && p.Name != null && p.Name.StartsWith("🤖"))
                    continue;

                float dSq = Vector2.DistanceSquared(p.Fleet.FleetCenter, myCenter);
                if (dSq < bestPlayerDistSq)
                {
                    bestPlayerDistSq = dSq;
                    targetPlayer = p;
                }
            }

            var vel = Vector2.Zero;
            if (targetPlayer != null)
            {
                vel += targetPlayer.Fleet.FleetCenter - myCenter;
                this.ControlInput.ShootRequested = true;
            }
            else
            {
                var angle = (float)((World.Time - SpawnTime) / 3000.0f) * MathF.PI * 2;
                vel += new Vector2(MathF.Cos(angle), MathF.Sin(angle));
            }

            var danger = false;
            Body closestBullet = null;
            float bestBulletDistSq = float.MaxValue;
            var bodies = World.Bodies;
            for (int i = 0; i < bodies.Count; i++)
            {
                var b = bodies[i];
                var grp = b.Group;
                if (grp == null || grp.OwnerID == myFleetId)
                    continue;
                if (grp.GroupType != GroupTypes.VolleyBullet && grp.GroupType != GroupTypes.VolleySeeker)
                    continue;

                float dSq = Vector2.DistanceSquared(b.Position, myCenter);
                if (dSq < bestBulletDistSq)
                {
                    bestBulletDistSq = dSq;
                    closestBullet = b;
                }
            }

            if (closestBullet != null)
            {
                if (bestBulletDistSq < 500f * 500f)
                {
                    var avoid = myCenter - closestBullet.Position;
                    vel += avoid * 20_000 / avoid.LengthSquared();
                }
                if (bestBulletDistSq < 30f * 30f)
                {
                    danger = true;
                }
            }

            this.ControlInput.Position = vel;
            this.ControlInput.BoostRequested = danger;

            this.SetControl(ControlInput);

            base.Think();
        }
    }
}