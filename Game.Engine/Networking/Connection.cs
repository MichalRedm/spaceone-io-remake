using Newtonsoft.Json;

namespace Game.Engine.Networking
{
    using Game.API.Common;
    using Game.API.Common.Models;
    using Game.Engine.Core;
    using Game.Engine.Core.Steering;
    using Game.Engine.Networking.FlatBuffers;
    using Google.FlatBuffers;
    using Microsoft.AspNetCore.Http;
    using Microsoft.Extensions.Logging;
    using Nito.AsyncEx;
    using RBush;
    using System;
    using System.Collections.Concurrent;
    using System.Collections.Generic;
    using System.IO;
    using System.Linq;
    using System.Net.WebSockets;
    using System.Numerics;
    using System.Text.RegularExpressions;
    using System.Threading;
    using System.Threading.Tasks;

    public class Connection : IDisposable
    {
        private static readonly List<Connection> connections = new List<Connection>();

        private readonly ILogger<Connection> Logger = null;
        private readonly SemaphoreSlim WebsocketSendingSemaphore = new SemaphoreSlim(1, 1);
        private readonly BodyCache BodyCache = new BodyCache();
        private readonly FlatBufferBuilder _viewBuilder = new FlatBufferBuilder(4096);
        private readonly FlatBufferBuilder _pingBuilder = new FlatBufferBuilder(64);
        private readonly Body _followBodyScratch = new Body();
        private readonly List<Offset<NetGroup>> _groupOffsetsScratch = new List<Offset<NetGroup>>(32);
        private readonly List<Offset<NetAnnouncement>> _announcementOffsetsScratch = new List<Offset<NetAnnouncement>>(8);

        private WebSocket Socket = null;

        private World world = null;
        private Player player = null;

        private int HookHash = 0;
        private long LeaderboardTime = 0;

        public AsyncAutoResetEvent WorldUpdateEvent = null;

        public bool Backgrounded { get; set; } = false;
        public uint ClientFPS { get; set; } = 0;
        public uint ClientVPS { get; set; } = 0;
        public uint ClientUPS { get; set; } = 0;
        public uint ClientCS { get; set; } = 0;
        private const uint MaxPlayerBandwidth = 150u;
        private const uint MaxObserverBandwidth = 1000u;
        private const int MaxOnScreenBurstUpdates = 400;

        public uint Bandwidth { get; set; } = 100;
        public uint Latency { get; set; } = 0;

        public bool IsSpectating { get; set; } = false;

        public bool IsObserver { get; private set; } = false;

        public Fleet SpectatingFleet = null;

        private readonly object _observerStateLock = new object();
        private bool _observerDisposed = false;
        private ObserverTarget _observerTarget = null;
        private Player _observedPlayer = null;
        private bool _observedMirrorPov = false;
        private uint _observedFleetId = 0;
        private Fleet _leaderFleet = null;
        private uint _leaderSwitchedAt = 0;
        private Vector2 _lastObservedPosition = Vector2.Zero;
        private readonly ConcurrentQueue<PlayerMessage> _mirroredMessages = new ConcurrentQueue<PlayerMessage>();
        private readonly List<PlayerMessage> _mirroredMessageScratch = new List<PlayerMessage>();

        public string CustomData = null;

        public Queue<BroadcastEvent> Events = new Queue<BroadcastEvent>();

        public Connection(ILogger<Connection> logger)
        {
            this.Logger = logger;
            WorldUpdateEvent = new AsyncAutoResetEvent();
        }

        public async Task StartSynchronizing(CancellationToken cancellationToken)
        {
            try
            {
                while (!cancellationToken.IsCancellationRequested)
                {
                    await WorldUpdateEvent.WaitAsync(cancellationToken);
                    await StepAsync(cancellationToken);
                }
            }
            catch (OperationCanceledException) { }
            catch (WebSocketException) { }
            catch (ObjectDisposedException) { }
        }

        private Offset<Vec2> FromPositionVector(FlatBufferBuilder builder, Vector2 vector)
        {
            return Vec2.CreateVec2(builder, vector.X, vector.Y);
        }

        private void OnObservedPlayerMessage(PlayerMessage msg)
        {
            if (msg != null)
                _mirroredMessages.Enqueue(msg);
        }

        private void UpdateObservedPlayer(Player target, bool wantMirror, uint observedFleetId = 0)
        {
            lock (_observerStateLock)
            {
                if (_observerDisposed)
                {
                    target = null;
                    wantMirror = false;
                    observedFleetId = 0;
                }

                if (ReferenceEquals(_observedPlayer, target) && _observedMirrorPov == wantMirror)
                {
                    _observedFleetId = target != null ? observedFleetId : 0;
                    return;
                }

                if (_observedPlayer != null)
                    _observedPlayer.RemoveMessageObserver(OnObservedPlayerMessage);

                while (_mirroredMessages.TryDequeue(out _)) { }

                _observedPlayer = target;
                _observedMirrorPov = target != null && wantMirror;
                _observedFleetId = target != null ? observedFleetId : 0;

                if (_observedPlayer != null && _observedMirrorPov)
                    _observedPlayer.AddMessageObserver(OnObservedPlayerMessage);
            }
        }

