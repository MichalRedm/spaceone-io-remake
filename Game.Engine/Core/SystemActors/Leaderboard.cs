namespace Game.Engine.Core.SystemActors
{
    using Game.API.Common;
    using Game.Engine.Networking;
    using Game.Engine.Networking.FlatBuffers;
    using Google.FlatBuffers;
    using System;
    using System.Collections.Generic;
    using System.Numerics;

    public class LeaderboardActor : SystemActorBase
    {
        private readonly FlatBufferBuilder _lbBuilder = new FlatBufferBuilder(8192);
        private readonly List<Offset<NetLeaderboardEntry>> _entryOffsets = new List<Offset<NetLeaderboardEntry>>(128);

        protected override void CycleThink()
        {
            CycleMS = World.Hook.LeaderboardRefresh;

            Leaderboard leaderboard;
            if (World.LeaderboardGenerator != null)
                leaderboard = World.LeaderboardGenerator();
            else if (World.Hook.TeamMode)
                leaderboard = GenerateTeamLeaderboard();
            else
                leaderboard = GenerateStandardLeaderboard();

            UpdateArenaRecord(leaderboard);
            World.Leaderboard = leaderboard;
            World.LeaderboardSnapshot = SerializedLeaderboard.Serialize(leaderboard, _lbBuilder, _entryOffsets);
        }

        private void UpdateArenaRecord(Leaderboard leaderboard)
        {
            if (leaderboard == null) return;

            // Preserve existing arena record or initialize a blank one
            leaderboard.ArenaRecord = World.Leaderboard?.ArenaRecord
                ?? new Leaderboard.Entry { Name = "Unknown Fleet", Score = 0 };

            // Find the highest-scoring live player across any game mode (excluding team synthetic entries)
            var players = Player.GetWorldPlayers(World);
            Player topPlayer = null;
            int maxPlayerScore = -1;

            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if (p != null && p.IsAlive && p.Score > maxPlayerScore)
                {
                    maxPlayerScore = p.Score;
                    topPlayer = p;
                }
            }

            if (topPlayer != null && topPlayer.Score > leaderboard.ArenaRecord.Score)
            {
                leaderboard.ArenaRecord = new Leaderboard.Entry
                {
                    FleetID = topPlayer.Fleet?.ID ?? 0,
                    Name = topPlayer.Name,
                    Score = topPlayer.Score,
                    Color = topPlayer.Color,
                    Position = topPlayer.Fleet?.FleetCenter ?? Vector2.Zero,
                    Token = topPlayer.Token
                };
                World.ArenaRecordResetTime = World.Time + 86400000;
                World.ArenaRecordHasReset = false;
            }

            if (!World.ArenaRecordHasReset && World.Time >= World.ArenaRecordResetTime && World.ArenaRecordResetTime > 0)
            {
                Console.WriteLine("Arena Record Score Resetting.");
                leaderboard.ArenaRecord.Score = 0;
                leaderboard.ArenaRecord.Name = "Unknown Fleet";
                leaderboard.ArenaRecord.FleetID = 0;
                World.ArenaRecordHasReset = true;
            }
        }

        protected Leaderboard GenerateStandardLeaderboard()
        {
            var players = Player.GetWorldPlayers(World);
            var entries = new List<Leaderboard.Entry>(players.Count);
            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if (p != null && p.IsAlive)
                {
                    entries.Add(new Leaderboard.Entry
                    {
                        FleetID = p.Fleet?.ID ?? 0,
                        Name = p.Name,
                        Score = p.Score,
                        Color = p.Color,
                        Position = p.Fleet?.FleetCenter ?? Vector2.Zero,
                        Token = p.Token
                    });
                }
            }

            entries.Sort((a, b) => b.Score.CompareTo(a.Score));

            return new Leaderboard
            {
                Entries = entries,
                Type = "FFA",
                Time = World.Time
            };
        }

        protected Leaderboard GenerateTeamLeaderboard()
        {
            var players = Player.GetWorldPlayers(World);
            int blueScore = 0;
            int redScore = 0;

            var playerEntries = new List<Leaderboard.Entry>(players.Count);
            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if (p == null) continue;

                if (p.Color == "blue" || p.Color == "cyan")
                    blueScore += p.Score;
                else if (p.Color == "red")
                    redScore += p.Score;

                if (p.IsAlive)
                {
                    playerEntries.Add(new Leaderboard.Entry
                    {
                        FleetID = p.Fleet?.ID ?? 0,
                        Name = p.Name,
                        Score = p.Score,
                        Color = p.Color,
                        Position = p.Fleet?.FleetCenter ?? Vector2.Zero
                    });
                }
            }

            playerEntries.Sort((a, b) =>
            {
                int c = string.CompareOrdinal(a.Color, b.Color);
                return c != 0 ? c : b.Score.CompareTo(a.Score);
            });

            var entries = new List<Leaderboard.Entry>(playerEntries.Count + 2)
            {
                new Leaderboard.Entry
                {
                    Name = "blue",
                    Score = blueScore,
                    Color = "blue"
                },
                new Leaderboard.Entry
                {
                    Name = "red",
                    Score = redScore,
                    Color = "red"
                }
            };
            entries.AddRange(playerEntries);

            return new Leaderboard
            {
                Entries = entries,
                Type = "Team",
                Time = World.Time
            };
        }
    }
}