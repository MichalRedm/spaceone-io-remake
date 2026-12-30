namespace Game.Engine.Controllers
{
    using Game.API.Client;
    using Game.API.Common.Models;
    using Game.API.Common.Security;
    using Game.Engine.Core;
    using Game.Engine.Core.SystemActors;
    using Microsoft.AspNetCore.Authorization;
    using Microsoft.AspNetCore.Cors;
    using Microsoft.AspNetCore.Mvc;
    using Newtonsoft.Json;
    using System;
    using System.Collections.Generic;
    using System.IO;
    using System.Linq;
    using System.Net;
    using System.Text;
    using System.Threading;
    using System.Threading.Tasks;

    public class WorldController : APIControllerBase
    {
        private readonly RegistryClient RegistryClient;
        private readonly GameConfiguration GameConfiguration;
        private readonly PrivateWorldManager PrivateWorldManager;

        public WorldController(ISecurityContext securityContext,
            RegistryClient registryClient, GameConfiguration gameConfiguration,
            PrivateWorldManager privateWorldManager) : base(securityContext)
        {
            this.RegistryClient = registryClient;
            this.GameConfiguration = gameConfiguration;
            this.PrivateWorldManager = privateWorldManager;
        }

        [AllowAnonymous, HttpPost, Route("private"), EnableCors("AllowAllOrigins")]
        public object CreatePrivate([FromBody] PrivateWorldCreateRequest request)
        {
            string clientIp = ResolveClientIp();
            var result = PrivateWorldManager.TryCreate(request, clientIp);

            if (!result.Success)
            {
                ExceptionlessStatusCode = result.StatusCode;
                return new
                {
                    error = result.Error,
                    nextSlotInSeconds = result.NextSlotInSeconds
                };
            }

            var w = result.World;
            var nowUtc = DateTimeOffset.UtcNow;
            var meta = w.PrivateMetadata;

            return new
            {
                world = $"{Request.Host}/{w.WorldKey}",
                server = Request.Host.ToString(),
                players = w.AdvertisedPlayerCount,
                name = w.Hook.Name,
                description = w.Hook.Description,
                allowedColors = w.Hook.AllowedColors,
                instructions = w.Hook.Instructions,
                arenaID = w.ArenaID,
                arenaKey = w.ArenaID,
                worldKey = w.WorldKey,
                gameMode = w.GameMode,
                isPrivate = true,
                ownerToken = result.OwnerToken,
                invitePath = $"#private:{w.ArenaID}",
                remainingSeconds = meta?.GetRemainingSeconds(nowUtc),
                emptyRemainingSeconds = meta?.GetEmptyRemainingSeconds(nowUtc),
                isEmpty = meta?.IsEmpty ?? true,
                idleTimeoutSeconds = meta?.IdleTimeoutSeconds,
                maxDurationMinutes = meta?.MaxDurationMinutes
            };
        }

        [AllowAnonymous, HttpDelete, Route("private/{arenaId}"), EnableCors("AllowAllOrigins")]
        public object DeletePrivate(string arenaId)
        {
            string ownerToken = Request.Headers["X-Owner-Token"].FirstOrDefault();
            var (success, statusCode, error) = PrivateWorldManager.TryDelete(arenaId, ownerToken);

            if (!success)
            {
                ExceptionlessStatusCode = statusCode;
                return new { error };
            }

            return new { deleted = true, arenaID = arenaId };
        }

        private string ResolveClientIp()
        {
            string forwarded = Request.Headers["X-Forwarded-For"].FirstOrDefault();
            if (!string.IsNullOrWhiteSpace(forwarded))
            {
                string first = forwarded.Split(',')[0].Trim();
                if (!string.IsNullOrWhiteSpace(first))
                    return first;
            }

            return Request.HttpContext.Connection.RemoteIpAddress?.ToString() ?? "unknown";
        }

        private object SerializeLocalWorld(World target, DateTimeOffset nowUtc)
        {
            var meta = target.IsPrivate ? target.PrivateMetadata : null;
            return new
            {
                world = $"{Request.Host}/{target.WorldKey}",
                server = Request.Host.ToString(),
                players = target.AdvertisedPlayerCount,
                name = GameConfiguration.RegistryEnabled ? "Local: " + target.Hook.Name : target.Hook.Name,
                description = target.Hook.Description,
                allowedColors = target.Hook.AllowedColors,
                instructions = target.Hook.Instructions,
                arenaID = target.ArenaID,
                arenaKey = target.ArenaID,
                worldKey = target.WorldKey,
                gameMode = target.GameMode,
                isPrivate = target.IsPrivate,
                remainingSeconds = meta?.GetRemainingSeconds(nowUtc),
                emptyRemainingSeconds = meta?.GetEmptyRemainingSeconds(nowUtc),
                isEmpty = meta?.IsEmpty,
                idleTimeoutSeconds = meta?.IdleTimeoutSeconds,
                maxDurationMinutes = meta?.MaxDurationMinutes
            };
        }

        [HttpPut]
        public async Task<string> Create(string worldKey, string hookJson)
        {
            var hook = Game.API.Common.Models.Hook.Default;

            PatchJSONIntoHook(hook, hookJson);
            var publicURL = GameConfiguration.PublicURL ?? Request.Host.ToString();

            if (GameConfiguration.RegistryEnabled)
            {
                var cts = new CancellationTokenSource();
                cts.CancelAfter(15000);
                var suggestion = await RegistryClient.Registry.SuggestAsync(GameConfiguration.PublicURL, cts.Token);
                if (suggestion != "localhost")
                    publicURL = suggestion;
            }

            var world = new World(hook, GameConfiguration)
            {
                WorldKey = worldKey
            };

            Worlds.AddWorld(world);

            return $"{publicURL}/{worldKey}";
        }

        [HttpDelete]
        public string Delete(string worldKey)
        {
            Worlds.Destroy(worldKey);
            return worldKey;
        }

        private void PatchJSONIntoHook(Hook hook, string json)
        {
            JsonConvert.PopulateObject(json, hook);
        }

        [AllowAnonymous, HttpGet, Route("hook"), EnableCors("AllowAllOrigins")]
        public Hook GetHook(string worldName = null)
        {
            var world = Worlds.Find(worldName);
            return world?.Hook ?? Game.API.Common.Models.Hook.Default;
        }

        [HttpPost, Route("hook")]
        public async Task<Hook> Hook(string worldName = null)
        {
            string json = null;

            using (StreamReader reader = new StreamReader(Request.Body, Encoding.UTF8))
                json = await reader.ReadToEndAsync();

            var world = Worlds.Find(worldName);

            JsonConvert.PopulateObject(json, world.Hook);

            // connection is using getHashCode for change detection
            world.Hook = world.Hook.Clone();

            return world.Hook;
        }

        [HttpPost, Route("reset")]
        public bool Reset(string worldName = null)
        {
            var world = Worlds.Find(worldName);
            world.GetActor<RoomReset>().Reset = true;

            return true;
        }

        [AllowAnonymous, HttpGet, Route("all"), EnableCors("AllowAllOrigins")]
        [ResponseCache(Duration = 0, Location = ResponseCacheLocation.None, NoStore = true)]
        public async Task<IEnumerable<object>> GetWorlds(string worldName = null, bool allWorlds = false, string includePrivate = null)
        {
            var worlds = new List<object>();

            if (GameConfiguration.RegistryEnabled)
            {
                var serverWorlds = await RegistryClient.Registry.ListAsync();
                worlds.AddRange(
                    serverWorlds
                        .Where(s => new[] { "de.daud.io", "us.daud.io" }.Contains(s.URL))
                        .SelectMany(server => server.Worlds.Select(world => new { server, world }))
                        .Where(s => allWorlds || !s.world.Hook.Hidden)
                        .Where(s =>
                            s.server.URL == "us.daud.io"
                            || (s.server.URL == "de.daud.io" && s.world.WorldKey == "default")
                            || (s.server.URL == "de.daud.io" && s.world.WorldKey == "duel")
                        )
                        .OrderBy(s => s.world.Hook.Weight)
                        .Select(s =>
                        {
                            var name = s.world.Hook.Name;
                            var description = s.world.Hook.Description;

                            if (s.world.WorldKey == "default" && s.server.URL == "de.daud.io")
                            {
                                name = "FFA-Europe";
                                description = "Like regular FFA but with different ping times and metric-sized cup holders";
                            }
                            if (s.world.WorldKey == "duel" && s.server.URL == "de.daud.io")
                            {
                                name = "Dueling Room-Europe";
                            }
                            return
                                new
                                {
                                    world = $"{s.server.URL}/{s.world.WorldKey}",
                                    server = s.server.URL,
                                    players = s.world.AdvertisedPlayers,
                                    name,
                                    description,
                                    allowedColors = s.world.Hook.AllowedColors,
                                    instructions = s.world.Hook.Instructions,
                                    worldKey = s.world.WorldKey,
                                    arenaID = s.world.WorldKey,
                                    gameMode = s.world.WorldKey
                                };
                        })
                );
            }

            if (Request.HttpContext.Connection.LocalIpAddress.Equals(Request.HttpContext.Connection.RemoteIpAddress)
                || !GameConfiguration.RegistryEnabled)
            {
                var nowUtc = DateTimeOffset.UtcNow;

                // If a specific worldName or arenaID was requested (e.g. joining via private link)
                if (!string.IsNullOrWhiteSpace(worldName))
                {
                    var target = Worlds.FindExact(worldName) ?? Worlds.FindByArenaID(worldName);
                    if (target != null)
                    {
                        worlds.Add(SerializeLocalWorld(target, nowUtc));
                        return worlds;
                    }
                }

                // Optionally include up to 2 caller-specified private arenas (owned and/or currently joined)
                if (!string.IsNullOrWhiteSpace(includePrivate))
                {
                    var includedIds = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                    foreach (var rawId in includePrivate.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Take(2))
                    {
                        var privateTarget = Worlds.FindByArenaID(rawId) ?? Worlds.FindExact(rawId);
                        if (privateTarget != null && privateTarget.IsPrivate && includedIds.Add(privateTarget.WorldKey))
                        {
                            worlds.Add(SerializeLocalWorld(privateTarget, nowUtc));
                        }
                    }
                }

                worlds.AddRange(Worlds.AllWorlds
                        .Where(w => allWorlds || (!w.Value.Hook.Hidden && !w.Value.IsPrivate))
                        .OrderBy(w => w.Value.Hook.Weight)
                        .Select(s => SerializeLocalWorld(s.Value, nowUtc)));
            }

            return worlds;
        }
    }
}