        private void DetachObservedPlayer()
        {
            UpdateObservedPlayer(null, false);
        }

        private void ShutdownObserver()
        {
            lock (_observerStateLock)
            {
                _observerDisposed = true;
                _observerTarget = null;
                if (_observedPlayer != null)
                {
                    _observedPlayer.RemoveMessageObserver(OnObservedPlayerMessage);
                    _observedPlayer = null;
                }
                _observedMirrorPov = false;
                _observedFleetId = 0;
                while (_mirroredMessages.TryDequeue(out _)) { }
            }
        }

        private static Player FindBestAlivePlayer(List<Player> worldPlayers)
        {
            Player bestPlayer = null;
            long bestScore = -1;
            for (int i = 0; i < worldPlayers.Count; i++)
            {
                var p = worldPlayers[i];
                if (p != null && !p.IsObserver && p.IsAlive && p.Fleet != null)
                {
                    long score = (long)p.Score * 10000 + (10000 - p.Fleet.ID);
                    if (score > bestScore)
                    {
                        bestScore = score;
                        bestPlayer = p;
                    }
                }
            }
            return bestPlayer;
        }

        private void ResolveObserverView(
            ObserverTarget observerTarget,
            List<Player> worldPlayers,
            out Player followPlayer,
            out Fleet followFleet,
            out Body followBody)
        {
            followPlayer = null;
            followFleet = null;
            followBody = null;

            switch (observerTarget.Mode)
            {
                case ObserverMode.PlayerId:
                {
                    string targetId = observerTarget.TargetValue;
                    Player prefixMatch = null;
                    for (int i = 0; i < worldPlayers.Count; i++)
                    {
                        var p = worldPlayers[i];
                        if (p == null || p.IsObserver || string.IsNullOrEmpty(p.PlayerID))
                            continue;

                        if (string.Equals(p.PlayerID, targetId, StringComparison.OrdinalIgnoreCase))
                        {
                            followPlayer = p;
                            break;
                        }
                        if (prefixMatch == null && p.PlayerID.StartsWith(targetId, StringComparison.OrdinalIgnoreCase))
                            prefixMatch = p;
                    }
                    followPlayer ??= prefixMatch;
                    followFleet = followPlayer?.Fleet;
                    break;
                }

                case ObserverMode.PlayerName:
                {
                    string targetName = observerTarget.TargetValue;
                    Player exactFallback = null;
                    Player prefixAlive = null;
                    Player prefixFallback = null;
                    for (int i = 0; i < worldPlayers.Count; i++)
                    {
                        var p = worldPlayers[i];
                        if (p == null || p.IsObserver || string.IsNullOrEmpty(p.Name))
                            continue;

                        if (string.Equals(p.Name, targetName, StringComparison.OrdinalIgnoreCase))
                        {
                            if (p.IsAlive)
                            {
                                followPlayer = p;
                                break;
                            }
                            exactFallback ??= p;
                        }
                        else if (p.Name.StartsWith(targetName, StringComparison.OrdinalIgnoreCase))
                        {
                            if (p.IsAlive)
                                prefixAlive ??= p;
                            else
                                prefixFallback ??= p;
                        }
                    }
                    followPlayer ??= exactFallback ?? prefixAlive ?? prefixFallback;
                    followFleet = followPlayer?.Fleet;
                    break;
                }

                case ObserverMode.FleetId:
                {
                    uint fleetId = observerTarget.TargetFleetId;
                    for (int i = 0; i < worldPlayers.Count; i++)
                    {
                        var p = worldPlayers[i];
                        if (p != null && !p.IsObserver && p.Fleet != null && p.Fleet.ID == fleetId)
                        {
                            followPlayer = p;
                            followFleet = p.Fleet;
                            break;
                        }
                    }
                    // Stay locked on previously matched player at their death spot unless they respawned under a new fleet
                    Player previousObserved;
                    uint previousFleetId;
                    lock (_observerStateLock)
                    {
                        previousObserved = _observedPlayer;
                        previousFleetId = _observedFleetId;
                    }
                    if (followPlayer == null
                        && previousObserved != null
                        && previousFleetId == fleetId
                        && !previousObserved.IsAlive
                        && !previousObserved.IsDestroyed
                        && !previousObserved.PendingDestruction)
                    {
                        followPlayer = previousObserved;
                        if (followPlayer.Fleet != null && followPlayer.Fleet.ID == fleetId)
                            followFleet = followPlayer.Fleet;
                    }
                    break;
                }

                case ObserverMode.Leader:
                {
                    Player best = FindBestAlivePlayer(worldPlayers);
                    if (_leaderFleet != null && _leaderFleet.Exists && _leaderFleet.Owner != null && _leaderFleet.Owner.IsAlive)
                    {
                        if (best != null
                            && best.Fleet != _leaderFleet
                            && best.Score > _leaderFleet.Owner.Score
                            && world.Time >= _leaderSwitchedAt + 3000)
                        {
                            _leaderFleet = best.Fleet;
                            _leaderSwitchedAt = world.Time;
                        }
                    }
                    else
                    {
                        _leaderFleet = best?.Fleet;
                        _leaderSwitchedAt = world.Time;
                    }

                    followFleet = _leaderFleet;
                    followPlayer = _leaderFleet?.Owner;
                    break;
                }

                case ObserverMode.Auto:
                {
                    if (SpectatingFleet != null && SpectatingFleet.Exists)
                    {
                        followFleet = SpectatingFleet;
                        followPlayer = SpectatingFleet.Owner;
                    }
                    else
                    {
                        followPlayer = FindBestAlivePlayer(worldPlayers);
                        followFleet = followPlayer?.Fleet;
                        SpectatingFleet = followFleet;
                    }
                    break;
                }

                case ObserverMode.Point:
                {
                    _lastObservedPosition = observerTarget.Point;
                    followBody = SetFollowBodyScratch(world.Time, observerTarget.Point, Vector2.Zero);
                    break;
                }
            }

            uint resolvedFleetId = observerTarget.Mode == ObserverMode.FleetId
                ? observerTarget.TargetFleetId
                : (followFleet?.ID ?? 0);
            UpdateObservedPlayer(followPlayer, observerTarget.MirrorPov, resolvedFleetId);

            if (followFleet != null)
            {
                var center = FleetMath.FleetCenterNaive(followFleet.Ships);
                _lastObservedPosition = center;
                followBody = SetFollowBodyScratch(world.Time, center, followFleet.FleetMomentum);
            }
            else if (followBody == null)
            {
                if (observerTarget.Mode == ObserverMode.PlayerId
                    || observerTarget.Mode == ObserverMode.PlayerName
                    || observerTarget.Mode == ObserverMode.FleetId)
                {
                    Vector2 holdPos = followPlayer?.DeathPosition ?? _lastObservedPosition;
                    _lastObservedPosition = holdPos;
                    followBody = SetFollowBodyScratch(world.Time, holdPos, Vector2.Zero);
                }
            }
        }

