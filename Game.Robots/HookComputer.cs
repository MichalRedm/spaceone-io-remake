namespace Game.Robots
{
    using Game.API.Common.Models;

    public class HookComputer
    {
        public Hook Hook { get; set; }

        public float ShipThrust(int fleetSize)
        {
            int size = System.Math.Max(1, fleetSize);
            if (Hook.BaseThrust != null && size < Hook.BaseThrust.Length)
                return Hook.BaseThrust[size] * Hook.BaseThrustConverter;
            return (19.2263f * System.MathF.Pow(size + 1.70f, -0.2653f)) * Hook.BaseThrustConverter;
        }

        public float ShotThrust(int fleetSize)
        {
            return Hook.CalculateShotThrust(fleetSize) * Hook.ShotThrustConverter;
        }

        public int BulletLife(int fleetSize)
        {
            if (Hook.BulletLifeTable != null && fleetSize < Hook.BulletLifeTable.Length)
                return Hook.BulletLifeTable[fleetSize];
            return (int)(Hook.BulletLifeB + Hook.BulletLifeM * fleetSize);
        }

        public float BoostPeakSpeed(int fleetSize)
        {
            return Hook.CalculateBoostPeak(fleetSize) * Hook.BaseThrustConverter * Hook.MaxMomentumCoefficient;
        }

        public int ShotCooldown(int fleetSize)
        {
            int n = System.Math.Max(1, fleetSize);
            int stepTime = Hook.StepTime > 0 ? Hook.StepTime : 40;
            return (13 + n - (n + 4) / 10) * stepTime;
        }
    }
}
