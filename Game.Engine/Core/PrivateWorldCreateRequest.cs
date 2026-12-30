namespace Game.Engine.Core;

/// <summary>
/// Strict client request DTO for creating a temporary private world.
/// Never deserialize untrusted payloads directly into <see cref="Game.API.Common.Models.Hook"/>.
/// </summary>
public sealed class PrivateWorldCreateRequest
{
    /// <summary>Game mode key: <c>ffa</c>, <c>duel</c>, <c>team</c>, or <c>ctf</c>.</summary>
    public string Mode { get; set; }

    /// <summary>Arena size preset: <c>small</c>, <c>medium</c>, <c>large</c>, or <c>dynamic</c> (FFA only).</summary>
    public string Size { get; set; }

    /// <summary>Maximum arena lifetime in minutes: 30, 60, 120, or 240.</summary>
    public int DurationMinutes { get; set; } = 60;

    /// <summary>Bot count preset: 0, 3, or 6 (ignored/forced to 0 for Team and CTF).</summary>
    public int Bots { get; set; } = 0;

    /// <summary>Optional display name (trimmed, control characters removed, max 24 characters).</summary>
    public string Name { get; set; }
}