        private Body SetFollowBodyScratch(uint definitionTime, Vector2 position, Vector2 momentum)
        {
            _followBodyScratch.DefinitionTime = definitionTime;
            _followBodyScratch.OriginalPosition = position;
            _followBodyScratch.Position = position;
            _followBodyScratch.Momentum = momentum;
            _followBodyScratch.OriginalAngle = 0f;
            return _followBodyScratch;
        }

        public async Task StepAsync(CancellationToken cancellationToken)
        {
            try
            {
                if (player != null)
                {
                    ObserverTarget activeObserverTarget;
                    lock (_observerStateLock)
                    {
                        activeObserverTarget = IsObserver ? _observerTarget : null;
                    }

                    Player observedPlayer = null;
                    Fleet followFleet = null;
                    Body followBody = null;
                    bool mirrorPov = false;
                    bool viewIsAlive = false;
                    byte viewCooldownBoost = 0;
                    byte viewCooldownShoot = 0;
                    int spectatorCount = 0;

                    bool hasFollowBody = false;
                    uint camDefTime = 0;
                    Vector2 camOrigPos = Vector2.Zero;
                    Vector2 camMom = Vector2.Zero;
                    float camOrigAngle = 0f;
                    uint followFleetId = 0;
                    string followFleetCustomData = null;
                    uint snapshotTime = 0;
                    ushort snapshotWorldSize = 0;
                    uint snapshotPlayerCount = 0;
                    int snapshotHookHash = 0;
                    Hook snapshotHook = null;
                    SerializedLeaderboard lbSnapshot = null;

                    var builder = _viewBuilder;
                    bool hookChanged = false;

                    world.EnterReadLock();
                    try
                    {
                        var worldPlayers = Player.GetWorldPlayers(world);
                        spectatorCount = world.SpectatorCount;

                        if (activeObserverTarget != null && activeObserverTarget.Mode != ObserverMode.None)
                        {
                            ResolveObserverView(activeObserverTarget, worldPlayers, out observedPlayer, out followFleet, out followBody);
                        }
                        // 1. If player has an alive fleet, follow their fleet
                        else if (player?.Fleet != null)
                        {
                            followFleet = player.Fleet;
                        }
                        // 2. If player is actively spectating, follow spectated fleet or find an alive player
                        else if (IsSpectating)
                        {
                            if (SpectatingFleet != null && SpectatingFleet.Exists)
                                followFleet = SpectatingFleet;

                            if (followFleet == null)
                            {
                                var bestPlayer = FindBestAlivePlayer(worldPlayers);
                                followFleet = bestPlayer?.Fleet;
                                SpectatingFleet = followFleet;
                            }
                        }

                        // if we're watching a fleet, watch the center of their fleet
                        if (followBody == null && followFleet != null)
                        {
                            var center = FleetMath.FleetCenterNaive(followFleet.Ships);
                            followBody = SetFollowBodyScratch(world.Time, center, followFleet.FleetMomentum);
                        }

                        // if no fleet is being followed:
                        if (followBody == null)
                        {
                            if (!IsSpectating)
                            {
                                // When dead (or not yet spawned) and not spectating, stay at death location
                                var deathPos = player?.DeathPosition ?? Vector2.Zero;
                                followBody = SetFollowBodyScratch(world.Time, deathPos, Vector2.Zero);
                            }
                            else
                            {
                                // Spectating fallback when no players are alive in the world
                                Ship firstShip = null;
                                for (int i = 0; i < world.Bodies.Count; i++)
                                {
                                    if (world.Bodies[i] is Ship s)
                                    {
                                        firstShip = s;
                                        break;
                                    }
                                }

                                followBody = firstShip
                                    ?? (world.Bodies.Count > 0 ? world.Bodies[0] : null)
                                    ?? SetFollowBodyScratch(world.Time, Vector2.Zero, Vector2.Zero);
                            }
                        }

                        mirrorPov = activeObserverTarget != null && activeObserverTarget.MirrorPov && observedPlayer != null;
                        viewIsAlive = mirrorPov ? observedPlayer.IsAlive : (player?.IsAlive ?? false);
                        viewCooldownBoost = mirrorPov
                            ? (byte)((observedPlayer.Fleet?.BoostCooldownStatus * 255) ?? 0)
                            : (byte)((player?.Fleet?.BoostCooldownStatus * 255) ?? 0);
                        viewCooldownShoot = mirrorPov
                            ? (byte)((observedPlayer.Fleet?.ShootCooldownStatus * 255) ?? 0)
                            : (byte)((player?.Fleet?.ShootCooldownStatus * 255) ?? 0);

                        snapshotTime = world.Time;
                        snapshotHook = world.Hook;
                        snapshotWorldSize = (ushort)snapshotHook.WorldSize;
                        snapshotPlayerCount = (uint)world.AdvertisedPlayerCount;
                        snapshotHookHash = snapshotHook.GetHashCode();
                        lbSnapshot = world.LeaderboardSnapshot;
                        followFleetId = followFleet?.ID ?? 0;
                        followFleetCustomData = followFleet?.CustomData;

                        if (followBody != null)
                        {
                            hasFollowBody = true;
                            camDefTime = followBody.DefinitionTime;
                            camOrigPos = followBody.OriginalPosition;
                            camMom = followBody.Momentum;
                            camOrigAngle = followBody.OriginalAngle;

                            var size = activeObserverTarget?.ViewportRadius ?? ObserverTarget.DefaultViewportRadius;
                            var viewportHeight = size * 2;
                            var viewportWidth = size * 2;

                            var playerViewport = new Envelope(
                                followBody.Position.X - viewportWidth / 2,
                                followBody.Position.Y - viewportHeight / 2,
                                followBody.Position.X + viewportWidth / 2,
                                followBody.Position.Y + viewportHeight / 2
                            );

                            var dynamicBodies = world.SearchDynamic(in playerViewport);
                            var staticBodies = world.SearchStatic(in playerViewport);
                            float stepTimeMs = snapshotHook.StepTime > 0 ? snapshotHook.StepTime : 40f;

                            BodyCache.Update(
                                dynamicBodies,
                                staticBodies,
                                snapshotTime,
                                followBody.Position,
                                followFleetId,
                                stepTimeMs
                            );

                            builder.Clear();

                            var updates = BodyCache.BodiesByError();
                            int maxUpdates = Math.Min(updates.Count, (int)this.Bandwidth);
                            if (!IsObserver && this.Bandwidth >= MaxPlayerBandwidth)
                            {
                                int onScreenLimit = Math.Min(updates.Count, MaxOnScreenBurstUpdates);
                                while (maxUpdates < onScreenLimit && updates[maxUpdates].Priority >= BodyCache.PriorityStaleOffScreen)
                                    maxUpdates++;
                            }
                            var updatedGroups = BodyCache.GroupsByError();

                            _groupOffsetsScratch.Clear();
                            for (int i = 0; i < updatedGroups.Count; i++)
                            {
                                var serverGroup = updatedGroups[i].GroupUpdated;

                                var caption = builder.CreateString(serverGroup.Caption ?? " ");
                                var color = builder.CreateString(serverGroup.Color ?? "");
                                var customData = builder.CreateString(serverGroup.CustomData ?? "");

                                _groupOffsetsScratch.Add(NetGroup.CreateNetGroup(builder,
                                    group: serverGroup.ID,
                                    type: (byte)serverGroup.GroupType,
                                    captionOffset: caption,
                                    zindex: serverGroup.ZIndex,
                                    owner: serverGroup.OwnerID,
                                    colorOffset: color,
                                    customDataOffset: customData
                                ));
                            }

                            NetWorldView.StartGroupsVector(builder, _groupOffsetsScratch.Count);
                            for (int i = _groupOffsetsScratch.Count - 1; i >= 0; i--)
                                builder.AddOffset(_groupOffsetsScratch[i].Value);
                            var groupsVector = builder.EndVector();

                            for (int i = 0; i < updatedGroups.Count; i++)
                            {
                                var entry = updatedGroups[i];
                                if (entry.GroupClient == null)
                                    entry.GroupClient = new Game.Engine.Core.Group();
                                entry.GroupClient.UpdateFrom(entry.GroupUpdated);
                                entry.HasClient = true;
                            }

                            var staleGroupIds = BodyCache.CollectStaleGroupIds();
                            NetWorldView.StartGroupDeletesVector(builder, staleGroupIds.Count);
                            for (int i = staleGroupIds.Count - 1; i >= 0; i--)
                                builder.AddUint(staleGroupIds[i]);
                            var groupDeletesVector = builder.EndVector();

                            NetWorldView.StartUpdatesVector(builder, maxUpdates);
                            for (int i = 0; i < maxUpdates; i++)
                            {
                                var serverBody = updates[i].BodyUpdated;

                                NetBody.CreateNetBody(builder,
                                    Id: serverBody.ID,
                                    DefinitionTime: serverBody.DefinitionTime,
                                    originalPosition_X: serverBody.OriginalPosition.X,
                                    originalPosition_Y: serverBody.OriginalPosition.Y,
                                    velocity_X: serverBody.Momentum.X,
                                    velocity_Y: serverBody.Momentum.Y,
                                    OriginalAngle: serverBody.OriginalAngle,
                                    AngularVelocity: serverBody.AngularVelocity,
                                    Size: (byte)(serverBody.Size / 5),
                                    Sprite: (ushort)serverBody.Sprite,
                                    Mode: serverBody.Mode,
                                    Group: serverBody.Group?.ID ?? 0);
                            }

                            var updatesVector = builder.EndVector();

                            for (int i = 0; i < maxUpdates; i++)
                            {
                                var entry = updates[i];
                                if (entry.BodyClient == null)
                                    entry.BodyClient = new Body();
                                entry.BodyClient.UpdateFrom(entry.BodyUpdated);
                                entry.HasClient = true;
                            }

                            var staleBodyIds = BodyCache.CollectStaleBodyIds();
                            NetWorldView.StartDeletesVector(builder, staleBodyIds.Count);
                            for (int i = staleBodyIds.Count - 1; i >= 0; i--)
                                builder.AddUint(staleBodyIds[i]);
                            var deletesVector = builder.EndVector();

                            List<PlayerMessage> messages;
                            if (mirrorPov)
                            {
                                _mirroredMessageScratch.Clear();
                                while (_mirroredMessages.TryDequeue(out var mirroredMsg))
                                    _mirroredMessageScratch.Add(mirroredMsg);
                                messages = _mirroredMessageScratch.Count > 0 ? _mirroredMessageScratch : null;
                            }
                            else if (IsObserver)
                            {
                                messages = null;
                            }
                            else
                            {
                                messages = player.GetMessages();
                            }

                            VectorOffset announcementsVector = new VectorOffset();
                            if (messages != null && messages.Count > 0)
                            {
                                _announcementOffsetsScratch.Clear();
                                for (int i = 0; i < messages.Count; i++)
                                {
                                    var e = messages[i];
                                    var stringType = builder.CreateString(e.Type ?? "");
                                    var stringMessage = builder.CreateString(e.Message ?? "");
                                    var stringExtraData = e.ExtraData != null
                                        ? builder.CreateString(JsonConvert.SerializeObject(e.ExtraData))
                                        : new StringOffset();

                                    NetAnnouncement.StartNetAnnouncement(builder);
                                    NetAnnouncement.AddType(builder, stringType);
                                    NetAnnouncement.AddText(builder, stringMessage);
                                    if (e.ExtraData != null)
                                        NetAnnouncement.AddExtraData(builder, stringExtraData);
                                    NetAnnouncement.AddPointsDelta(builder, e.PointsDelta);

                                    _announcementOffsetsScratch.Add(NetAnnouncement.EndNetAnnouncement(builder));
                                }

                                NetWorldView.StartAnnouncementsVector(builder, _announcementOffsetsScratch.Count);
                                for (int i = _announcementOffsetsScratch.Count - 1; i >= 0; i--)
                                    builder.AddOffset(_announcementOffsetsScratch[i].Value);
                                announcementsVector = builder.EndVector();
                            }

                            StringOffset customOffset = new StringOffset();
                            if (followFleetCustomData != null && followFleetCustomData != CustomData)
                                customOffset = builder.CreateString(followFleetCustomData);

                            NetWorldView.StartNetWorldView(builder);

                            // define camera
                            var cameraBody = NetBody.CreateNetBody(
                                builder,
                                Id: 0,
                                DefinitionTime: camDefTime,
                                originalPosition_X: camOrigPos.X,
                                originalPosition_Y: camOrigPos.Y,
                                velocity_X: camMom.X,
                                velocity_Y: camMom.Y,
                                OriginalAngle: camOrigAngle,
                                AngularVelocity: 0,
                                Size: 0,
                                Sprite: 0,
                                Mode: 0,
                                Group: 0
                            );

                            NetWorldView.AddCamera(builder, cameraBody);
                            NetWorldView.AddIsAlive(builder, viewIsAlive);
                            NetWorldView.AddTime(builder, snapshotTime);

                            NetWorldView.AddUpdates(builder, updatesVector);
                            NetWorldView.AddDeletes(builder, deletesVector);

                            NetWorldView.AddGroups(builder, groupsVector);
                            NetWorldView.AddGroupDeletes(builder, groupDeletesVector);
                            if (messages != null && messages.Count > 0)
                                NetWorldView.AddAnnouncements(builder, announcementsVector);

                            if (followFleetCustomData != null && followFleetCustomData != CustomData)
                                NetWorldView.AddCustomData(builder, customOffset);
                            CustomData = followFleetCustomData;

                            NetWorldView.AddPlayerCount(builder, snapshotPlayerCount);
                            NetWorldView.AddSpectatorCount(builder, (uint)spectatorCount);

                            NetWorldView.AddCooldownBoost(builder, viewCooldownBoost);
                            NetWorldView.AddCooldownShoot(builder, viewCooldownShoot);
                            NetWorldView.AddWorldSize(builder, snapshotWorldSize);
                            NetWorldView.AddFleetID(builder, followFleetId);

                            var worldView = NetWorldView.EndNetWorldView(builder);

                            hookChanged = HookHash != snapshotHookHash;
                            HookHash = snapshotHookHash;

                            var q = NetQuantum.CreateNetQuantum(builder, AllMessages.NetWorldView, worldView.Value);
                            builder.Finish(q.Value);
                        }
                    }
                    finally
                    {
                        world.ExitReadLock();
                    }

                    if (hasFollowBody)
                    {
                        if (hookChanged)
                        {
                            this.Events.Enqueue(new BroadcastEvent
                            {
                                EventType = "hook",
                                Data = JsonConvert.SerializeObject(snapshotHook)
                            });
                        }

                        await this.SendAsync(builder.DataBuffer, cancellationToken);
                    }

                    if (lbSnapshot != null && LeaderboardTime != lbSnapshot.Time)
                    {
                        LeaderboardTime = lbSnapshot.Time;
                        await this.SendBytesAsync(new ArraySegment<byte>(lbSnapshot.Payload), cancellationToken);
                    }

                    while (Events.Count > 0)
                    {
                        var e = Events.Dequeue();
                        builder.Clear();

                        var eventType = builder.CreateString(e.EventType);
                        var eventData = builder.CreateString(e.Data);
                        NetEvent.StartNetEvent(builder);
                        NetEvent.AddType(builder, eventType);
                        NetEvent.AddData(builder, eventData);
                        var eventOffset = NetEvent.EndNetEvent(builder);

                        builder.Finish(NetQuantum.CreateNetQuantum(builder, AllMessages.NetEvent, eventOffset.Value).Value);
                        await this.SendAsync(builder.DataBuffer, cancellationToken);
                    }
                }
            }
            catch (WebSocketException)
            {
                throw;
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception e)
            {
                Logger?.LogError(e, "Error during StepAsync");
                throw;
            }
        }

