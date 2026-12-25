namespace Game.Engine.Simulation;

using Game.API.Common;
using Game.API.Common.Models;
using Game.Engine.Core;
using Game.Engine.Core.Steering;
using Game.Engine.Networking.FlatBuffers;
using Google.FlatBuffers;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Numerics;
using System.Reflection;
using System.Text;

/// <summary>
/// Executes deterministic headless <see cref="World"/> physics simulations for parity verification
/// and Digital Twin <c>.s1rec</c> generation without starting the ASP.NET Core server.
/// </summary>
public static class PhysicsSimRunner
{
    private static readonly byte[] S1RecMagic = { 0x53, 0x31, 0x52, 0x45, 0x43, 0x00, 0x01, 0x00 };

    private static readonly Dictionary<string, PropertyInfo> HookProperties = BuildHookPropertyMap();

    private static Dictionary<string, PropertyInfo> BuildHookPropertyMap()
    {
        var map = new Dictionary<string, PropertyInfo>(StringComparer.OrdinalIgnoreCase);
        var props = typeof(Hook).GetProperties(BindingFlags.Public | BindingFlags.Instance);
        for (int i = 0; i < props.Length; i++)
        {
            if (props[i].CanWrite)
                map[props[i].Name] = props[i];
        }
        return map;
    }

