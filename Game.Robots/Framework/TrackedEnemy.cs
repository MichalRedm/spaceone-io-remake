namespace Game.Robots.Framework;

using Game.API.Common;
using System.Numerics;

/// <summary>
/// Decaying belief state representing an opponent fleet seen in viewport or inferred from incoming fire.
/// </summary>
public class TrackedEnemy
{
    public uint FleetID { get; set; }
    public Vector2 EstimatedPosition { get; set; }
    public Vector2 EstimatedVelocity { get; set; }
    public long LastSeenTime { get; set; }
    /// <summary>Tracking confidence from 1.0 (directly visible) decaying toward 0.0 off-screen.</summary>
    public float Certainty { get; set; } = 1.0f;
    public bool IsDirectlyVisible { get; set; } = true;
    public int ShipCount { get; set; } = 1;
    public string Name { get; set; }
    public Sprites Sprite { get; set; }
    public string Color { get; set; }
}