        private Task SendAsync(ByteBuffer message, CancellationToken cancellationToken)
        {
            if (disposedValue) return Task.CompletedTask;
            var buffer = message.ToArraySegment(message.Position, message.Length - message.Position);
            return SendBytesAsync(buffer, cancellationToken);
        }

        private async Task SendBytesAsync(ArraySegment<byte> buffer, CancellationToken cancellationToken)
        {
            if (disposedValue) return;

            try
            {
                await WebsocketSendingSemaphore.WaitAsync(cancellationToken);
                try
                {
                    await Socket.SendAsync(
                        buffer,
                        WebSocketMessageType.Binary,
                        endOfMessage: true,
                        cancellationToken: cancellationToken);
                }
                finally
                {
                    WebsocketSendingSemaphore.Release();
                }
            }
            catch (ObjectDisposedException) { }
            catch (OperationCanceledException) { }
        }

        private async Task SendPingAsync()
        {
            _pingBuilder.Clear();
            var pong = NetPing.CreateNetPing(_pingBuilder, world.Time);
            var q = NetQuantum.CreateNetQuantum(_pingBuilder, AllMessages.NetPing, pong.Value);
            _pingBuilder.Finish(q.Value);

            await SendAsync(_pingBuilder.DataBuffer, default);
        }

