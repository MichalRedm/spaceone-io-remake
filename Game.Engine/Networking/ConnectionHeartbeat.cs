namespace Game.Engine.Networking
{
    using Game.Engine.Core;
    using System.Collections.Generic;

    public static class ConnectionHeartbeat
    {
        private static readonly object _syncLock = new object();
        private static readonly Dictionary<World, List<Connection>> _connectionsByWorld = new Dictionary<World, List<Connection>>();

        public static void Step(World world)
        {
            if (world == null)
                return;

            lock (_syncLock)
            {
                if (_connectionsByWorld.TryGetValue(world, out var connections))
                {
                    for (int i = 0; i < connections.Count; i++)
                        connections[i].WorldUpdateEvent.Set();
                }
            }
        }

        public static void Register(World world, Connection connection)
        {
            if (world == null || connection == null)
                return;

            lock (_syncLock)
            {
                if (!_connectionsByWorld.TryGetValue(world, out var connections))
                {
                    connections = new List<Connection>();
                    _connectionsByWorld[world] = connections;
                }
                connections.Add(connection);
            }
        }

        public static void Unregister(World world, Connection connection)
        {
            if (world == null || connection == null)
                return;

            lock (_syncLock)
            {
                if (_connectionsByWorld.TryGetValue(world, out var connections))
                    connections.Remove(connection);
            }
        }

        public static void RemoveWorld(World world)
        {
            if (world == null)
                return;

            lock (_syncLock)
            {
                _connectionsByWorld.Remove(world);
            }
        }
    }
}
