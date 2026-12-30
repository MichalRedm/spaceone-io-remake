namespace Game.Engine.Core
{
    using Game.API.Common;
    using Game.API.Common.Models;
    using Game.API.Common.Models.Auditing;
    using Game.Engine.Auditing;
    using Game.Engine.Core.Weapons;
    using Game.Engine.Networking;
    using Newtonsoft.Json;
    using System;
    using System.Collections.Generic;
    using System.Linq;
    using System.Net.Http;
    using System.Numerics;

    public class Player : IActor
    {
        public World World = null;
        public Fleet Fleet = null;

        public string PlayerID { get; set; }

        public Connection Connection { get; set; }

        private static readonly List<Player> EmptyPlayers = new List<Player>(0);

        public int Score { get; set; }
        public int KillStreak { get; set; } = 0;
        public int KillCount { get; set; } = 0;
        public int DeathCount { get; set; } = 0;


        public long LastKillTime { get; set; } = 0;


        public Player LastShipDeathKiller { get; set; }
        public long LastShipDeathTime { get; set; } = 0;

        public ControlInput ControlInput { get; set; }
        private bool IsControlNew = false;

        public List<PlayerMessage> Messages { get; set; } = new List<PlayerMessage>();

        private readonly object _observerLock = new object();
        private List<Action<PlayerMessage>> _messageObservers = null;

        /// <summary>
        /// True when this connection is a passive observer/recorder that should not count as an active player or spectator.
        /// </summary>
        public bool IsObserver { get; set; } = false;

        public bool IsAlive { get; set; } = false;
        public bool IsStillPlaying { get; set; } = false;
        public long AliveSince { get; set; } = 0;
        public long DeadSince { get; set; } = 0;
        public long TimeDeath { get; set; } = 0;

        public Vector2? DeathPosition { get; set; } = null;

        public bool IsInvulnerable { get; set; } = false;
        public bool Backgrounded { get; internal set; }

        public long SpawnTime;
        public int SpawnInvulnerableTime => World.Hook.SpawnInvulnerabilityTime;
        public long InvulnerableUntil = 0;
        public bool DisableSpawnInvulnerability { get; set; } = false;

        public Sprites ShipSprite { get; set; }
        public string Color { get; set; }
        public string Token { get; set; }

        public bool AuthenticationStarted { get; set; }
        public List<string> Roles { get; set; } = null;
        public string LoginName { get; set; }

        public bool PendingDestruction { get; set; } = false;
        public bool IsDestroyed { get; private set; } = false;
        private bool IsSpawning = false;

        public string IP { get; set; } = null;

        public int UnknownSquadronNumber { get; set; } = 0;

        private readonly object _controlLock = new object();
        private Vector2 _pendingAimPosition;
        private string _pendingCustomData;
        private bool CummulativeBoostRequested = false;
        private bool CummulativeShootRequested = false;

        public Vector2? SpawnLocation { get; set; } = null;
        public Vector2? SpawnMomentum { get; set; } = null;

        public Player()
        {
            PlayerID = Guid.NewGuid().ToString().Replace("-", "");
        }

        public void SetControl(Vector2 position, bool boostRequested, bool shootRequested, string customData)
        {
            lock (_controlLock)
            {
                if (boostRequested)
                    CummulativeBoostRequested = true;
                if (shootRequested)
                    CummulativeShootRequested = true;

                _pendingAimPosition = position;
                _pendingCustomData = customData;
                this.IsControlNew = true;
            }
        }

        public void SetControl(ControlInput input)
        {
            if (input == null)
                return;

            this.ControlInput = input;
            SetControl(input.Position, input.BoostRequested, input.ShootRequested, input.CustomData);
        }

        public virtual void CreateDestroy()
        {
            if (IsSpawning && !IsAlive && Fleet == null)
            {
                IsSpawning = false;

                IsAlive = true;

                Fleet = CreateFleet(Color);

                Fleet.SpawnLocation = SpawnLocation;
                Fleet.Init(World);

                RemoteEventLog.SendEvent(new AuditEventSpawn
                {
                    Player = this.ToAuditModelPlayer()
                }, World);

                if (SpawnMomentum != null)
                    foreach (var ship in Fleet.NewShips)
                        ship.Momentum = SpawnMomentum.Value;

                if (!DisableSpawnInvulnerability)
                    SetInvulnerability(SpawnInvulnerableTime);

                SpawnTime = World.Time;
            }

            if (PendingDestruction)
            {
                Destroy();
                PendingDestruction = false;
            }

            IsStillPlaying = !IsObserver
                && !PendingDestruction
                && DeadSince > World.Time - World.Hook.PlayerCountGracePeriodMS;
        }

        public void Destroy()
        {
            IsDestroyed = true;
            lock (_observerLock)
            {
                _messageObservers?.Clear();
            }

            Die();

            if (Fleet != null)
            {
                Fleet.Destroy();
                Fleet = null;
            }

            if (this.Connection != null)
                try
                {
                    ((IDisposable)this.Connection).Dispose();
                }
                catch (Exception) { }
            this.Connection = null;

            World.Actors.Remove(this);

            var worldPlayers = GetWorldPlayers(World);
            worldPlayers.Remove(this);
        }

        public void Init(World world)
        {
            IsDestroyed = false;
            World = world;
            world.Actors.Add(this);

            var worldPlayers = GetWorldPlayers(world);
            worldPlayers.Add(this);

        }

        public string Name { get; set; }
        public ulong LoginID { get; set; }

        public static List<Player> GetTeam(World world, string color)
        {
            return Player.GetWorldPlayers(world)
                .Where(p => p.IsAlive)
                .Where(p => p.Color == color)
                .ToList();
        }

        public static List<Player> GetWorldPlayers(World world)
        {
            return world != null ? world.WorldPlayers : EmptyPlayers;
        }

        /// <summary>
        /// Retained for API compatibility; player lists are now owned directly by each <see cref="World"/> instance.
        /// </summary>
        public static void RemoveWorld(World world)
        {
        }

        public void SetInvulnerability(int duration)
        {
            if (duration == 0)
            {
                InvulnerableUntil = 0;
                IsInvulnerable = false;
            }
            else
            {
                InvulnerableUntil = World.Time + duration;
                IsInvulnerable = true;
            }
        }

        public virtual void Think()
        {
            if (!IsAlive)
                return;

            if (TimeDeath > 0 && TimeDeath < World.Time)
                this.PendingDestruction = true;


            bool hasNewControl = false;
            Vector2 aimPos = Vector2.Zero;
            bool boostReq = false;
            bool shootReq = false;
            string customData = null;

            lock (_controlLock)
            {
                if (this.IsControlNew)
                {
                    hasNewControl = true;
                    aimPos = _pendingAimPosition;
                    boostReq = CummulativeBoostRequested;
                    shootReq = CummulativeShootRequested;
                    customData = _pendingCustomData;

                    CummulativeBoostRequested = false;
                    CummulativeShootRequested = false;
                    this.IsControlNew = false;
                }
            }

            if (hasNewControl)
            {
                if (float.IsNaN(aimPos.X) || float.IsNaN(aimPos.Y) || float.IsInfinity(aimPos.X) || float.IsInfinity(aimPos.Y))
                    aimPos = Vector2.Zero;

                Fleet.AimTarget = aimPos;
                Fleet.BoostRequested = boostReq;
                Fleet.ShootRequested = shootReq;
                Fleet.CustomData = customData;
            }

            if (IsInvulnerable)
            {
                if (World.Time > InvulnerableUntil)
                    IsInvulnerable = false;
            }
        }

        protected virtual Fleet CreateFleet(string color)
        {
            if (World.NewFleetGenerator != null)
                return World.NewFleetGenerator(this, color);
            else
                return new Fleet
                {
                    Owner = this,
                    Caption = this.Name,
                    Color = color
                };
        }

        public void Spawn(string name, Sprites sprite, string color, string token)
        {
            // sanitize the name
            if (name != null
                && name.Length > World.Hook.MaxNameLength)
                name = name.Substring(0, World.Hook.MaxNameLength);

            if (string.IsNullOrWhiteSpace(name))
            {
                if (UnknownSquadronNumber == 0)
                {
                    UnknownSquadronNumber = World != null ? World.NextUnknownSquadronNumber() : 1;
                }
                name = $"Unknown Fleet #{UnknownSquadronNumber}";
            }

            lock (_controlLock)
            {
                CummulativeBoostRequested = false;
                CummulativeShootRequested = false;
            }

            Name = name;

            ShipSprite = sprite;
            Color = color;
            Token = token;

            AliveSince = World.Time;
            DeathPosition = null;

            IsSpawning = true;
        }

        public void OnAuthenticated()
        {
            if (this.Connection != null)
            {
                this.Connection.Events.Enqueue(new BroadcastEvent
                {
                    EventType = "authenticated",
                    Data = JsonConvert.SerializeObject(new
                    {
                        roles = this.Roles,
                        loginName = this.LoginName
                    })
                });
            }
        }

        protected virtual void OnDeath(Player player = null)
        {
            if (!string.IsNullOrEmpty(this.Token) && !string.IsNullOrEmpty(player?.Token))
                RemoteEventLog.SendEvent(new OnDeath
                {
                    token = this.Token,
                    name = this.Name,
                    killedBy = player?.Token
                });
        }

        public void Exit()
        {
            if (IsAlive)
            {
                DeadSince = World.Time;
                if (Fleet != null)
                {
                    DeathPosition = Fleet.FleetCenter;
                    Fleet.Abandon();

                    Fleet.Ships.Clear();
                    Fleet.PendingDestruction = true;
                }
                OnDeath();

                Fleet = null;
                IsAlive = false;
            }
        }

        public void Die(Player player = null)
        {
            if (IsAlive)
            {
                DeadSince = World.Time;
                if (Fleet != null)
                {
                    DeathPosition = Fleet.FleetCenter;
                    Fleet.PendingDestruction = true;
                }
                OnDeath(player);

                Fleet = null;
                IsAlive = false;
            }
        }

        /// <summary>
        /// Registers a non-destructive observer callback invoked when messages are sent to this player.
        /// </summary>
        public void AddMessageObserver(Action<PlayerMessage> observer)
        {
            if (observer == null)
                return;

            lock (_observerLock)
            {
                if (IsDestroyed)
                    return;

                _messageObservers ??= new List<Action<PlayerMessage>>();
                if (!_messageObservers.Contains(observer))
                    _messageObservers.Add(observer);
            }
        }

        /// <summary>
        /// Unregisters a previously attached message observer callback.
        /// </summary>
        public void RemoveMessageObserver(Action<PlayerMessage> observer)
        {
            if (observer == null)
                return;

            lock (_observerLock)
            {
                _messageObservers?.Remove(observer);
            }
        }

        public void SendMessage(string message, string type = "message", int pointsDelta = 0, object extraData = null)
        {
            var playerMessage = new PlayerMessage
            {
                Type = type,
                Message = message,
                ExtraData = extraData,
                PointsDelta = pointsDelta
            };
            if (!IsObserver)
                this.Messages.Add(playerMessage);

            Action<PlayerMessage>[] snapshot = null;
            lock (_observerLock)
            {
                if (_messageObservers != null && _messageObservers.Count > 0)
                    snapshot = _messageObservers.ToArray();
            }

            if (snapshot != null)
            {
                for (int i = 0; i < snapshot.Length; i++)
                    snapshot[i](playerMessage);
            }
        }

        public List<PlayerMessage> GetMessages()
        {
            if (Messages.Count > 0)
            {
                var m = Messages;
                Messages = new List<PlayerMessage>();
                return m;
            }
            else
                return null;
        }

        public AuditModelPlayer ToAuditModelPlayer()
        {
            return new AuditModelPlayer
            {
                LoginID = this.LoginID,
                LoginName = this.LoginName,
                PlayerID = this.PlayerID,
                FleetID = this.Fleet?.ID ?? 0,
                FleetName = this.Name,
                FleetSize = this.Fleet?.Ships?.Count ?? 0,
                Score = this.Score,
                AliveSince = this.AliveSince,
                Latency = this.Connection?.Latency ?? 0,
                KillCount = this.KillCount,
                KillStreak = this.KillStreak,



                Position = this.Fleet?.FleetCenter,
                Momentum = this.Fleet?.FleetMomentum
            };
        }
    }
}