        private async Task HandlePingAsync(NetPing ping)
        {
            this.Backgrounded = ping.Backgrounded;
            this.ClientFPS = ping.Fps;
            this.ClientVPS = ping.Vps;
            this.ClientUPS = ping.Ups;
            this.ClientCS = ping.Cs;
            uint maxBandwidth = IsObserver ? MaxObserverBandwidth : MaxPlayerBandwidth;
            this.Bandwidth = Math.Min(ping.BandwidthThrottle, maxBandwidth);
            this.Latency = ping.Latency;

            if (player != null)
                player.Backgrounded = this.Backgrounded;

            await SendPingAsync();
        }

        private async Task HandleIncomingMessage(NetQuantum quantum)
        {
            switch (quantum.MessageType)
            {
                case AllMessages.NetPing:
                    var ping = quantum.Message<NetPing>().Value;
                    await HandlePingAsync(ping);
                    break;

                case AllMessages.NetSpawn:
                    if (IsObserver)
                        break;
                    var spawn = quantum.Message<NetSpawn>().Value;
                    var color = "red";

                    Sprites shipSprite = Sprites.ship_red;

                    IsSpectating = false;
                    SpectatingFleet = null;

                    player.Connection = this;
                    Logger.LogInformation($"Spawn: Name:\"{spawn.Name}\" Ship: {spawn.Ship} Score: {player.Score} Roles: {player.Roles}");

                    switch (spawn.Ship)
                    {
                        case "ship0":
                            shipSprite = Sprites.ship0;
                            color = "green";
                            break;
                        case "ship_secret":
                            if (player?.Roles?.Contains("Player") ?? false)
                            {
                                shipSprite = Sprites.ship_secret;
                                color = "yellow";
                            }
                            else
                            {
                                shipSprite = Sprites.ship_yellow;
                                color = "yellow";
                            }
                            break;
                        /*
                        shipSprite = Sprites.ship_secret;
                        color = "yellow";
                        break;
                        */
                        case "ship_zed":
                            if (player?.Roles?.Contains("Old Guard") ?? false)
                            {
                                shipSprite = Sprites.ship_zed;
                                color = "red";
                            }
                            else
                            {
                                shipSprite = Sprites.ship_red;
                                color = "red";
                            }
                            break;
                        /*
                        shipSprite = Sprites.ship_zed;
                        color = "red";
                        break;
                        */
                        case "ship_green":
                            shipSprite = Sprites.ship_green;
                            color = "green";
                            break;
                        case "ship_orange":
                            shipSprite = Sprites.ship_orange;
                            color = "orange";
                            break;
                        case "ship_pink":
                            shipSprite = Sprites.ship_pink;
                            color = "pink";
                            break;
                        case "ship_red":
                            shipSprite = Sprites.ship_red;
                            color = "red";
                            break;
                        case "ship_cyan":
                            shipSprite = Sprites.ship_cyan;
                            color = "cyan";
                            break;
                        case "ship_blue":
                            shipSprite = Sprites.ship_blue;
                            color = "blue";
                            break;
                        case "ship_yellow":
                            shipSprite = Sprites.ship_yellow;
                            color = "yellow";
                            break;
                    }

                    player.Spawn(spawn.Name, shipSprite, color, spawn.Token);

                    break;
                case AllMessages.NetControlInput:
                    var input = quantum.Message<NetControlInput>().Value;

                    if (IsObserver)
                    {
                        if (ObserverTarget.TryParse(input.SpectateControl, out var observerTarget))
                        {
                            lock (_observerStateLock)
                            {
                                _observerTarget = observerTarget;
                            }
                            IsSpectating = true;
                        }
                        else if (!string.IsNullOrEmpty(input.SpectateControl))
                        {
                            lock (_observerStateLock)
                            {
                                _observerTarget = null;
                            }
                            DetachObservedPlayer();
                        }
                        break;
                    }

                    player?.SetControl(
                        new Vector2(input.X, input.Y),
                        input.Boost,
                        input.Shoot,
                        input.CustomData);

                    if (input.SpectateControl == "action:next")
                    {
                        var next =
                            Player.GetWorldPlayers(world)
                                .Where(p => p.IsAlive)
                                .Where(p => p?.Fleet?.ID > (SpectatingFleet?.ID ?? 0))
                                .OrderBy(p => p?.Fleet?.ID)
                                .FirstOrDefault()?.Fleet;

                        if (next == null)
                            next = Player.GetWorldPlayers(world)
                                .Where(p => p.IsAlive)
                                .OrderBy(p => p?.Fleet?.ID)
                                .FirstOrDefault()?.Fleet;

                        SpectatingFleet = next;
                        IsSpectating = true;
                    }
                    else if (input.SpectateControl?.StartsWith("action:fleet:") ?? false)
                    {
                        var match = Regex.Match(input.SpectateControl, @"\d*$");
                        var fleetID = int.Parse(match.Value);

                        var next =
                            Player.GetWorldPlayers(world)
                                .Where(p => p.IsAlive)
                                .Where(p => p?.Fleet?.ID == fleetID)
                                .FirstOrDefault()?.Fleet;

                        SpectatingFleet = next;
                        IsSpectating = true;
                    }
                    else if (input.SpectateControl == "spectating")
                        IsSpectating = true;
                    else
                        IsSpectating = false;

                    break;

                case AllMessages.NetExit:
                    if (!IsObserver)
                        player?.Exit();
                    break;

                case AllMessages.NetAuthenticate:
                    var auth = quantum.Message<NetAuthenticate>().Value;
                    if (player != null)
                    {
                        player.Token = auth.Token;
                        player.AuthenticationStarted = false;
                    }
                    break;
            }
        }

