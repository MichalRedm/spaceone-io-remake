namespace Game.Engine.Core
{
    using System;
    using System.Collections.Generic;
    using System.Numerics;

    public class FoodSpawner
    {
        private readonly World World;
        private int[] _sectorCounts = Array.Empty<int>();
        private double[] _sectorWeights = Array.Empty<double>();
        private readonly List<Vector2> _foodPositions = new List<Vector2>(256);

        public FoodSpawner(World world)
        {
            this.World = world;
        }

        public Vector2 GetSpawnPosition()
        {
            int worldSize = World.Hook.WorldSize;
            float sectorSize = MathF.Max(200f, World.Hook.FoodSectorSize);
            float arenaSpan = worldSize * 2f;

            int m = Math.Max(2, (int)MathF.Floor(arenaSpan / sectorSize));
            int totalSectors = m * m;

            if (_sectorCounts.Length != totalSectors)
            {
                _sectorCounts = new int[totalSectors];
                _sectorWeights = new double[totalSectors];
            }
            else
            {
                Array.Clear(_sectorCounts, 0, totalSectors);
            }
            _foodPositions.Clear();

            bool acquiredRead = !World.IsWriteLockHeld;
            if (acquiredRead)
                World.EnterReadLock();
            try
            {
                // Single pass over World.Bodies to count sectors and cache food positions
                var bodies = World.Bodies;
                for (int i = 0; i < bodies.Count; i++)
                {
                    var body = bodies[i];
                    if (body is Food && body.Exists)
                    {
                        var pos = body.Position;
                        _foodPositions.Add(pos);
                        int col = (int)MathF.Floor((pos.X + worldSize) / arenaSpan * m);
                        int row = (int)MathF.Floor((pos.Y + worldSize) / arenaSpan * m);
                        col = Math.Clamp(col, 0, m - 1);
                        row = Math.Clamp(row, 0, m - 1);
                        _sectorCounts[row * m + col]++;
                    }
                }
            }
            finally
            {
                if (acquiredRead)
                    World.ExitReadLock();
            }

            // Calculate inverse-count selection weights
            float pressure = World.Hook.FoodSelectionPressure;
            double sumWeights = 0.0;
            for (int i = 0; i < totalSectors; i++)
            {
                double w = Math.Pow(_sectorCounts[i] + 1.0, -pressure);
                _sectorWeights[i] = w;
                sumWeights += w;
            }

            // Sample a sector
            double r = Random.Shared.NextDouble() * sumWeights;
            int chosenSector = 0;
            double cumulative = 0.0;
            for (int i = 0; i < totalSectors; i++)
            {
                cumulative += _sectorWeights[i];
                if (r <= cumulative)
                {
                    chosenSector = i;
                    break;
                }
            }

            int chosenCol = chosenSector % m;
            int chosenRow = chosenSector / m;

            float cellW = arenaSpan / m;
            float cellH = arenaSpan / m;

            float xMin = -worldSize + chosenCol * cellW;
            float yMin = -worldSize + chosenRow * cellH;

            // Micro-positioning within the sector: select best of 3 candidate jitter positions
            Vector2 bestCandidate = Vector2.Zero;
            float maxMinDistSq = -1f;

            for (int attempt = 0; attempt < 3; attempt++)
            {
                float candX = xMin + (float)Random.Shared.NextDouble() * cellW;
                float candY = yMin + (float)Random.Shared.NextDouble() * cellH;
                Vector2 candidate = new Vector2(candX, candY);

                float closestDistSq = float.MaxValue;
                for (int i = 0; i < _foodPositions.Count; i++)
                {
                    float dSq = Vector2.DistanceSquared(candidate, _foodPositions[i]);
                    if (dSq < closestDistSq)
                        closestDistSq = dSq;
                }

                if (closestDistSq > maxMinDistSq)
                {
                    maxMinDistSq = closestDistSq;
                    bestCandidate = candidate;
                }
            }

            return bestCandidate;
        }
    }
}
