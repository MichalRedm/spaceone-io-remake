namespace Game.Engine.Core.Steering
{
    using System.Collections.Generic;
    using System.Numerics;

    public static class FleetMath
    {
        public static Vector2 FleetCenterNaive(List<Ship> ships, Ship except = null)
        {
            Vector2 accumulator = Vector2.Zero;
            int count = 0;
            for (int i = 0; i < ships.Count; i++)
            {
                var ship = ships[i];
                if (ship == except)
                    continue;
                accumulator += ship.Position;
                count++;
            }

            if (count > 0)
                accumulator /= count;

            return accumulator;
        }

        public static Vector2 FleetCenterNaive(IEnumerable<Ship> ships, Ship except = null)
        {
            if (ships is List<Ship> list)
                return FleetCenterNaive(list, except);

            Vector2 accumulator = Vector2.Zero;
            int count = 0;
            foreach (var ship in ships)
            {
                if (ship == except)
                    continue;
                accumulator += ship.Position;
                count++;
            }

            if (count > 0)
                accumulator /= count;

            return accumulator;
        }

        public static Vector2 FleetMomentum(List<Ship> ships, Ship except = null)
        {
            Vector2 accumulator = Vector2.Zero;
            int count = 0;
            for (int i = 0; i < ships.Count; i++)
            {
                var ship = ships[i];
                if (ship == except)
                    continue;
                accumulator += ship.Momentum;
                count++;
            }

            if (count > 0)
                accumulator /= count;

            return accumulator;
        }

        public static Vector2 FleetMomentum(IEnumerable<Ship> ships, Ship except = null)
        {
            if (ships is List<Ship> list)
                return FleetMomentum(list, except);

            Vector2 accumulator = Vector2.Zero;
            int count = 0;
            foreach (var ship in ships)
            {
                if (ship == except)
                    continue;
                accumulator += ship.Momentum;
                count++;
            }

            if (count > 0)
                accumulator /= count;

            return accumulator;
        }
    }
}
