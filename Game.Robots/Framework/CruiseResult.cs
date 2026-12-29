namespace Game.Robots.Framework;

using System.Numerics;

/// <summary>
/// Result of evaluating 24-ray kinematic cruise steering over a 600 ms lookahead horizon.
/// </summary>
public struct CruiseResult
{
    public Vector2 BestDirection;
    public int BestCruiseHits;
    public float SoonestThreatMs;
    public bool HasActiveBulletThreat;
    public float MaxBulletDangerOnCurrentHeading;
}