    /// <summary>
    /// Serializes <see cref="Hook.Default"/> to JSON at <paramref name="outputPath"/>.
    /// </summary>
    public static int DumpDefaultHook(string outputPath)
    {
        try
        {
            EnsureParentDirectory(outputPath);
            var json = JsonConvert.SerializeObject(Hook.Default, Formatting.Indented);
            File.WriteAllText(outputPath, json, Encoding.UTF8);
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"[physics-sim] Failed to dump default hook: {ex}");
            return 1;
        }
    }

    /// <summary>
    /// Loads a <see cref="SimBatchRequest"/> JSON file, runs all scenarios headlessly, and writes results.
    /// </summary>
    public static int RunBatchFromFiles(string requestPath, string outputPath)
    {
        try
        {
            var rawJson = File.ReadAllText(requestPath, Encoding.UTF8);
            var request = JsonConvert.DeserializeObject<SimBatchRequest>(rawJson);
            if (request == null || request.Scenarios == null)
            {
                Console.Error.WriteLine("[physics-sim] Invalid request JSON: missing 'Scenarios'.");
                return 1;
            }

            var batchResult = new SimBatchResult
            {
                DefaultHookSnapshot = Hook.Default
            };

            for (int i = 0; i < request.Scenarios.Count; i++)
            {
                batchResult.Results.Add(RunScenario(request.Scenarios[i]));
            }

            EnsureParentDirectory(outputPath);
            var outputJson = JsonConvert.SerializeObject(batchResult, Formatting.None);
            File.WriteAllText(outputPath, outputJson, Encoding.UTF8);
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"[physics-sim] Simulation batch failed: {ex}");
            return 1;
        }
    }

    /// <summary>
    /// Executes one isolated scenario deterministically using <see cref="World.StepAt"/>.
    /// </summary>
    public static SimScenarioResult RunScenario(SimScenarioRequest req)
    {
        if (req == null)
            throw new ArgumentNullException(nameof(req));

        var hook = Hook.Default.Clone();
        // Keep headless sandbox isolated from ambient bots, food, obstacles, and dynamic resizing.
        hook.Food = 0;
        hook.Obstacles = 0;
        hook.BotBase = 0;
        hook.WorldResizeEnabled = false;
        hook.SpawnShipCount = 0;

        ApplyHookOverrides(hook, req.HookOverrides);

        int stepMs = hook.StepTime > 0 ? hook.StepTime : 40;
        // Start canonical world time above 0 because Body.Project treats DefinitionTime == 0 as uninitialized.
        const uint BaseWorldTimeMs = 1000u;
        Sprites shipSprite = ParseShipSprite(req.ShipSprite);
        string color = ColorFromSprite(shipSprite);

        var config = new GameConfiguration();
        var world = new World(hook, config, enableStepTimer: false);

        var player = new Player
        {
            Name = string.IsNullOrWhiteSpace(req.PlayerName) ? "DigitalTwin" : req.PlayerName,
            ShipSprite = shipSprite,
            Color = color,
            DisableSpawnInvulnerability = true,
            IsAlive = true
        };
        player.Init(world);

        Fleet fleet = null;
        FileStream s1RecStream = null;
        BinaryWriter s1RecWriter = null;
        var sentBodyIds = new HashSet<uint>();
        bool sentGroupHeader = false;
        uint lastElapsedMs = 0;

        try
        {
            fleet = new Fleet
            {
                Owner = player,
                SpawnLocation = new Vector2(req.StartCenterX, req.StartCenterY),
                FleetAngle = req.FleetAngle,
                FleetTurnSign = req.FleetTurnSign == 0f ? 1.0f : req.FleetTurnSign,
                Caption = player.Name,
                Color = color
            };
            fleet.Init(world);
            player.Fleet = fleet;

            if (req.InitialShips != null)
            {
                for (int i = 0; i < req.InitialShips.Count; i++)
                {
                    var spec = req.InitialShips[i];
                    var ship = new Ship
                    {
                        Fleet = spec.Abandoned ? null : fleet,
                        Abandoned = spec.Abandoned,
                        AbandonedByFleet = spec.Abandoned ? fleet : null,
                        AbandonedTime = spec.Abandoned ? BaseWorldTimeMs : 0,
                        Sprite = spec.Abandoned ? AbandonedSpriteFrom(shipSprite) : shipSprite,
                        Color = spec.Abandoned ? "gray" : color,
                        Size = fleet.ShipSize,
                        Position = new Vector2(spec.X, spec.Y),
                        Momentum = new Vector2(spec.MomentumX, spec.MomentumY),
                        Angle = spec.Angle,
                        AngleMovement = spec.AngleMovement,
                        SpawnTicksRemaining = spec.SpawnTicksRemaining
                    };
                    ship.Init(world);
                    // Lock anchor state at BaseWorldTimeMs so Project(BaseWorldTimeMs + stepMs) integrates exact dt=stepMs.
                    ship.Update(BaseWorldTimeMs);
                    if (!spec.Abandoned)
                        fleet.Ships.Add(ship);
                }
            }

            fleet.FleetCenter = FleetMath.FleetCenterNaive(fleet.Ships);
            fleet.FleetMomentum = FleetMath.FleetMomentum(fleet.Ships);

            var inputsByTick = new Dictionary<int, SimTickInput>();
            if (req.Inputs != null)
            {
                for (int i = 0; i < req.Inputs.Count; i++)
                    inputsByTick[req.Inputs[i].Tick] = req.Inputs[i];
            }

            if (!string.IsNullOrWhiteSpace(req.EmitS1RecPath))
            {
                EnsureParentDirectory(req.EmitS1RecPath);
                s1RecStream = new FileStream(req.EmitS1RecPath, FileMode.Create, FileAccess.Write, FileShare.None);
                s1RecWriter = new BinaryWriter(s1RecStream, Encoding.UTF8, leaveOpen: false);
                WriteS1RecHeader(s1RecWriter, req.Name, hook.WorldSize, fleet.ID, player.Name);
                lastElapsedMs = WriteS1RecFrame(
                    s1RecWriter,
                    req.InitialElapsedMs,
                    lastElapsedMs,
                    world,
                    fleet,
                    BaseWorldTimeMs,
                    sentBodyIds,
                    ref sentGroupHeader
                );
            }

            var result = new SimScenarioResult
            {
                Name = req.Name,
                StepTimeMs = stepMs,
                EmittedS1RecPath = req.EmitS1RecPath
            };

            result.Ticks.Add(CaptureSnapshot(0, BaseWorldTimeMs, world, fleet));

            for (int tick = 1; tick <= req.TotalTicks; tick++)
            {
                if (inputsByTick.TryGetValue(tick - 1, out var inp))
                {
                    fleet.AimTarget = new Vector2(inp.AimTargetX, inp.AimTargetY);
                    fleet.BoostRequested = inp.Boost;
                    fleet.ShootRequested = inp.Shoot;
                    for (int a = 0; a < inp.AddShips; a++)
                        fleet.EarnedShips.Enqueue(0);
                }
                else
                {
                    fleet.BoostRequested = false;
                    fleet.ShootRequested = false;
                }

                uint relMs = (uint)(tick * stepMs);
                uint simTimeMs = BaseWorldTimeMs + relMs;
                world.StepAt(simTimeMs);

                result.Ticks.Add(CaptureSnapshot(tick, simTimeMs, world, fleet));

                if (s1RecWriter != null)
                {
                    uint frameElapsed = (inp != null && inp.ElapsedMs.HasValue) ? inp.ElapsedMs.Value : relMs;
                    lastElapsedMs = WriteS1RecFrame(
                        s1RecWriter,
                        frameElapsed,
                        lastElapsedMs,
                        world,
                        fleet,
                        simTimeMs,
                        sentBodyIds,
                        ref sentGroupHeader
                    );
                }
            }

            return result;
        }
        finally
        {
            s1RecWriter?.Dispose();
            s1RecStream?.Dispose();
            try
            {
                player.Destroy();
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine($"[physics-sim] Warning during player cleanup: {ex.Message}");
            }
            try
            {
                ((IDisposable)world).Dispose();
            }
            finally
            {
                // Remove AFTER World.Dispose(), since Dispose() calls Player.GetWorldPlayers(this).
                Player.RemoveWorld(world);
            }
        }
    }

    private static void ApplyHookOverrides(Hook hook, Dictionary<string, object> overrides)
    {
        if (overrides == null || overrides.Count == 0)
            return;

        foreach (var kvp in overrides)
        {
            if (!HookProperties.TryGetValue(kvp.Key, out var prop))
                throw new ArgumentException($"Unknown Hook override property '{kvp.Key}'.");

            object converted;
            var targetType = Nullable.GetUnderlyingType(prop.PropertyType) ?? prop.PropertyType;
            if (kvp.Value == null)
            {
                converted = null;
            }
            else if (kvp.Value is JToken token)
            {
                converted = token.ToObject(prop.PropertyType);
            }
            else if (targetType.IsInstanceOfType(kvp.Value))
            {
                converted = kvp.Value;
            }
            else if (targetType.IsEnum)
            {
                converted = kvp.Value is string s
                    ? Enum.Parse(targetType, s, ignoreCase: true)
                    : Enum.ToObject(targetType, kvp.Value);
            }
            else
            {
                converted = Convert.ChangeType(kvp.Value, targetType, CultureInfo.InvariantCulture);
            }

            prop.SetValue(hook, converted);
        }
    }

    private static SimTickSnapshot CaptureSnapshot(int tick, uint timeMs, World world, Fleet fleet)
    {
        var snap = new SimTickSnapshot
        {
            Tick = tick,
            TimeMs = timeMs,
            FleetCenterX = fleet.FleetCenter.X,
            FleetCenterY = fleet.FleetCenter.Y,
            FleetMomentumX = fleet.FleetMomentum.X,
            FleetMomentumY = fleet.FleetMomentum.Y,
            FleetAngle = fleet.FleetAngle,
            FleetTurnSign = fleet.FleetTurnSign,
            IsBoosting = timeMs < fleet.BoostUntil
        };

        for (int i = 0; i < world.Bodies.Count; i++)
        {
            if (world.Bodies[i] is not Ship ship)
                continue;
            if (ship.Fleet != fleet && ship.AbandonedByFleet != fleet)
                continue;

            snap.Ships.Add(new SimShipSnapshot
            {
                Id = ship.ID,
                X = ship.Position.X,
                Y = ship.Position.Y,
                OriginalX = ship.OriginalPosition.X,
                OriginalY = ship.OriginalPosition.Y,
                MomentumX = ship.Momentum.X,
                MomentumY = ship.Momentum.Y,
                Angle = ship.Angle,
                AngularVelocity = ship.AngularVelocity,
                DefinitionTime = ship.DefinitionTime,
                SpawnTicksRemaining = ship.SpawnTicksRemaining,
                Abandoned = ship.Abandoned,
                Mode = ship.Mode
            });
        }

        snap.Ships.Sort((a, b) => a.Id.CompareTo(b.Id));
        return snap;
    }

    private static void WriteS1RecHeader(BinaryWriter bw, string scenarioName, int worldSize, uint trackedFleetId, string trackedName)
    {
        var header = new
        {
            version = 1,
            world = "physics-sim",
            source = "csharp-digital-twin",
            scenario = scenarioName,
            world_size = worldSize,
            pov = true,
            tracked_fleet_id = trackedFleetId,
            tracked_name = trackedName
        };
        var headerBytes = Encoding.UTF8.GetBytes(JsonConvert.SerializeObject(header));
        bw.Write(S1RecMagic);
        bw.Write((uint)headerBytes.Length);
        bw.Write(headerBytes);
        bw.Flush();
    }

    private static uint WriteS1RecFrame(
        BinaryWriter bw,
        uint requestedElapsedMs,
        uint lastElapsedMs,
        World world,
        Fleet fleet,
        uint worldTimeMs,
        HashSet<uint> sentBodyIds,
        ref bool sentGroupHeader)
    {
        uint safeElapsed = requestedElapsedMs < lastElapsedMs ? lastElapsedMs : requestedElapsedMs;
        var builder = new FlatBufferBuilder(4096);

        VectorOffset groupsVector;
        if (!sentGroupHeader)
        {
            var caption = builder.CreateString(fleet.Caption ?? "DigitalTwin");
            var color = builder.CreateString(fleet.Color ?? "cyan");
            var customData = builder.CreateString(fleet.CustomData ?? string.Empty);
            var groupOffset = NetGroup.CreateNetGroup(
                builder,
                group: fleet.ID,
                type: (byte)fleet.GroupType,
                captionOffset: caption,
                zindex: fleet.ZIndex,
                owner: fleet.OwnerID,
                colorOffset: color,
                customDataOffset: customData
            );
            groupsVector = NetWorldView.CreateGroupsVector(builder, new[] { groupOffset });
            sentGroupHeader = true;
        }
        else
        {
            groupsVector = NetWorldView.CreateGroupsVector(builder, Array.Empty<Offset<NetGroup>>());
        }

        var groupDeletesVector = NetWorldView.CreateGroupDeletesVector(builder, Array.Empty<uint>());

        var aliveIds = new HashSet<uint>();
        var liveBodies = new List<Body>(world.Bodies.Count);
        for (int i = 0; i < world.Bodies.Count; i++)
        {
            var body = world.Bodies[i];
            if (!body.Exists)
                continue;
            aliveIds.Add(body.ID);
            liveBodies.Add(body);
        }

        var deleted = new List<uint>();
        foreach (var prevId in sentBodyIds)
        {
            if (!aliveIds.Contains(prevId))
                deleted.Add(prevId);
        }
        for (int i = 0; i < deleted.Count; i++)
            sentBodyIds.Remove(deleted[i]);
        foreach (var id in aliveIds)
            sentBodyIds.Add(id);

        NetWorldView.StartUpdatesVector(builder, liveBodies.Count);
        for (int i = liveBodies.Count - 1; i >= 0; i--)
        {
            var b = liveBodies[i];
            NetBody.CreateNetBody(
                builder,
                Id: b.ID,
                DefinitionTime: b.DefinitionTime,
                originalPosition_X: b.OriginalPosition.X,
                originalPosition_Y: b.OriginalPosition.Y,
                velocity_X: b.Momentum.X,
                velocity_Y: b.Momentum.Y,
                OriginalAngle: b.OriginalAngle,
                AngularVelocity: b.AngularVelocity,
                Size: (byte)(b.Size / 5),
                Sprite: (ushort)b.Sprite,
                Mode: b.Mode,
                Group: b.Group?.ID ?? 0
            );
        }
        var updatesVector = builder.EndVector();
        var deletesVector = NetWorldView.CreateDeletesVector(builder, deleted.ToArray());

        NetWorldView.StartNetWorldView(builder);
        var cameraBody = NetBody.CreateNetBody(
            builder,
            Id: 0,
            DefinitionTime: worldTimeMs,
            originalPosition_X: fleet.FleetCenter.X,
            originalPosition_Y: fleet.FleetCenter.Y,
            velocity_X: fleet.FleetMomentum.X,
            velocity_Y: fleet.FleetMomentum.Y,
            OriginalAngle: fleet.FleetAngle,
            AngularVelocity: 0,
            Size: 0,
            Sprite: 0,
            Mode: 0,
            Group: 0
        );
        NetWorldView.AddCamera(builder, cameraBody);
        NetWorldView.AddIsAlive(builder, fleet.Ships.Count > 0);
        NetWorldView.AddTime(builder, worldTimeMs);
        NetWorldView.AddUpdates(builder, updatesVector);
        NetWorldView.AddDeletes(builder, deletesVector);
        NetWorldView.AddGroups(builder, groupsVector);
        NetWorldView.AddGroupDeletes(builder, groupDeletesVector);
        NetWorldView.AddPlayerCount(builder, 1u);
        NetWorldView.AddSpectatorCount(builder, 0u);
        NetWorldView.AddCooldownBoost(builder, (byte)Math.Clamp(fleet.BoostCooldownStatus * 255f, 0f, 255f));
        NetWorldView.AddCooldownShoot(builder, (byte)Math.Clamp(fleet.ShootCooldownStatus * 255f, 0f, 255f));
        NetWorldView.AddWorldSize(builder, (ushort)world.Hook.WorldSize);
        NetWorldView.AddFleetID(builder, fleet.ID);
        var worldView = NetWorldView.EndNetWorldView(builder);

        var quantum = NetQuantum.CreateNetQuantum(builder, AllMessages.NetWorldView, worldView.Value);
        builder.Finish(quantum.Value);

        var seg = builder.DataBuffer.ToArraySegment(builder.DataBuffer.Position, builder.DataBuffer.Length - builder.DataBuffer.Position);
        bw.Write(safeElapsed);
        bw.Write((uint)seg.Count);
        bw.Write(seg.Array, seg.Offset, seg.Count);
        bw.Flush();

        return safeElapsed;
    }

    private static Sprites ParseShipSprite(string spriteName)
    {
        if (!string.IsNullOrWhiteSpace(spriteName) && Enum.TryParse<Sprites>(spriteName, ignoreCase: true, out var parsed))
            return parsed;
        return Sprites.ship_cyan;
    }

    private static string ColorFromSprite(Sprites sprite)
    {
        return sprite switch
        {
            Sprites.ship_blue => "blue",
            Sprites.ship_green => "green",
            Sprites.ship_orange => "orange",
            Sprites.ship_pink => "pink",
            Sprites.ship_red => "red",
            Sprites.ship_yellow => "yellow",
            Sprites.ship_secret => "yellow",
            Sprites.ship_zed => "red",
            _ => "cyan"
        };
    }

    private static Sprites AbandonedSpriteFrom(Sprites sprite)
    {
        return sprite switch
        {
            Sprites.ship_cyan => Sprites.ship_ab_cyan,
            Sprites.ship_blue => Sprites.ship_ab_blue,
            Sprites.ship_green => Sprites.ship_ab_green,
            Sprites.ship_orange => Sprites.ship_ab_orange,
            Sprites.ship_pink => Sprites.ship_ab_pink,
            Sprites.ship_red => Sprites.ship_ab_red,
            Sprites.ship_yellow => Sprites.ship_ab_yellow,
            Sprites.ship_zed => Sprites.ship_ab_red,
            _ => Sprites.ship_gray
        };
    }

    private static void EnsureParentDirectory(string path)
    {
        var dir = Path.GetDirectoryName(Path.GetFullPath(path));
        if (!string.IsNullOrEmpty(dir))
            Directory.CreateDirectory(dir);
    }
}
