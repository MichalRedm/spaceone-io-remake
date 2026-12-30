namespace Game.Engine.Core
{
    using Game.API.Common;
    using Game.API.Common.Models;
    using Game.Engine.Core.Scoring;
    using Game.Engine.Core.SystemActors;
    using Game.Engine.Core.SystemActors.CTF;
    using Game.Engine.Networking;
    using RBush;
    using System;
    using System.Collections.Generic;
    using System.Linq;
    using System.Numerics;
    using System.Threading;

    public class World : IDisposable
    {
        public string WorldKey { get; set; }
        public string GameID { get; set; }
        public string ArenaID { get; set; }
        public bool IsPrivate { get; set; } = false;
        public PrivateWorldMetadata PrivateMetadata { get; set; } = null;

        private readonly CancellationTokenSource _shutdownCts = new CancellationTokenSource();
        public CancellationToken ShutdownToken => _shutdownCts.Token;

        public string GameMode
        {
            get
            {
                if (Hook == null) return "ffa";
                if (Hook.CTFMode) return "ctf";
                if (Hook.TeamMode) return "team";
                if (WorldKey == "bothell") return "bothell";
                if (Hook.BotHellMode) return "robo";
                if (WorldKey == "duel") return "duel";
                return "ffa";
            }
        }

        public int AdvertisedPlayerCount { get; set; }

        // the canonical game time, in milliseconds, from world start
        public uint Time { get; private set; } = 0;
        // offset between system clock and world start
        private readonly long OffsetTicks = 0;

        public Hook Hook { get; set; } = null;

        // spatial indices (RTree)
        // collectively these contain all the bodies in this world

        // the dynamic rtree is cleared and rebuilt every cycle
        private RBush<Body> RTreeDynamic = new RBush<Body>();
        // the static rtree is updated incrementally (originally for map tiles)
        private RBush<Body> RTreeStatic = new RBush<Body>();


        // lists of bodies, groups in the world
        public List<Body> Bodies = new List<Body>();
        public List<Group> Groups = new List<Group>();

        // list of IActors in the world. Actors are things that think.
        public List<IActor> Actors = new List<IActor>();

        // per-world player registry (owned by World to eliminate global lock contention)
        internal readonly List<Player> WorldPlayers = new List<Player>();

        // cached non-observer spectator count updated once per simulation tick
        public int SpectatorCount { get; private set; }

        // reader-writer lock allowing concurrent viewport snapshots between simulation ticks
        private readonly ReaderWriterLockSlim _syncLock = new ReaderWriterLockSlim(LockRecursionPolicy.NoRecursion);

        public void EnterReadLock() => _syncLock.EnterReadLock();
        public void ExitReadLock() => _syncLock.ExitReadLock();
        public void EnterWriteLock() => _syncLock.EnterWriteLock();
        public void ExitWriteLock() => _syncLock.ExitWriteLock();
        public bool IsWriteLockHeld => _syncLock.IsWriteLockHeld;

        // timer for world step entry
        private Timer Heartbeat = null;

        // most recent leaderboard available
        public Leaderboard Leaderboard = null;
        public volatile SerializedLeaderboard LeaderboardSnapshot = null;
        public bool ArenaRecordHasReset { get; set; } = false;
        public long ArenaRecordResetTime { get; set; } = 0;

        public Func<Fleet, Vector2> FleetSpawnPositionGenerator { get; set; }
        public Func<Leaderboard> LeaderboardGenerator { get; set; }
        public Func<Player, string, Fleet> NewFleetGenerator { get; set; }

        public GameConfiguration GameConfiguration { get; set; }

        public ScoringBase Scoring = new DefaultScoring();
        public FoodSpawner FoodSpawner { get; set; }

        private int LastObjectID = 0;
        public uint GenerateObjectID() => (uint)Interlocked.Increment(ref LastObjectID);

        private int LastUnknownSquadronNumber = 0;
        private readonly object _squadronLock = new object();
        public int NextUnknownSquadronNumber()
        {
            lock (_squadronLock)
            {
                LastUnknownSquadronNumber = (LastUnknownSquadronNumber % 99) + 1;
                return LastUnknownSquadronNumber;
            }
        }

        private static readonly char[] ArenaIdChars = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ".ToCharArray();

        public static string GenerateArenaID()
        {
            var bytes = new byte[6];
            using (var rng = System.Security.Cryptography.RandomNumberGenerator.Create())
            {
                rng.GetBytes(bytes);
            }
            var chars = new char[6];
            for (int i = 0; i < 6; i++)
            {
                chars[i] = ArenaIdChars[bytes[i] % ArenaIdChars.Length];
            }
            return new string(chars);
        }

        public World(Hook hook, GameConfiguration gameConfiguration, bool enableStepTimer = true)
        {
            this.GameConfiguration = gameConfiguration;
            OffsetTicks = DateTime.Now.Ticks;
            Hook = hook ?? Hook.Default;
            GameID = Guid.NewGuid().ToString().Replace("-", "");
            ArenaID = GenerateArenaID();

            Console.WriteLine($"Initializing World: {this.Hook.Name} (Arena ID: {this.ArenaID})");

            this.FoodSpawner = new FoodSpawner(this);
            InitializeSystemActors();
            if (enableStepTimer)
                InitializeStepTimer();
        }

        // main entry to the world. This will be called every Hook.StepSize milliseconds
        public void Step()
        {
            var start = DateTime.Now;
            uint nowMs = (uint)((start.Ticks - OffsetTicks) / 10000);
            StepAt(nowMs);
            CheckTimings(start);
        }

        /// <summary>
        /// Advances the world simulation deterministically to the specified canonical simulation time in milliseconds.
        /// </summary>
        public void StepAt(uint simulationTimeMs)
        {
            EnterWriteLock();
            try
            {
                Time = simulationTimeMs;

                // the dynamic index is rebuilt each step
                RebuildDynamicIndex();

                // every registered actor gets a chance to think
                ActorsThink();
                // every registered actor gets a chance to create and destroy new bodies
                ActorsCreateDestroy();

                // any bodies that were dirtied, need to be updated
                UpdateDirtyBodies();

                int spectators = 0;
                for (int i = 0; i < WorldPlayers.Count; i++)
                {
                    var wp = WorldPlayers[i];
                    if (wp != null && !wp.IsObserver && (wp.Connection?.IsSpectating ?? false))
                        spectators++;
                }
                SpectatorCount = spectators;
            }
            finally
            {
                ExitWriteLock();
            }
        }

        private void InitializeSystemActors()
        {
            InitializeSystemActor<SpawnLocationsActor>();
            InitializeSystemActor<WorldResizer>();
            InitializeSystemActor<LeaderboardActor>();
            InitializeSystemActor<Authenticator>();
            InitializeSystemActor<Advertisement>();
            InitializeSystemActor<RobotTender>();
            InitializeSystemActor<ObstacleTender>();
            InitializeSystemActor<CaptureTheFlag>();
            InitializeSystemActor<TeamColors>();
            InitializeSystemActor<RoomReset>();
            InitializeSystemActor<BotHellActor>();
        }

        public T GetActor<T>()
        {
            return this.Actors.OfType<T>().FirstOrDefault();
        }

        private void InitializeSystemActor<T>(T instance = null)
            where T : class, IActor, new()
        {
            var actor = instance ?? new T();
            actor.Init(this);
        }

        private void CheckTimings(DateTime start)
        {
            if (Time > 10000) // lets not get too excited if things slow down when initialized
            {
                var elapsed = DateTime.Now.Subtract(start).TotalMilliseconds;
                if (elapsed > Hook.StepTime)
                    Console.WriteLine($"**** 100% processing time warning: {elapsed}ms (Players: {Player.GetWorldPlayers(this).Count})");
                else if (elapsed > Hook.StepTime * 0.8f)
                    Console.WriteLine($"*** 80% processing time warning: {elapsed}ms (Players: {Player.GetWorldPlayers(this).Count})");
                else if (elapsed > Hook.StepTime * 0.5f)
                    Console.WriteLine($"** 50% processing time warning: {elapsed}ms (Players: {Player.GetWorldPlayers(this).Count})");
            }
        }

        private void UpdateDirtyBodies()
        {
            for (int i = 0; i < Bodies.Count; i++)
                Bodies[i].Update(Time);
        }

        private readonly List<Body> _dynamicBodiesBuffer = new List<Body>();

        private void ActorsCreateDestroy()
        {
            for (int i = 0; i < Actors.Count; i++)
                Actors[i].CreateDestroy();
        }

        private void ActorsThink()
        {
            int actorsCount = Actors.Count;
            for (int i = 0; i < Actors.Count; i++)
            {
                var actor = Actors[i];
                actor.Think();
                if (Actors.Count != actorsCount)
                    throw new Exception($"Collection modified in think time by {actor.GetType().Name}");
            }
        }

        private void RebuildDynamicIndex()
        {
            RTreeDynamic.Clear();
            _dynamicBodiesBuffer.Clear();

            for (int i = 0; i < Bodies.Count; i++)
            {
                var body = Bodies[i];
                body.Project(Time);

                if (!body.IsStatic)
                {
                    body.Envelope = new Envelope(
                        body.Position.X - body.Size,
                        body.Position.Y - body.Size,
                        body.Position.X + body.Size,
                        body.Position.Y + body.Size);
                    _dynamicBodiesBuffer.Add(body);
                }
            }

            RTreeDynamic.BulkLoad(_dynamicBodiesBuffer);
        }

        public IReadOnlyList<Body> SearchDynamic(in Envelope searchArea) => RTreeDynamic.Count == 0 ? Array.Empty<Body>() : RTreeDynamic.Search(searchArea);
        public IReadOnlyList<Body> SearchStatic(in Envelope searchArea) => RTreeStatic.Count == 0 ? Array.Empty<Body>() : RTreeStatic.Search(searchArea);

        public IEnumerable<Body> BodiesNear(Envelope searchArea)
        {
            if (RTreeStatic.Count == 0)
                return SearchDynamic(in searchArea);
            if (RTreeDynamic.Count == 0)
                return SearchStatic(in searchArea);
            return RTreeDynamic.Search(searchArea)
                    .Concat(RTreeStatic.Search(searchArea));
        }

        public IEnumerable<Body> BodiesNear(Vector2 point, int maximumDistance = 0)
        {
            if (maximumDistance == 0)
                return this.Bodies;
            else
            {
                var searchEnvelope = new Envelope(
                    point.X - maximumDistance / 2,
                    point.Y - maximumDistance / 2,
                    point.X + maximumDistance / 2,
                    point.Y + maximumDistance / 2
                );
                return BodiesNear(searchEnvelope);
            }
        }

        public void BodyAdd(Body body)
        {
            body.WorldBodyIndex = Bodies.Count;
            Bodies.Add(body);
            if (body.IsStatic)
                RTreeStatic.Insert(body);
        }

        public void BodyRemove(Body body)
        {
            int idx = body.WorldBodyIndex;
            if (idx < 0 || idx >= Bodies.Count || !ReferenceEquals(Bodies[idx], body))
                idx = Bodies.IndexOf(body);

            if (idx >= 0)
            {
                int lastIdx = Bodies.Count - 1;
                if (idx != lastIdx)
                {
                    var lastBody = Bodies[lastIdx];
                    Bodies[idx] = lastBody;
                    lastBody.WorldBodyIndex = idx;
                }
                Bodies.RemoveAt(lastIdx);
            }
            body.WorldBodyIndex = -1;

            if (body.IsStatic)
                RTreeStatic.Delete(body);
        }

        public void GroupAdd(Group group)
        {
            group.WorldGroupIndex = Groups.Count;
            Groups.Add(group);
        }

        public void GroupRemove(Group group)
        {
            int idx = group.WorldGroupIndex;
            if (idx < 0 || idx >= Groups.Count || !ReferenceEquals(Groups[idx], group))
                idx = Groups.IndexOf(group);

            if (idx >= 0)
            {
                int lastIdx = Groups.Count - 1;
                if (idx != lastIdx)
                {
                    var lastGroup = Groups[lastIdx];
                    Groups[idx] = lastGroup;
                    lastGroup.WorldGroupIndex = idx;
                }
                Groups.RemoveAt(lastIdx);
            }
            group.WorldGroupIndex = -1;
        }

        public float DistanceOutOfBounds(Vector2 position, int buffer = 0)
        {
            var pos = Vector2.Abs(position);
            return Math.Max(pos.X - Hook.WorldSize + buffer, Math.Max(pos.Y - Hook.WorldSize + buffer, 0));
        }

        private int _stepIsRunning = 0;
        private void InitializeStepTimer()
        {
            Heartbeat = new Timer((state) =>
            {
                if (Interlocked.CompareExchange(ref _stepIsRunning, 1, 0) == 0)
                {
                    try
                    {
                        Step();
                        ConnectionHeartbeat.Step(this);
                    }
                    finally
                    {
                        Interlocked.Exchange(ref _stepIsRunning, 0);
                    }
                }
            }, null, 0, Hook.StepTime);
        }

        public Vector2 RandomPosition()
        {
            return new Vector2
            {
                X = Random.Shared.Next(-Hook.WorldSize, Hook.WorldSize),
                Y = Random.Shared.Next(-Hook.WorldSize, Hook.WorldSize)
            };
        }

        public Vector2 RandomSpawnPosition(Fleet fleet = null)
        {
            if (FleetSpawnPositionGenerator != null)
                return FleetSpawnPositionGenerator(fleet);

            return RandomPosition();
        }

        #region IDisposable Support
        private bool disposedValue = false; // To detect redundant calls

        protected virtual void Dispose(bool disposing)
        {
            if (!disposedValue)
                if (disposing)
                {

                    try
                    {
                        _shutdownCts.Cancel();
                    }
                    catch (ObjectDisposedException) { }

                    Heartbeat?.Dispose();
                    ConnectionHeartbeat.RemoveWorld(this);

                    List<Player> playersToDestroy;
                    EnterWriteLock();
                    try
                    {
                        playersToDestroy = WorldPlayers.ToList();
                        for (int i = 0; i < playersToDestroy.Count; i++)
                        {
                            try
                            {
                                playersToDestroy[i].Destroy();
                            }
                            catch (Exception) { }
                        }
                    }
                    finally
                    {
                        ExitWriteLock();
                    }

                    _shutdownCts.Dispose();
                    _syncLock.Dispose();
                }
            disposedValue = true;
        }
        void IDisposable.Dispose()
        {
            Dispose(true);
        }
        #endregion
    }
}
