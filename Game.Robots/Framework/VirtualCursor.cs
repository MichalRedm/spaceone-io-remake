namespace Game.Robots.Framework;

using System;
using System.Numerics;

/// <summary>
/// Simulates a human mouse cursor using shortest-arc polar interpolation so large flicks
/// never collapse through the origin (0, 0), constrained proportionally to the viewport bounds.
/// </summary>
public class VirtualCursor
{
    private const float MinPolarRadius = 140f;
    private const float MinOutputRadius = 80f;

    private readonly HumanoidBot _bot;
    private bool _isInitialized = false;
    private float _currentAngle = 0f;
    private float _currentRadius = 260f;
    private float _targetAngle = 0f;
    private float _targetRadius = 260f;
    private float _currentSpeed = 0.25f;
    private long _lastGameTime = 0;
    private float _tremorPhase = 0f;

    /// <summary>Current cursor offset relative to the bot's fleet center (Remake world units).</summary>
    public Vector2 CurrentRelativePosition { get; private set; } = new Vector2(260f, 0f);

    /// <summary>Current polar aiming angle in radians.</summary>
    public float CurrentAngle => _currentAngle;

    public VirtualCursor(HumanoidBot bot)
    {
        _bot = bot;
    }

    /// <summary>
    /// Sets a desired cursor target in absolute world coordinates (Remake units) and tracking gain per 25 ms step.
    /// </summary>
    public void SetTarget(Vector2 absoluteTarget, float speed = 0.25f)
    {
        if (!float.IsFinite(absoluteTarget.X) || !float.IsFinite(absoluteTarget.Y))
            return;

        _currentSpeed = Math.Clamp(speed, 0.01f, 1.0f);

        Vector2 relativeTarget = absoluteTarget - _bot.Position;
        if (!float.IsFinite(relativeTarget.X) || !float.IsFinite(relativeTarget.Y))
            return;

        // Proportionally clamp to physical viewport bounds so aim angle is never skewed.
        float halfWidth = Math.Max(1f, _bot.Parameters.ViewportWidth * 0.5f);
        float halfHeight = Math.Max(1f, _bot.Parameters.ViewportHeight * 0.5f);
        float scale = 1f;
        float absX = MathF.Abs(relativeTarget.X);
        float absY = MathF.Abs(relativeTarget.Y);
        if (absX > halfWidth)
            scale = MathF.Min(scale, halfWidth / absX);
        if (absY > halfHeight)
            scale = MathF.Min(scale, halfHeight / absY);
        relativeTarget *= scale;

        float distSq = relativeTarget.LengthSquared();
        if (distSq > 1e-4f)
        {
            float dist = MathF.Sqrt(distSq);
            _targetAngle = MathF.Atan2(relativeTarget.Y, relativeTarget.X);
            float maxEdgeRadius = MathF.Max(halfWidth, halfHeight);
            _targetRadius = Math.Clamp(dist, MinPolarRadius, maxEdgeRadius);
        }

        if (!_isInitialized)
        {
            _currentAngle = _targetAngle;
            _currentRadius = _targetRadius;
            CurrentRelativePosition = new Vector2(
                MathF.Cos(_currentAngle) * _currentRadius,
                MathF.Sin(_currentAngle) * _currentRadius);
            _isInitialized = true;
        }
    }

    /// <summary>Resets cursor state on respawn.</summary>
    public void Reset()
    {
        _lastGameTime = 0;
        _tremorPhase = 0f;
        _isInitialized = false;
        _currentAngle = 0f;
        _currentRadius = 260f;
        _targetAngle = 0f;
        _targetRadius = 260f;
        CurrentRelativePosition = new Vector2(260f, 0f);
    }

