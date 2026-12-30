namespace Game.Engine.Core;

using System;
using System.Security.Cryptography;
using System.Text;

/// <summary>
/// Tracks ownership credentials, occupancy, and dual expiration deadlines for a temporary private world.
/// All public methods are thread-safe.
/// </summary>
public sealed class PrivateWorldMetadata
{
    private readonly object _syncLock = new();
    private readonly byte[] _ownerTokenHash;
    private DateTimeOffset? _emptySinceUtc;
    private bool _warningSent;
    private bool _collapseStarted;
    private DateTimeOffset? _collapseDeadlineUtc;

    /// <summary>Client IP address that created this private world.</summary>
    public string CreatorIp { get; }

    /// <summary>UTC timestamp when the world was created.</summary>
    public DateTimeOffset CreatedAtUtc { get; }

    /// <summary>Hard UTC expiration timestamp regardless of occupancy.</summary>
    public DateTimeOffset MaxExpiresAtUtc { get; }

    /// <summary>Maximum allowed idle duration with zero human players, in seconds.</summary>
    public int IdleTimeoutSeconds { get; }

    /// <summary>Selected maximum lifetime preset, in minutes.</summary>
    public int MaxDurationMinutes { get; }

    /// <summary>
    /// Initializes private world metadata. The world starts marked empty at <paramref name="createdAtUtc"/>.
    /// </summary>
    public PrivateWorldMetadata(
        string ownerToken,
        string creatorIp,
        DateTimeOffset createdAtUtc,
        int maxDurationMinutes,
        int idleTimeoutSeconds)
    {
        if (string.IsNullOrEmpty(ownerToken))
            throw new ArgumentException("Owner token must not be empty.", nameof(ownerToken));

        _ownerTokenHash = SHA256.HashData(Encoding.UTF8.GetBytes(ownerToken));
        CreatorIp = creatorIp ?? string.Empty;
        CreatedAtUtc = createdAtUtc;
        MaxDurationMinutes = maxDurationMinutes;
        MaxExpiresAtUtc = createdAtUtc.AddMinutes(maxDurationMinutes);
        IdleTimeoutSeconds = idleTimeoutSeconds;
        _emptySinceUtc = createdAtUtc;
    }

    /// <summary>
    /// Verifies a supplied plaintext owner token in constant time against the stored SHA-256 hash.
    /// </summary>
    public bool VerifyOwnerToken(string token)
    {
        if (string.IsNullOrWhiteSpace(token))
            return false;

        byte[] candidateHash = SHA256.HashData(Encoding.UTF8.GetBytes(token.Trim()));
        return CryptographicOperations.FixedTimeEquals(candidateHash, _ownerTokenHash);
    }

    /// <summary>
    /// Updates the empty-state tracking timestamp from the current active human player count.
    /// </summary>
    public void UpdateOccupancy(int humanCount, DateTimeOffset nowUtc)
    {
        lock (_syncLock)
        {
            if (humanCount > 0)
            {
                _emptySinceUtc = null;
            }
            else if (_emptySinceUtc == null)
            {
                _emptySinceUtc = nowUtc;
            }
        }
    }

    /// <summary>Returns true when the world is currently marked empty (no connected humans).</summary>
    public bool IsEmpty
    {
        get
        {
            lock (_syncLock)
            {
                return _emptySinceUtc != null;
            }
        }
    }

    /// <summary>Returns remaining seconds until the hard max lifetime expires (clamped to >= 0).</summary>
    public int GetRemainingSeconds(DateTimeOffset nowUtc)
    {
        double remaining = (MaxExpiresAtUtc - nowUtc).TotalSeconds;
        return remaining <= 0 ? 0 : (int)Math.Ceiling(remaining);
    }

    /// <summary>
    /// Returns remaining seconds until the idle timeout expires when empty, or null if occupied.
    /// </summary>
    public int? GetEmptyRemainingSeconds(DateTimeOffset nowUtc)
    {
        lock (_syncLock)
        {
            if (_emptySinceUtc == null)
                return null;

            double remaining = (_emptySinceUtc.Value.AddSeconds(IdleTimeoutSeconds) - nowUtc).TotalSeconds;
            return remaining <= 0 ? 0 : (int)Math.Ceiling(remaining);
        }
    }

    /// <summary>
    /// Returns the earliest remaining seconds until closure (minimum of max lifetime and idle timeout).
    /// </summary>
    public int GetEffectiveRemainingSeconds(DateTimeOffset nowUtc)
    {
        int maxRemaining = GetRemainingSeconds(nowUtc);
        int? emptyRemaining = GetEmptyRemainingSeconds(nowUtc);
        return emptyRemaining.HasValue ? Math.Min(maxRemaining, emptyRemaining.Value) : maxRemaining;
    }

    /// <summary>Returns true when the 60s closing warning has already been broadcast.</summary>
    public bool CollapseStarted
    {
        get
        {
            lock (_syncLock)
            {
                return _collapseStarted;
            }
        }
    }

    /// <summary>Atomically marks the closing warning as sent. Returns true only on the first call.</summary>
    public bool TryMarkWarningSent()
    {
        lock (_syncLock)
        {
            if (_warningSent)
                return false;
            _warningSent = true;
            return true;
        }
    }

    /// <summary>
    /// Atomically transitions the arena into its final collapsing grace period.
    /// Returns true only on the first call.
    /// </summary>
    public bool TryBeginCollapse(DateTimeOffset nowUtc, int graceSeconds = 3)
    {
        lock (_syncLock)
        {
            if (_collapseStarted)
                return false;
            _collapseStarted = true;
            _collapseDeadlineUtc = nowUtc.AddSeconds(Math.Max(1, graceSeconds));
            return true;
        }
    }

    /// <summary>Returns true when either the collapse grace deadline or lifetime/idle timeout has elapsed.</summary>
    public bool IsExpired(DateTimeOffset nowUtc)
    {
        lock (_syncLock)
        {
            if (_collapseDeadlineUtc.HasValue)
                return nowUtc >= _collapseDeadlineUtc.Value;
        }
        return GetEffectiveRemainingSeconds(nowUtc) <= 0;
    }
}
