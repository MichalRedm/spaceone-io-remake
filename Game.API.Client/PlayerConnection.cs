namespace Game.API.Client
{
    using Game.API.Common;
    using Game.API.Common.Models;
    using Game.Engine.Networking.FlatBuffers;
    using Google.FlatBuffers;
    using Newtonsoft.Json;
    using System;
    using System.Collections.Generic;
    using System.IO;
    using System.Net.WebSockets;
    using System.Numerics;
    using System.Threading;
    using System.Threading.Tasks;

    public class PlayerConnection : IDisposable
    {
        public APIClient APIClient { get; private set; }
        public string WorldKey { get; private set; }
        public long GameTime { get; private set; }
        public ushort WorldSize { get; private set; }

        private readonly Timer PingTimer;
        private ClientWebSocket Socket = null;
        private const int PING_TIMER_MS = 1000;
        private readonly SemaphoreSlim WebsocketSendingSemaphore = new SemaphoreSlim(1, 1);
        private readonly FlatBufferBuilder _controlBuilder = new FlatBufferBuilder(256);
        private readonly FlatBufferBuilder _pingBuilder = new FlatBufferBuilder(64);
        private readonly Leaderboard _leaderboardBufferA = new Leaderboard { ArenaRecord = new Leaderboard.Entry(), Entries = new List<Leaderboard.Entry>(128) };
        private readonly Leaderboard _leaderboardBufferB = new Leaderboard { ArenaRecord = new Leaderboard.Entry(), Entries = new List<Leaderboard.Entry>(128) };
        private bool _useLeaderboardA = true;
        private readonly List<Leaderboard.Entry> _entryPoolA = new List<Leaderboard.Entry>(128);
        private readonly List<Leaderboard.Entry> _entryPoolB = new List<Leaderboard.Entry>(128);

        public bool ControlIsBoosting { get; set; }
        public bool ControlIsShooting { get; set; }
        public float CooldownBoost { get; set; }
        public float CooldownShoot { get; set; }

        public string CustomData { get; set; }

        public Vector2 ControlAimTarget { get; set; }

        public bool IsAlive { get; private set; } = false;

        public int SimulateReceiveLatency = 0;

        private readonly BodyCache Cache = new BodyCache();

        public Vector2 Position { get; set; } = Vector2.Zero;

        public Func<Task> OnLeaderboard { get; set; } = null;
        public Func<Task> OnView { get; set; } = null;
        public Func<Task> OnConnected { get; set; } = null;

        public bool IsConnected { get; private set; } = false;

        public uint FleetID { get; set; } = 0;

        public Leaderboard Leaderboard { get; private set; } = null;

        public Hook Hook { get; set; }

        public Queue<Announcement> Announcements = new Queue<Announcement>();

        public PlayerConnection(string server, string worldName = null)
            : this(new APIClient(new Uri(server)), worldName)
        { }

        public PlayerConnection(APIClient apiClient, string worldName = null)
        {
            WorldKey = worldName;
            APIClient = apiClient;
            PingTimer = new Timer(this.PingEntry, null, 1000, PING_TIMER_MS);
        }

        private void PingEntry(object state)
        {
            _ = Task.Run(async () =>
            {
                try
                {
                    if (this.Socket != null && this.Socket.State == WebSocketState.Open)
                        await this.SendPingAsync();
                }
                catch (Exception)
                { }
            });
        }

        private Task HandleNetPing(NetPing netPing)
        {
            return Task.FromResult(true);
        }

        private Task HandleNetEvent(NetEvent netEvent)
        {

            switch (netEvent.Type)
            {
                case "hook":
                    this.Hook = JsonConvert.DeserializeObject<Hook>(netEvent.Data);
                    break;
            }
            return Task.FromResult(true);
        }

        public IEnumerable<Body> Bodies
        {
            get
            {
                return Cache.Bodies;
            }
        }

        private async Task SendPingAsync()
        {
            await WebsocketSendingSemaphore.WaitAsync();
            try
            {
                _pingBuilder.Clear();
                var ping = NetPing.CreateNetPing(_pingBuilder, bandwidthThrottle: 100);
                var q = NetQuantum.CreateNetQuantum(_pingBuilder, AllMessages.NetPing, ping.Value);
                _pingBuilder.Finish(q.Value);

                var buf = _pingBuilder.DataBuffer;
                await Socket.SendAsync(
                    buf.ToArraySegment(buf.Position, buf.Length - buf.Position),
                    WebSocketMessageType.Binary,
                    endOfMessage: true,
                    cancellationToken: default);
            }
            finally
            {
                WebsocketSendingSemaphore.Release();
            }
        }

        public async Task SendControlInputAsync()
        {
            await WebsocketSendingSemaphore.WaitAsync();
            try
            {
                _controlBuilder.Clear();

                StringOffset customOffset = new StringOffset();

                if (CustomData != null)
                    customOffset = _controlBuilder.CreateString(CustomData);

                NetControlInput.StartNetControlInput(_controlBuilder);

                NetControlInput.AddAngle(_controlBuilder, 0);
                NetControlInput.AddBoost(_controlBuilder, ControlIsBoosting);
                NetControlInput.AddX(_controlBuilder, ControlAimTarget.X);
                NetControlInput.AddY(_controlBuilder, ControlAimTarget.Y);
                NetControlInput.AddShoot(_controlBuilder, ControlIsShooting);
                if (CustomData != null)
                    NetControlInput.AddCustomData(_controlBuilder, customOffset);

                var controlInput = NetControlInput.EndNetControlInput(_controlBuilder);

                var q = NetQuantum.CreateNetQuantum(_controlBuilder, AllMessages.NetControlInput, controlInput.Value);
                _controlBuilder.Finish(q.Value);

                var buf = _controlBuilder.DataBuffer;
                await Socket.SendAsync(
                    buf.ToArraySegment(buf.Position, buf.Length - buf.Position),
                    WebSocketMessageType.Binary,
                    endOfMessage: true,
                    cancellationToken: default);
            }
            finally
            {
                WebsocketSendingSemaphore.Release();
            }
        }

        private static void PopulateEntryFromNetEntry(Leaderboard.Entry target, NetLeaderboardEntry? entry)
        {
            if (!entry.HasValue)
                return;

            var e = entry.Value;
            target.Color = e.Color;
            target.FleetID = e.FleetID;
            target.ModeData = e.ModeData != null ? JsonConvert.DeserializeObject(e.ModeData) : null;
            target.Name = e.Name;
            var pos = e.Position;
            target.Position = pos.HasValue ? new Vector2(pos.Value.X, pos.Value.Y) : Vector2.Zero;
            target.Score = e.Score;
            target.Token = e.Token ? bool.TrueString : bool.FalseString;
        }

        private async Task HandleNetLeaderboard(NetLeaderboard netLeaderboard)
        {
            var leaderboard = _useLeaderboardA ? _leaderboardBufferA : _leaderboardBufferB;
            var pool = _useLeaderboardA ? _entryPoolA : _entryPoolB;
            _useLeaderboardA = !_useLeaderboardA;

            var record = netLeaderboard.Record;
            if (record.HasValue)
            {
                leaderboard.ArenaRecord ??= new Leaderboard.Entry();
                PopulateEntryFromNetEntry(leaderboard.ArenaRecord, record);
            }
            else
            {
                leaderboard.ArenaRecord = null;
            }

            var entryCount = netLeaderboard.EntriesLength;
            leaderboard.Entries.Clear();
            while (pool.Count < entryCount)
                pool.Add(new Leaderboard.Entry());

            for (var i = 0; i < entryCount; i++)
            {
                var target = pool[i];
                PopulateEntryFromNetEntry(target, netLeaderboard.Entries(i));
                leaderboard.Entries.Add(target);
            }

            leaderboard.Type = netLeaderboard.Type;
            Leaderboard = leaderboard;

            if (OnLeaderboard != null)
                await OnLeaderboard();
        }

        private async Task HandleNetWorldView(NetWorldView netWorldView)
        {
            int deletesLen = netWorldView.DeletesLength;
            for (int i = 0; i < deletesLen; i++)
                Cache.RemoveBody(netWorldView.Deletes(i));

            int updatesLen = netWorldView.UpdatesLength;
            for (int i = 0; i < updatesLen; i++)
            {
                var netBodyNullable = netWorldView.Updates(i);
                if (netBodyNullable.HasValue)
                {
                    var netBody = netBodyNullable.Value;
                    var origPos = netBody.OriginalPosition;
                    var vel = netBody.Velocity;

                    Cache.UpsertBody(
                        netBody.Id,
                        netBody.DefinitionTime,
                        new Vector2(origPos.X, origPos.Y),
                        new Vector2(vel.X, vel.Y),
                        netBody.OriginalAngle,
                        netBody.AngularVelocity,
                        netBody.Size,
                        (Sprites)netBody.Sprite,
                        netBody.Group);
                }
            }

            int groupDeletesLen = netWorldView.GroupDeletesLength;
            for (int i = 0; i < groupDeletesLen; i++)
                Cache.RemoveGroup(netWorldView.GroupDeletes(i));

            int groupsLen = netWorldView.GroupsLength;
            for (int i = 0; i < groupsLen; i++)
            {
                var netGroupNullable = netWorldView.Groups(i);
                if (netGroupNullable.HasValue)
                {
                    var group = netGroupNullable.Value;
                    Cache.UpsertGroup(
                        group.Group,
                        group.Caption,
                        (GroupTypes)group.Type,
                        group.Zindex,
                        group.Owner,
                        group.Color,
                        group.CustomData);
                }
            }

            Cache.ProjectAll(netWorldView.Time);

            var cam = netWorldView.Camera;
            if (cam.HasValue)
            {
                var camPos = cam.Value.OriginalPosition;
                Position = new Vector2(camPos.X, camPos.Y);
            }

            IsAlive = netWorldView.IsAlive;
            FleetID = netWorldView.FleetID;
            GameTime = netWorldView.Time;
            WorldSize = netWorldView.WorldSize;
            CooldownBoost = netWorldView.CooldownBoost / 255f;
            CooldownShoot = netWorldView.CooldownShoot / 255f;

            if (netWorldView.AnnouncementsLength > 0)
            {
                for (var i = 0; i < netWorldView.AnnouncementsLength; i++)
                {
                    var announcement = netWorldView.Announcements(i);

                    Announcements.Enqueue(new Announcement
                    {
                        Type = announcement.Value.Type,
                        Text = announcement.Value.Text,
                        PointsDelta = announcement.Value.PointsDelta,
                        ExtraData = announcement.Value.ExtraData
                    });
                }
            }

            if (OnView != null)
                await OnView();
        }

        private Vector2 FromNetVectorVelocity(Vec2 vec2)
        {
            return new Vector2
            {
                X = vec2.X,
                Y = vec2.Y
            };
        }

        private Vector2 FromNetVector(Vec2 vec2)
        {
            return new Vector2
            {
                X = vec2.X,
                Y = vec2.Y
            };
        }

        public async Task SendExitAsync()
        {
            var builder = new FlatBufferBuilder(1);
            var exit = NetExit.CreateNetExit(builder);
            var q = NetQuantum.CreateNetQuantum(builder, AllMessages.NetExit, exit.Value);
            builder.Finish(q.Value);

            await SendAsync(builder.DataBuffer, default);
        }


        public async Task SpawnAsync(string name, string sprite, string color)
        {
            var builder = new FlatBufferBuilder(1);

            var stringName = builder.CreateString(name ?? string.Empty);
            var stringSprite = builder.CreateString(sprite ?? string.Empty);
            var stringColor = builder.CreateString(color ?? string.Empty);

            NetSpawn.StartNetSpawn(builder);
            NetSpawn.AddName(builder, stringName);
            NetSpawn.AddShip(builder, stringSprite);
            NetSpawn.AddColor(builder, stringColor);

            var spawn = NetSpawn.EndNetSpawn(builder);
            var q = NetQuantum.CreateNetQuantum(builder, AllMessages.NetSpawn, spawn.Value);
            builder.Finish(q.Value);

            await SendAsync(builder.DataBuffer, default(CancellationToken));
        }

        private async Task SendAsync(ByteBuffer byteBuffer, CancellationToken cancellationToken = default(CancellationToken))
        {
            var buffer = byteBuffer.ToArraySegment(byteBuffer.Position, byteBuffer.Length - byteBuffer.Position);
            await WebsocketSendingSemaphore.WaitAsync();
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

        public async Task ConnectAsync(CancellationToken cancellationToken = default(CancellationToken))
        {
            Socket = await APIClient.ConnectWebSocket(
                APIEndpoint.PlayerConnect(WorldKey), cancellationToken: cancellationToken
            );

            IsConnected = true;

            if (OnConnected != null)
                await OnConnected();
        }

        private async Task HandleIncomingMessage(NetQuantum netQuantum)
        {
            switch (netQuantum.MessageType)
            {
                case AllMessages.NetEvent:
                    await HandleNetEvent(netQuantum.Message<NetEvent>().Value);
                    break;

                case AllMessages.NetPing:
                    await HandleNetPing(netQuantum.Message<NetPing>().Value);
                    break;

                case AllMessages.NetWorldView:
                    await HandleNetWorldView(netQuantum.Message<NetWorldView>().Value);
                    break;

                case AllMessages.NetLeaderboard:
                    await HandleNetLeaderboard(netQuantum.Message<NetLeaderboard>().Value);
                    break;

                default:
                    //Console.WriteLine("Received other: " + netQuantum.MessageType.ToString());
                    break;
            }
        }

        public async Task<bool> ListenAsync(CancellationToken cancellationToken = default)
        {
            await StartReadAsync(HandleIncomingMessage, cancellationToken);

            return true;
        }


        private async Task<bool> StartReadAsync(Func<NetQuantum, Task> onReceive, CancellationToken cancellationToken = default(CancellationToken))
        {
            MemoryStream multiFrameStream = null;
            try
            {
                var buffer = new byte[1024 * 16];
                var bufferSegment = new ArraySegment<byte>(buffer);
                var singleFrameBuf = new ByteBuffer(buffer);
                const int maxlength = 1024 * 1024 * 1;

                while (Socket.State == WebSocketState.Open)
                {
                    if (SimulateReceiveLatency > 0)
                        await Task.Delay(SimulateReceiveLatency);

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
            catch (Exception)
            {
                throw;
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
                if (disposing)
                {
                    if (Socket != null)
                        try { Socket.Dispose(); } catch (Exception) { }
                    if (PingTimer != null)
                        try { PingTimer.Dispose(); } catch (Exception) { }
                    if (WebsocketSendingSemaphore != null)
                        try { WebsocketSendingSemaphore.Dispose(); } catch (Exception) { }
                }

                // TODO: free unmanaged resources (unmanaged objects) and override a finalizer below.
                // TODO: set large fields to null.

                disposedValue = true;
            }
        }

        // TODO: override a finalizer only if Dispose(bool disposing) above has code to free unmanaged resources.
        // ~PlayerConnection() {
        //   // Do not change this code. Put cleanup code in Dispose(bool disposing) above.
        //   Dispose(false);
        // }

        // This code added to correctly implement the disposable pattern.
        public void Dispose()
        {
            // Do not change this code. Put cleanup code in Dispose(bool disposing) above.
            Dispose(true);
            // TODO: uncomment the following line if the finalizer is overridden above.
            // GC.SuppressFinalize(this);
        }
        #endregion
    }
}
