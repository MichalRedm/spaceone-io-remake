namespace Game.Engine.Core;

using Game.API.Common;
using Game.API.Common.Models;
using Game.Engine.Core.Weapons;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Newtonsoft.Json;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

/// <summary>
/// Manages creation, owner-authorized deletion, abuse limits, and periodic TTL sweeping for private worlds.
/// </summary>
public sealed class PrivateWorldManager : BackgroundService
{
    private const int MaxNameLength = 24;
    private const int DefaultDynamicWorldSize = 1500;
    private const int DynamicWorldSizeMax = 4000;
    private const int DynamicWorldDeltaPerPlayer = 400;
    private const int DynamicWorldMinPlayers = 4;

    private static readonly HashSet<int> AllowedDurations = new() { 30, 60, 120, 240 };
    private static readonly HashSet<int> AllowedBots = new() { 0, 3, 6 };

    private readonly object _createLock = new();
    private readonly Dictionary<string, DateTimeOffset> _lastCreateByIp = new(StringComparer.Ordinal);
    private readonly GameConfiguration _config;
    private readonly ILogger<PrivateWorldManager> _logger;

    /// <summary>Initializes the private world manager.</summary>
    public PrivateWorldManager(GameConfiguration config, ILogger<PrivateWorldManager> logger)
    {
        _config = config ?? throw new ArgumentNullException(nameof(config));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    /// <summary>
    /// Validates request parameters, enforces global/per-IP limits and cooldowns, and creates a new private world.
    /// </summary>
    public PrivateWorldCreateResult TryCreate(PrivateWorldCreateRequest request, string creatorIp)
    {
        if (request == null)
        {
            return new PrivateWorldCreateResult
            {
                Success = false,
                StatusCode = HttpStatusCode.BadRequest,
                Error = "Invalid request body."
            };
        }

        string mode = (request.Mode ?? string.Empty).Trim().ToLowerInvariant();
        if (mode is not ("ffa" or "duel" or "team" or "ctf"))
        {
            return new PrivateWorldCreateResult
            {
                Success = false,
                StatusCode = HttpStatusCode.BadRequest,
                Error = "Mode must be one of: ffa, duel, team, ctf."
            };
        }

        string size = (request.Size ?? string.Empty).Trim().ToLowerInvariant();
        if (!TryResolveSize(mode, size, out int worldSize, out bool dynamicResize))
        {
            return new PrivateWorldCreateResult
            {
                Success = false,
                StatusCode = HttpStatusCode.BadRequest,
                Error = $"Size '{size}' is not valid for mode '{mode}'."
            };
        }

        int durationMinutes = request.DurationMinutes;
        if (!AllowedDurations.Contains(durationMinutes) || durationMinutes > _config.PrivateWorldMaxDurationMinutes)
        {
            return new PrivateWorldCreateResult
            {
                Success = false,
                StatusCode = HttpStatusCode.BadRequest,
                Error = "Duration must be 30, 60, 120, or 240 minutes."
            };
        }

        int bots = request.Bots;
        if (!AllowedBots.Contains(bots))
        {
            return new PrivateWorldCreateResult
            {
                Success = false,
                StatusCode = HttpStatusCode.BadRequest,
                Error = "Bots must be 0, 3, or 6."
            };
        }

        if (mode is "team" or "ctf")
            bots = 0;

        string normalizedIp = string.IsNullOrWhiteSpace(creatorIp) ? "unknown" : creatorIp.Trim();
        string sanitizedName = SanitizeName(request.Name, mode);
        DateTimeOffset nowUtc = DateTimeOffset.UtcNow;

        lock (_createLock)
        {
            int activePrivateCount = 0;
            int activeForIp = 0;
            int minRemainingSeconds = int.MaxValue;

            foreach (var w in Worlds.AllWorlds.Values)
            {
                if (!w.IsPrivate || w.PrivateMetadata == null)
                    continue;

                activePrivateCount++;
                int eff = w.PrivateMetadata.GetEffectiveRemainingSeconds(nowUtc);
                if (eff < minRemainingSeconds)
                    minRemainingSeconds = eff;

                if (string.Equals(w.PrivateMetadata.CreatorIp, normalizedIp, StringComparison.Ordinal))
                    activeForIp++;
            }

            if (activePrivateCount >= _config.MaxPrivateWorlds)
            {
                return new PrivateWorldCreateResult
                {
                    Success = false,
                    StatusCode = HttpStatusCode.TooManyRequests,
                    Error = $"All private arena slots are currently in use ({activePrivateCount}/{_config.MaxPrivateWorlds}).",
                    NextSlotInSeconds = minRemainingSeconds == int.MaxValue ? 60 : Math.Max(1, minRemainingSeconds)
                };
            }

            if (activeForIp >= _config.MaxPrivateWorldsPerIp)
            {
                return new PrivateWorldCreateResult
                {
                    Success = false,
                    StatusCode = HttpStatusCode.TooManyRequests,
                    Error = $"You already have {_config.MaxPrivateWorldsPerIp} active private arenas. Close one before creating another."
                };
            }

            if (_config.PrivateWorldCreateCooldownSeconds > 0
                && _lastCreateByIp.TryGetValue(normalizedIp, out DateTimeOffset lastCreate))
            {
                double elapsed = (nowUtc - lastCreate).TotalSeconds;
                if (elapsed < _config.PrivateWorldCreateCooldownSeconds)
                {
                    int wait = (int)Math.Ceiling(_config.PrivateWorldCreateCooldownSeconds - elapsed);
                    return new PrivateWorldCreateResult
                    {
                        Success = false,
                        StatusCode = HttpStatusCode.TooManyRequests,
                        Error = $"Please wait {wait}s before creating another private arena."
                    };
                }
            }

            Hook hook = BuildHook(mode, worldSize, dynamicResize, bots, sanitizedName);
            var world = new World(hook, _config)
            {
                IsPrivate = true
            };

            string ownerToken = GenerateOwnerToken();
            world.PrivateMetadata = new PrivateWorldMetadata(
                ownerToken,
                normalizedIp,
                nowUtc,
                durationMinutes,
                _config.PrivateWorldIdleTimeoutSeconds);

            Worlds.AddWorld($"private-{world.ArenaID}", world);
            _lastCreateByIp[normalizedIp] = nowUtc;

            _logger.LogInformation(
                "Created private world '{WorldKey}' (ArenaID: {ArenaID}, Mode: {Mode}, Size: {Size}, Dynamic: {Dynamic}, Bots: {Bots}, DurationMin: {Duration}, IP: {IP})",
                world.WorldKey, world.ArenaID, mode, worldSize, dynamicResize, bots, durationMinutes, normalizedIp);

            return new PrivateWorldCreateResult
            {
                Success = true,
                StatusCode = HttpStatusCode.OK,
                World = world,
                OwnerToken = ownerToken
            };
        }
    }

    /// <summary>
    /// Deletes a private world if the supplied owner token matches its stored hash.
    /// </summary>
    public (bool Success, HttpStatusCode StatusCode, string Error) TryDelete(string arenaId, string ownerToken)
    {
        if (string.IsNullOrWhiteSpace(arenaId))
            return (false, HttpStatusCode.BadRequest, "Arena ID is required.");

        var world = Worlds.FindByArenaID(arenaId);
        if (world == null || !world.IsPrivate || world.PrivateMetadata == null)
            return (false, HttpStatusCode.NotFound, "Private arena not found or already closed.");

        if (!world.PrivateMetadata.VerifyOwnerToken(ownerToken))
            return (false, HttpStatusCode.Forbidden, "Invalid owner token.");

        int humanCount = CountActiveHumans(world);
        if (humanCount > 0)
        {
            BeginCollapseSequence(world, "Owner initiated collapse");
            return (true, HttpStatusCode.OK, null);
        }

        _logger.LogInformation("Owner closed private world '{WorldKey}' (ArenaID: {ArenaID})", world.WorldKey, world.ArenaID);
        Worlds.Destroy(world);
        return (true, HttpStatusCode.OK, null);
    }

    /// <summary>Background loop updating private world occupancy and destroying expired worlds every 5 seconds.</summary>
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(5));
        int tickCount = 0;