        public async Task ConnectAsync(HttpContext httpContext, WebSocket socket, CancellationToken cancellationToken = default(CancellationToken))
        {
            Socket = socket;

            var worldRequest = httpContext.Request.Query["world"].FirstOrDefault();
            var observerParam = httpContext.Request.Query["observer"].FirstOrDefault();
            IsObserver = observerParam == "1" || string.Equals(observerParam, "true", StringComparison.OrdinalIgnoreCase);

            bool isExplicitPrivateRequest = !string.IsNullOrWhiteSpace(worldRequest)
                && (worldRequest.StartsWith("private:", StringComparison.OrdinalIgnoreCase)
                    || worldRequest.StartsWith("p:", StringComparison.OrdinalIgnoreCase));

            if (isExplicitPrivateRequest)
            {
                world = Worlds.FindExact(worldRequest);
                if (world == null)
                {
                    this.Logger.LogInformation($"Rejected connection to missing/expired private world '{worldRequest}'");
                    if (Socket.State == WebSocketState.Open)
                    {
                        try
                        {
                            await Socket.CloseOutputAsync(
                                WebSocketCloseStatus.PolicyViolation,
                                "Private arena not found or expired",
                                CancellationToken.None);
                        }
                        catch (Exception ex)
                        {
                            this.Logger.LogDebug(ex, "Non-critical error closing socket for expired private world.");
                        }
                    }
                    return;
                }
            }
            else
            {
                world = Worlds.Find(worldRequest);
            }

            this.Logger.LogInformation($"New Connection: '{worldRequest}' resolved to world '{world?.Hook?.Name}' (WorldKey: '{world?.WorldKey}', ArenaID: '{world?.ArenaID}', Observer: {IsObserver})");

            var builder = new FlatBufferBuilder(1);
            await SendPingAsync();

            ConnectionHeartbeat.Register(world, this);

            using var connectionCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, world.ShutdownToken);
            var connectionToken = connectionCts.Token;

