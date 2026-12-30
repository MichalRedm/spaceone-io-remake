namespace Game.Engine.Networking;

using Game.API.Common;
using Game.Engine.Networking.FlatBuffers;
using Google.FlatBuffers;
using Newtonsoft.Json;
using System.Collections.Generic;

/// <summary>
/// Immutable, pre-serialized <c>NetLeaderboard</c> FlatBuffers payload shared across all connections in a world
/// to avoid redundant per-client serialization on every leaderboard refresh.
/// </summary>
public sealed class SerializedLeaderboard
{
    /// <summary>Authoritative world timestamp (ms) when this leaderboard snapshot was generated.</summary>
    public long Time { get; }

    /// <summary>Serialized <c>NetQuantum(NetLeaderboard)</c> binary wire payload.</summary>
    public byte[] Payload { get; }

    public SerializedLeaderboard(long time, byte[] payload)
    {
        Time = time;
        Payload = payload;
    }

    /// <summary>
    /// Serializes <paramref name="leaderboard"/> into a shared immutable binary frame using caller-owned scratch buffers.
    /// Produces byte-for-byte compatible output with the wire protocol in <c>game.fbs</c>.
    /// </summary>
    public static SerializedLeaderboard Serialize(
        Leaderboard leaderboard,
        FlatBufferBuilder builder,
        List<Offset<NetLeaderboardEntry>> offsetScratch)
    {
        builder.Clear();
        offsetScratch.Clear();

        var stringName = builder.CreateString(leaderboard.ArenaRecord?.Name ?? " ");
        var stringColor = builder.CreateString(leaderboard.ArenaRecord?.Color ?? " ");

        NetLeaderboardEntry.StartNetLeaderboardEntry(builder);
        NetLeaderboardEntry.AddColor(builder, stringColor);
        NetLeaderboardEntry.AddName(builder, stringName);
        NetLeaderboardEntry.AddScore(builder, leaderboard.ArenaRecord?.Score ?? 0);
        NetLeaderboardEntry.AddToken(builder, !string.IsNullOrEmpty(leaderboard.ArenaRecord?.Token));
        var record = NetLeaderboardEntry.EndNetLeaderboardEntry(builder);

        var entries = leaderboard.Entries;
        if (entries != null)
        {
            for (int i = 0; i < entries.Count; i++)
            {
                var e = entries[i];
                stringName = builder.CreateString(e.Name ?? string.Empty);
                stringColor = builder.CreateString(e.Color ?? string.Empty);
                StringOffset stringModeData = default;

                if (e.ModeData != null)
                    stringModeData = builder.CreateString(JsonConvert.SerializeObject(e.ModeData));

                NetLeaderboardEntry.StartNetLeaderboardEntry(builder);
                NetLeaderboardEntry.AddFleetID(builder, e.FleetID);
                NetLeaderboardEntry.AddName(builder, stringName);
                NetLeaderboardEntry.AddColor(builder, stringColor);
                NetLeaderboardEntry.AddScore(builder, e.Score);
                NetLeaderboardEntry.AddPosition(builder, Vec2.CreateVec2(builder, e.Position.X, e.Position.Y));
                NetLeaderboardEntry.AddToken(builder, !string.IsNullOrEmpty(e.Token));
                if (e.ModeData != null)
                    NetLeaderboardEntry.AddModeData(builder, stringModeData);

                offsetScratch.Add(NetLeaderboardEntry.EndNetLeaderboardEntry(builder));
            }
        }

        NetLeaderboard.StartEntriesVector(builder, offsetScratch.Count);
        for (int i = offsetScratch.Count - 1; i >= 0; i--)
            builder.AddOffset(offsetScratch[i].Value);
        var entriesVector = builder.EndVector();

        var stringType = builder.CreateString(leaderboard.Type ?? string.Empty);
        NetLeaderboard.StartNetLeaderboard(builder);
        NetLeaderboard.AddEntries(builder, entriesVector);
        NetLeaderboard.AddType(builder, stringType);
        NetLeaderboard.AddRecord(builder, record);

        var leaderboardOffset = NetLeaderboard.EndNetLeaderboard(builder);
        builder.Finish(NetQuantum.CreateNetQuantum(builder, AllMessages.NetLeaderboard, leaderboardOffset.Value).Value);

        var buf = builder.DataBuffer;
        var payload = buf.ToArray(buf.Position, buf.Length - buf.Position);
        return new SerializedLeaderboard(leaderboard.Time, payload);
    }
}
