namespace Game.Engine.Core.Weapons
{
    using Game.API.Common;
    using System;
    using System.Collections.Generic;

    public class ShipWeaponVolley<T> : ActorGroup
        where T : IShipWeapon, new()
    {
        public Fleet FiredFrom { get; set; }
        public List<IShipWeapon> NewWeapons { get; set; } = new List<IShipWeapon>();
        public List<IShipWeapon> AllWeapons { get; set; } = new List<IShipWeapon>();
        private readonly List<(Ship Ship, long FireBy)> _firingSequence = new List<(Ship, long)>();
        private Action<IShipWeapon> Configure;

        public static void FireFrom(Fleet fleet, Action<IShipWeapon> configure = null)
        {
            var volley = new ShipWeaponVolley<T>
            {
                Configure = configure,
                FiredFrom = fleet,
                GroupType = GroupTypes.VolleyBullet,
                OwnerID = fleet.ID,
                ZIndex = 100,
                Color = fleet.Color
            };

            var ships = fleet.Ships;
            var fireTime = fleet.World.Time;
            for (var i = 0; i < ships.Count; i++)
                volley._firingSequence.Add((ships[i], fireTime));

            volley.Init(fleet.World);
        }

        public override void Think()
        {
            base.Think();

            int count = _firingSequence.Count;
            if (count > 0)
            {
                int writeIdx = 0;
                for (int i = 0; i < count; i++)
                {
                    var entry = _firingSequence[i];
                    var ship = entry.Ship;
                    var fireBy = entry.FireBy;

                    if (
                        ship.Exists
                        && !ship.PendingDestruction
                        && !ship.Abandoned
                        && ship.Fleet != null
                        && fireBy <= ship.World.Time
                        && fireBy > 0)
                    {
                        var shipWeapon = new T();
                        shipWeapon.FireFrom(ship, this);
                        Configure?.Invoke(shipWeapon);

                        this.NewWeapons.Add(shipWeapon);
                    }
                    else
                    {
                        _firingSequence[writeIdx++] = entry;
                    }
                }

                if (writeIdx < count)
                    _firingSequence.RemoveRange(writeIdx, count - writeIdx);
            }

            if (!this.PendingDestruction && NewWeapons.Count == 0)
            {
                bool anyActive = false;
                for (int i = 0; i < AllWeapons.Count; i++)
                {
                    if (AllWeapons[i].Active)
                    {
                        anyActive = true;
                        break;
                    }
                }
                if (!anyActive)
                    this.PendingDestruction = true;
            }
        }

        public override void CreateDestroy()
        {
            base.CreateDestroy();

            for (int i = 0; i < NewWeapons.Count; i++)
                NewWeapons[i].Init(World);

            AllWeapons.AddRange(NewWeapons);
            NewWeapons.Clear();
        }
    }
}