        try
        {
            while (await timer.WaitForNextTickAsync(stoppingToken))
            {
                tickCount++;
                SweepPrivateWorlds(DateTimeOffset.UtcNow);

                if (tickCount % 12 == 0)
                    PruneCooldowns(DateTimeOffset.UtcNow);
            }
        }
        catch (OperationCanceledException)
        {
            // Normal shutdown
        }
    }

    private void SweepPrivateWorlds(DateTimeOffset nowUtc)
    {
        List<World> toDestroy = null;

        foreach (var world in Worlds.AllWorlds.Values)
        {
            if (!world.IsPrivate || world.PrivateMetadata == null)
                continue;

            int humanCount = CountActiveHumans(world);
            var meta = world.PrivateMetadata;
            meta.UpdateOccupancy(humanCount, nowUtc);

            if (meta.CollapseStarted)
            {
                if (meta.IsExpired(nowUtc))
                {
                    toDestroy ??= new List<World>();
                    toDestroy.Add(world);
                }
                continue;
            }

            if (humanCount > 0)
            {
                int effectiveRemaining = meta.GetEffectiveRemainingSeconds(nowUtc);
                if (effectiveRemaining <= 4)
                {
                    BeginCollapseSequence(world, "Timer expired");
                    continue;
                }
                if (effectiveRemaining <= 60 && meta.TryMarkWarningSent())
                {
                    BroadcastArenaClosing(world, "warning", effectiveRemaining);
                }
            }
            else if (meta.IsExpired(nowUtc))
            {
                toDestroy ??= new List<World>();
                toDestroy.Add(world);
            }
        }

        if (toDestroy == null)
            return;

        foreach (var world in toDestroy)
        {
            _logger.LogInformation(
                "Expiring private world '{WorldKey}' (ArenaID: {ArenaID}, Empty: {IsEmpty})",
                world.WorldKey, world.ArenaID, world.PrivateMetadata.IsEmpty);
            Worlds.Destroy(world);
        }
    }

    private void BeginCollapseSequence(World world, string reason)
    {
        if (world.PrivateMetadata == null || !world.PrivateMetadata.TryBeginCollapse(DateTimeOffset.UtcNow, 4))
            return;

        _logger.LogInformation(
            "Starting collapse sequence for private world '{WorldKey}' (ArenaID: {ArenaID}, Reason: {Reason})",
            world.WorldKey, world.ArenaID, reason);

        BroadcastArenaClosing(world, "collapsing", 4);

        _ = Task.Run(async () =>
        {
            await Task.Delay(2500);
            DetonateWorldEntities(world);
            await Task.Delay(1100);
            Worlds.Destroy(world);
        });
    }

    private void DetonateWorldEntities(World world)
    {
        try
        {
            world.EnterWriteLock();
            try
            {
                int initialCount = world.Bodies.Count;
                for (int i = 0; i < initialCount; i++)
                {
                    if (world.Bodies[i] is not ActorBody actor || actor.PendingDestruction)
                        continue;

                    if (actor is Ship ship)
                    {
                        Boom.FromShip(ship);
                        ship.PendingDestruction = true;
                    }
                    else if (actor is Food || actor is ShipWeaponBullet)
                    {
                        actor.PendingDestruction = true;
                    }
                }
            }
            finally
            {
                world.ExitWriteLock();
            }
        }
        catch (Exception ex)
        {
            _logger.LogDebug(ex, "Non-critical error detonating entities for private world '{WorldKey}'.", world.WorldKey);
        }
    }

    private static void BroadcastArenaClosing(World world, string phase, int secondsLeft)
    {
        string payload = JsonConvert.SerializeObject(new { phase, secondsLeft });
        var players = Player.GetWorldPlayers(world);
        for (int i = 0; i < players.Count; i++)
        {
            var conn = players[i]?.Connection;
            if (conn != null)
            {
                conn.Events.Enqueue(new BroadcastEvent
                {
                    EventType = "arena_closing",
                    Data = payload
                });
            }
        }
    }

    private void PruneCooldowns(DateTimeOffset nowUtc)
    {
        int retentionSeconds = Math.Max(60, _config.PrivateWorldCreateCooldownSeconds * 2);
        lock (_createLock)
        {
            var expiredIps = _lastCreateByIp
                .Where(kv => (nowUtc - kv.Value).TotalSeconds > retentionSeconds)
                .Select(kv => kv.Key)
                .ToList();

            foreach (var ip in expiredIps)
                _lastCreateByIp.Remove(ip);
        }
    }

    private static int CountActiveHumans(World world)
    {
        var players = Player.GetWorldPlayers(world);
        int count = 0;
        for (int i = 0; i < players.Count; i++)
        {
            var p = players[i];
            if (p != null && !p.IsObserver && p is not Robot && !p.PendingDestruction)
                count++;
        }
        return count;
    }

    private static bool TryResolveSize(string mode, string size, out int worldSize, out bool dynamicResize)
    {
        dynamicResize = false;
        worldSize = 1500;

        switch (mode)
        {
            case "ffa":
                switch (size)
                {
                    case "small": worldSize = 750; return true;
                    case "medium": worldSize = 1500; return true;
                    case "large": worldSize = 2500; return true;
                    case "dynamic":
                        worldSize = DefaultDynamicWorldSize;
                        dynamicResize = true;
                        return true;
                    default: return false;
                }
            case "duel":
                switch (size)
                {
                    case "small": worldSize = 750; return true;
                    case "medium": worldSize = 1500; return true;
                    default: return false;
                }
            case "team":
                switch (size)
                {
                    case "small": worldSize = 1000; return true;
                    case "medium": worldSize = 1500; return true;
                    case "large": worldSize = 2500; return true;
                    default: return false;
                }
            case "ctf":
                switch (size)
                {
                    case "medium": worldSize = 1500; return true;
                    case "large": worldSize = 2500; return true;
                    default: return false;
                }
            default:
                return false;
        }
    }

    private static Hook BuildHook(string mode, int worldSize, bool dynamicResize, int bots, string name)
    {
        var hook = Hook.Default;
        hook.Name = name;
        hook.Instructions = null;
        hook.WorldSize = worldSize;
        hook.WorldSizeBasic = worldSize;
        hook.WorldResizeEnabled = dynamicResize;
        hook.WorldSizeMax = dynamicResize ? DynamicWorldSizeMax : 0;
        hook.WorldSizeDeltaPerPlayer = DynamicWorldDeltaPerPlayer;
        hook.WorldMinPlayersToResize = DynamicWorldMinPlayers;
        hook.Obstacles = 0;
        hook.ObstaclesMultiplier = 0;
        hook.BotBase = bots;
        hook.Food = (int)Math.Round(4.0 * hook.WorldSize * hook.WorldSize / 1000000.0 * hook.FoodDensity);

        switch (mode)
        {
            case "duel":
                hook.Description = "Private 1v1 fleet duel arena.";
                hook.PointsPerKillFleet = 1;
                hook.PointsPerKillShip = 0;
                hook.PointsPerUniverseDeath = -1;
                hook.PointsMultiplierDeath = 1.0f;
                hook.AllowedColors = Hook.AllColors;
                break;
            case "team":
                hook.Description = "Private Team arena (Blue vs. Red).";
                hook.TeamMode = true;
                hook.AllowedColors = Hook.TeamColors;
                break;
            case "ctf":
                hook.Description = "Private Capture the Flag arena (First to 5 wins).";
                hook.CTFMode = true;
                hook.TeamMode = true;
                hook.PointsPerKillFleet = 1;
                hook.PointsPerKillShip = 0;
                hook.PointsPerUniverseDeath = -1;
                hook.PointsMultiplierDeath = 1.0f;
                hook.SpawnLocationMode = "CTF";
                hook.AllowedColors = Hook.TeamColors;
                break;
            default:
                hook.Description = dynamicResize
                    ? "Private FFA arena with dynamic sizing."
                    : "Private free-for-all space combat arena.";
                hook.AllowedColors = Hook.AllColors;
                break;
        }

        return hook;
    }

    private static string SanitizeName(string rawName, string mode)
    {
        if (!string.IsNullOrWhiteSpace(rawName))
        {
            var sb = new StringBuilder(Math.Min(rawName.Length, MaxNameLength));
            foreach (char ch in rawName.Trim())
            {
                if (char.IsControl(ch))
                    continue;
                sb.Append(ch);
                if (sb.Length >= MaxNameLength)
                    break;
            }
            string cleaned = sb.ToString().Trim();
            if (cleaned.Length > 0)
                return cleaned;
        }

        return mode switch
        {
            "duel" => "Private Duel",
            "team" => "Private Team",
            "ctf" => "Private CTF",
            _ => "Private FFA"
        };
    }

    private static string GenerateOwnerToken()
    {
        byte[] bytes = RandomNumberGenerator.GetBytes(32);
        return Convert.ToBase64String(bytes)
            .Replace('+', '-')
            .Replace('/', '_')
            .TrimEnd('=');
    }
}