            try
            {
                world.EnterWriteLock();
                try
                {
                    player = new Player
                    {
                        IP = httpContext.Connection.RemoteIpAddress.ToString(),
                        Connection = this,
                        IsObserver = IsObserver
                    };
                    player.Init(world);
                }
                finally
                {
                    world.ExitWriteLock();
                }

                var updateTask = StartSynchronizing(connectionToken);
                var readTask = StartReadAsync(this.HandleIncomingMessage, connectionToken);

                await Task.WhenAny(updateTask, readTask);
                connectionCts.Cancel();

                if (world.ShutdownToken.IsCancellationRequested && Socket.State == WebSocketState.Open)
                {
                    try
                    {
                        await Socket.CloseOutputAsync(
                            WebSocketCloseStatus.NormalClosure,
                            "Private arena closed",
                            CancellationToken.None);
                    }
                    catch (Exception ex)
                    {
                        this.Logger.LogDebug(ex, "Non-critical error closing socket on private world shutdown.");
                    }
                }
            }
            finally
            {
                connectionCts.Cancel();
                ConnectionHeartbeat.Unregister(world, this);
                ShutdownObserver();

                if (player != null)
                {
                    player.PendingDestruction = true;
                    player.Connection = null;
                }
            }
        }

        private async Task<bool> StartReadAsync(Func<NetQuantum, Task> onReceive, CancellationToken cancellationToken = default(CancellationToken))
        {
            MemoryStream multiFrameStream = null;
            try
            {
                var buffer = new byte[1024 * 4];
                var bufferSegment = new ArraySegment<byte>(buffer);
                var singleFrameBuf = new ByteBuffer(buffer);
                const int maxlength = 1024 * 1024 * 1;

                while (Socket.State == WebSocketState.Open)
                {
                    var result = await Socket.ReceiveAsync(bufferSegment, cancellationToken);

                    if (result.MessageType == WebSocketMessageType.Close)
                    {
                        await Socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "Normal closure", cancellationToken);
                        break;
                    }

                    if (result.CloseStatus.HasValue)
                        break;

                    if (result.EndOfMessage)
                    {
                        singleFrameBuf.Reset();
                        var quantum = NetQuantum.GetRootAsNetQuantum(singleFrameBuf);
                        await onReceive(quantum);
                    }
                    else
                    {
                        multiFrameStream ??= new MemoryStream();
                        multiFrameStream.SetLength(0);
                        multiFrameStream.Write(buffer, 0, result.Count);

                        while (!result.EndOfMessage && !Socket.CloseStatus.HasValue && multiFrameStream.Length < maxlength)
                        {
                            result = await Socket.ReceiveAsync(bufferSegment, cancellationToken);
                            if (result.MessageType == WebSocketMessageType.Close)
                            {
                                await Socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "Normal closure", cancellationToken);
                                return true;
                            }
                            multiFrameStream.Write(buffer, 0, result.Count);
                        }

                        if (!result.CloseStatus.HasValue && result.EndOfMessage)
                        {
                            var dataBuffer = new ByteBuffer(multiFrameStream.GetBuffer());
                            var quantum = NetQuantum.GetRootAsNetQuantum(dataBuffer);
                            await onReceive(quantum);
                        }
                    }
                }

                return true;
            }
            catch (WebSocketException)
            {
                return false;
            }
            catch (OperationCanceledException)
            {
                return false;
            }
            catch (Exception e) when (e is IOException or System.Net.Sockets.SocketException)
            {
                return false;
            }
            catch (Exception e)
            {
                Logger?.LogError(e, "Unexpected error reading from WebSocket");
                return false;
            }
            finally
            {
                multiFrameStream?.Dispose();
            }
        }

        private void Close()
        {
            try
            {
                Socket.Abort();
            }
            catch (Exception) { }
        }

        #region IDisposable Support
        private bool disposedValue = false; // To detect redundant calls

        protected virtual void Dispose(bool disposing)
        {
            if (!disposedValue)
            {
                ShutdownObserver();
                if (disposing)
                {
                    if (Socket != null)
                    {
                        Socket.Dispose();
                    }
                    if (WebsocketSendingSemaphore != null)
                    {
                        WebsocketSendingSemaphore.Dispose();
                    }
                }
                disposedValue = true;
            }
        }
        void IDisposable.Dispose()
        {
            Dispose(true);
        }
        #endregion
    }
}