namespace Game.Robots.Framework;

using Game.API.Common;
using System;
using System.Collections.Generic;
using System.Numerics;

/// <summary>
/// Maintains a decaying belief state for enemies seen inside the bot's viewport
/// or inferred from incoming off-screen enemy bullets.
/// </summary>
public class OffScreenTracker
{
    private const float DirectVisibilityMargin = 45f;
    private const float BulletOriginBacktrackDist = 360f;

    private readonly HumanoidBot _bot;
    private readonly Dictionary<uint, TrackedEnemy> _tracked = new();
    private readonly List<uint> _toRemove = new();
    private long _lastUpdateTime = 0;

    /// <summary>Zero-allocation struct-enumerable view over tracked enemies.</summary>
    public Dictionary<uint, TrackedEnemy>.ValueCollection TrackedEnemies => _tracked.Values;

    public OffScreenTracker(HumanoidBot bot)
    {
        _bot = bot;
    }

    public TrackedEnemy Get(uint fleetID)
    {
        _tracked.TryGetValue(fleetID, out var enemy);
        return enemy;
    }

    /// <summary>Updates visible enemies, extrapolates off-screen positions, and backtracks incoming bullets.</summary>
    public void Update(long gameTime)
    {
        float dt = _lastUpdateTime == 0 ? 0f : Math.Clamp((float)(gameTime - _lastUpdateTime), 0f, 250f);
        _lastUpdateTime = gameTime;

        // 1. Direct sensory updates for enemies currently visible in the true 1000 × 562.5 viewport.
        var others = _bot.SensorFleets.Others;
        for (int i = 0; i < others.Count; i++)
        {
            var enemy = others[i];
            bool inViewport = _bot.IsPointInViewport(enemy.Center, margin: DirectVisibilityMargin);

            if (inViewport)
            {
                if (!_tracked.TryGetValue(enemy.ID, out var tracked))
                {
                    tracked = new TrackedEnemy { FleetID = enemy.ID };
                    _tracked[enemy.ID] = tracked;
                }

                tracked.EstimatedPosition = enemy.Center;
                tracked.EstimatedVelocity = enemy.Momentum;
                tracked.Certainty = 1.0f;
                tracked.LastSeenTime = gameTime;
                tracked.IsDirectlyVisible = true;
                tracked.ShipCount = enemy.Ships.Count;
                tracked.Name = enemy.Name;
                tracked.Sprite = enemy.Sprite;
                tracked.Color = enemy.Color;
            }
            else if (_tracked.TryGetValue(enemy.ID, out var tracked))
            {
                tracked.IsDirectlyVisible = false;
                if (dt > 0f)
                {
                    tracked.EstimatedPosition += tracked.EstimatedVelocity * dt;
                    tracked.EstimatedPosition = _bot.ClampToSafePlayableArea(tracked.EstimatedPosition);
                }

                long age = gameTime - tracked.LastSeenTime;
                if (_bot.Parameters.OffscreenMemoryDurationMs <= 0)
                    tracked.Certainty = 0f;
                else
                    tracked.Certainty = MathF.Max(0f, 1.0f - ((float)age / _bot.Parameters.OffscreenMemoryDurationMs));
            }
        }

        // 2. Incoming bullet backtracking for off-screen shooters (calibrated to Remake units).
        if (_bot.Parameters.TracksOffscreenBullets)
        {
            var bullets = _bot.SensorBullets.VisibleBullets;
            for (int i = 0; i < bullets.Count; i++)
            {
                var b = bullets[i];
                if (b.Group == null || b.Group.Owner == _bot.FleetID || b.Group.Owner == 0)
                    continue;

                uint ownerId = b.Group.Owner;
                if (_tracked.TryGetValue(ownerId, out var existing) && existing.IsDirectlyVisible)
                    continue;

                if (b.Momentum.LengthSquared() > 1e-6f && float.IsFinite(b.Momentum.X) && float.IsFinite(b.Momentum.Y))
                {
                    var dir = Vector2.Normalize(b.Momentum);
                    var estimatedOrigin = _bot.ClampToSafePlayableArea(b.Position - dir * BulletOriginBacktrackDist);

                    if (existing != null)
                    {
                        existing.EstimatedPosition = Vector2.Lerp(existing.EstimatedPosition, estimatedOrigin, 0.4f);
                        existing.Certainty = MathF.Max(existing.Certainty, 0.75f);
                        existing.LastSeenTime = gameTime;
                        existing.IsDirectlyVisible = false;
                    }
                    else
                    {
                        _tracked[ownerId] = new TrackedEnemy
                        {
                            FleetID = ownerId,
                            EstimatedPosition = estimatedOrigin,
                            EstimatedVelocity = Vector2.Zero,
                            Certainty = 0.65f,
                            LastSeenTime = gameTime,
                            IsDirectlyVisible = false,
                            ShipCount = 8
                        };
                    }
                }
            }
        }

        // 3. Prune expired tracked enemies (reusable buffer, zero allocation).
        _toRemove.Clear();
        foreach (var kvp in _tracked)
        {
            var enemy = kvp.Value;
            long age = gameTime - enemy.LastSeenTime;
            if (enemy.Certainty <= 0.01f || age > _bot.Parameters.OffscreenMemoryDurationMs)
                _toRemove.Add(kvp.Key);
        }

        for (int i = 0; i < _toRemove.Count; i++)
        {
            _tracked.Remove(_toRemove[i]);
        }
    }

    public void Clear()
    {
        _tracked.Clear();
        _toRemove.Clear();
        _lastUpdateTime = 0;
    }
}