    /// <summary>
    /// Advances the virtual cursor along the shortest polar arc toward the active target.
    /// </summary>
    /// <param name="gameTime">Authoritative server game time in milliseconds.</param>
    public void Update(long gameTime)
    {
        if (!_isInitialized) return;

        float dt = _lastGameTime == 0 ? 40f : Math.Clamp((float)(gameTime - _lastGameTime), 0f, 250f);
        if (_lastGameTime != 0 && dt <= 0f) return;

        _tremorPhase += dt * 0.006f;

        float factor = ComputeLerpFactor(dt);
        float angleDiff = WrapAngle(_targetAngle - _currentAngle);
        _currentAngle = WrapAngle(_currentAngle + angleDiff * factor);
        _currentRadius = _currentRadius + (_targetRadius - _currentRadius) * factor;
        if (_currentRadius < MinPolarRadius)
            _currentRadius = MinPolarRadius;

        Vector2 pos = new Vector2(
            MathF.Cos(_currentAngle) * _currentRadius,
            MathF.Sin(_currentAngle) * _currentRadius);

        float tremorRadius = _bot.Parameters.CursorTremorRadius;
        if (tremorRadius > 0.5f)
        {
            Vector2 tremor = new Vector2(
                MathF.Sin(_tremorPhase * 2.3f) + MathF.Cos(_tremorPhase * 4.1f) * 0.4f,
                MathF.Cos(_tremorPhase * 1.9f) + MathF.Sin(_tremorPhase * 3.7f) * 0.4f
            ) * (tremorRadius * 0.6f);
            pos += tremor;
        }

        // Prevent tremor or extreme clamping from collapsing relative aim vector near (0, 0).
        float lenSq = pos.LengthSquared();
        if (lenSq < MinOutputRadius * MinOutputRadius)
        {
            pos = new Vector2(MathF.Cos(_currentAngle), MathF.Sin(_currentAngle)) * MinOutputRadius;
        }

        CurrentRelativePosition = pos;
        _lastGameTime = gameTime;
    }

    /// <summary>
    /// Predicts the relative cursor vector that <see cref="Update(long)"/> will transmit on this tick.
    /// </summary>
    public Vector2 PreviewRelativePosition(long gameTime)
    {
        if (!_isInitialized)
            return CurrentRelativePosition;

        float dt = _lastGameTime == 0 ? 40f : Math.Clamp((float)(gameTime - _lastGameTime), 0f, 250f);
        float factor = dt > 0f ? ComputeLerpFactor(dt) : 0f;
        float nextAngle = WrapAngle(_currentAngle + WrapAngle(_targetAngle - _currentAngle) * factor);
        float nextRadius = MathF.Max(MinPolarRadius, _currentRadius + (_targetRadius - _currentRadius) * factor);
        return new Vector2(MathF.Cos(nextAngle) * nextRadius, MathF.Sin(nextAngle) * nextRadius);
    }

    /// <summary>
    /// Checks whether the cursor angle predicted for this tick after <see cref="Update(long)"/>
    /// aligns with <paramref name="absoluteTarget"/> within <paramref name="angleTolerance"/> radians.
    /// </summary>
    public bool IsAimedAtNextTick(long gameTime, Vector2 absoluteTarget, float angleTolerance = 0.25f)
    {
        Vector2 relativeTarget = absoluteTarget - _bot.Position;
        if (!float.IsFinite(relativeTarget.X) || !float.IsFinite(relativeTarget.Y) || relativeTarget.LengthSquared() < 0.001f)
            return false;

        float dt = _lastGameTime == 0 ? 40f : Math.Clamp((float)(gameTime - _lastGameTime), 0f, 250f);
        float factor = dt > 0f ? ComputeLerpFactor(dt) : 0f;
        float nextAngle = WrapAngle(_currentAngle + WrapAngle(_targetAngle - _currentAngle) * factor);
        float targetAngle = MathF.Atan2(relativeTarget.Y, relativeTarget.X);
        return MathF.Abs(WrapAngle(targetAngle - nextAngle)) <= angleTolerance;
    }

    /// <summary>
    /// Checks whether the current cursor angle aligns with <paramref name="absoluteTarget"/>
    /// within <paramref name="angleTolerance"/> radians.
    /// </summary>
    public bool IsAimedAt(Vector2 absoluteTarget, float angleTolerance = 0.30f)
    {
        Vector2 relativeTarget = absoluteTarget - _bot.Position;
        if (!float.IsFinite(relativeTarget.X) || !float.IsFinite(relativeTarget.Y) || relativeTarget.LengthSquared() < 0.001f)
            return false;

        float targetAngle = MathF.Atan2(relativeTarget.Y, relativeTarget.X);
        float currentAngle = MathF.Atan2(CurrentRelativePosition.Y, CurrentRelativePosition.X);
        return MathF.Abs(WrapAngle(targetAngle - currentAngle)) <= angleTolerance;
    }

    /// <summary>Returns the current relative cursor vector.</summary>
    public Vector2 GetRelativePosition() => CurrentRelativePosition;

    private float ComputeLerpFactor(float dtMs)
    {
        return 1f - MathF.Pow(1f - _currentSpeed, dtMs / 25f);
    }

    private static float WrapAngle(float angle)
    {
        while (angle > MathF.PI) angle -= MathF.PI * 2f;
        while (angle < -MathF.PI) angle += MathF.PI * 2f;
        return angle;
    }
}
