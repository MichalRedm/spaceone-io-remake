namespace Game.Engine.Core;

using System.Net;

/// <summary>
/// Outcome returned by <see cref="PrivateWorldManager.TryCreate"/>.
/// </summary>
public sealed class PrivateWorldCreateResult
{
    /// <summary>True when the private world was created and registered.</summary>
    public bool Success { get; init; }

    /// <summary>HTTP status code corresponding to the outcome.</summary>
    public HttpStatusCode StatusCode { get; init; } = HttpStatusCode.OK;

    /// <summary>Human-readable error message when <see cref="Success"/> is false.</summary>
    public string Error { get; init; }

    /// <summary>Optional ETA in seconds until the earliest active private world slot may free up.</summary>
    public int? NextSlotInSeconds { get; init; }

    /// <summary>Created world instance on success.</summary>
    public World World { get; init; }

    /// <summary>Plaintext owner management token returned once to the creator.</summary>
    public string OwnerToken { get; init; }
}
