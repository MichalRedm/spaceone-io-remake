namespace Game.Robots.Framework;

using System;

/// <summary>
/// Behavioral, perceptual, and biomechanical configuration for <see cref="HumanoidBot"/>.
/// Distances are expressed in Remake world units (visible viewport is 1000 × 562.5 at 16:9),
/// angles in radians, and durations in milliseconds.
/// </summary>
public class BotParameters
{
    public bool IsCustom { get; set; } = false;

    private float _skillLevel = 0.5f;
    public float SkillLevel
    {
        get => _skillLevel;
        set
        {
            _skillLevel = Math.Clamp(value, 0f, 1f);
            if (!IsCustom) ApplySkillLevel(_skillLevel, Playstyle);
        }
    }

    private string _playstyle = "Balanced";
    public string Playstyle
    {
        get => _playstyle;
        set
        {
            _playstyle = value ?? "Balanced";
            if (!IsCustom) ApplySkillLevel(SkillLevel, _playstyle);
        }
    }

    /// <summary>Viewport aspect ratio (width / height).</summary>
    public float ScreenAspectRatio { get; set; } = 16f / 9f;

    /// <summary>Visible viewport width in Remake world units (matches client <c>zoom = 1000</c>).</summary>
    public float ViewportWidth { get; set; } = 1000f;

    /// <summary>Visible viewport height in Remake world units derived from <see cref="ViewportWidth"/> and <see cref="ScreenAspectRatio"/>.</summary>
    public float ViewportHeight => ViewportWidth / Math.Max(0.5f, ScreenAspectRatio);

    /// <summary>Desired fleet size before stopping active food farming (kills always grow unlimited).</summary>
    public int TargetFleetSize { get; set; } = 32;

    // Engage parameters (Remake world units)
    public float EngageAdvantageRatio { get; set; } = 1.5f;
    public float SafeDistance { get; set; } = 260f;
    public float PursuitDistance { get; set; } = 200f;

    // Biomechanical cursor parameters
    /// <summary>Perceptual reaction latency in milliseconds before reacting to newly spotted threats.</summary>
    public int ReactionLatencyMs { get; set; } = 150;
    public float OvershootFactor { get; set; } = 1.2f;
    public float CurveAmount { get; set; } = 0.3f;
    public float VirtualCursorSpeed { get; set; } = 10f;
    public int SaccadeDurationMs { get; set; } = 50;
    /// <summary>Exponential lerp gain per 25 ms step for aiming/dodge flicks (0.01–1.0).</summary>
    public float FlickAimSpeed { get; set; } = 0.85f;
    /// <summary>Exponential lerp gain per 25 ms step for cruising navigation (0.01–1.0).</summary>
    public float CruisingSpeed { get; set; } = 0.30f;

    // Strategy utility multipliers
    public float CruisingUtilityBase { get; set; } = 0.1f;
    public float EngageUtilityMultiplier { get; set; } = 1.6f;
    public float EscapeUtilityMultiplier { get; set; } = 1.0f;

    // Retreat & arena boundary parameters
    public float RetreatThreshold { get; set; } = 0.28f;
    public float ThreatDistanceThreshold { get; set; } = 420f;
    public int MinimumBulletsToEscape { get; set; } = 8;
    /// <summary>Margin inside <c>EffectiveWorldSize</c> treated as danger buffer (Remake units).</summary>
    public float DangerZoneBuffer { get; set; } = 240f;

    // Combat & aiming parameters
    /// <summary>Blend factor from current target position (0) to full kinematic intercept lead (1).</summary>
    public float PredictiveAimFactor { get; set; } = 0.7f;
    /// <summary>Coupling between aim direction and flight direction for beginners (0 = decoupled, 1 = coupled).</summary>
    public float AimInFlightDirectionWeight { get; set; } = 0.0f;
    /// <summary>Maximum per-flick angular aim jitter in radians.</summary>
    public float AimJitter { get; set; } = 0.04f;
    /// <summary>Probability (0–1) for beginners to briefly hesitate before firing at a target.</summary>
    public float FireHesitationChance { get; set; } = 0.0f;
    /// <summary>Maximum angular alignment error in radians allowed to pull the trigger.</summary>
    public float FiringAngleTolerance { get; set; } = 0.16f;
    /// <summary>Milliseconds before shot cooldown completes to begin pre-aiming.</summary>
    public int PreAimWindowMs { get; set; } = 70;

    // Evasion & dodging mechanics (probabilistic human perception + 24-ray rollout)
    /// <summary>Weighting of bullet danger penalty and lateral dodge preference (0–1).</summary>
    public float BulletDodgeSkill { get; set; } = 0.7f;
    /// <summary>Per-volley probability of noticing an incoming enemy volley.</summary>
    public float BulletDodgeProbability { get; set; } = 0.75f;
    /// <summary>Per-volley angular perception error in radians applied to incoming bullet trajectories.</summary>
    public float BulletDodgeAngularError { get; set; } = 0.12f;
    /// <summary>Extra safety clearance in Remake units around <c>fleetRadius + bulletRadius</c>.</summary>
    public float DodgeSafetyMargin { get; set; } = 16f;
    /// <summary>Smooth spacing and backward-kiting mastery (0–1).</summary>
    public float KitingSkill { get; set; } = 0.5f;

    // Movement & decision non-determinism
    /// <summary>Low-frequency wander angle amplitude in radians when not dodging bullets.</summary>
    public float SteeringNoiseAmplitude { get; set; } = 0.15f;
    /// <summary>Hand tremor radius in Remake units for virtual cursor output.</summary>
    public float CursorTremorRadius { get; set; } = 8f;
    /// <summary>Noise amplitude added to strategy utility evaluations.</summary>
    public float PerceptualNoise { get; set; } = 0.10f;

    // Dash / boost behavior parameters
    public bool OffensiveDashEnabled { get; set; } = true;
    public bool DefensiveDashEnabled { get; set; } = true;
    /// <summary>Smooth defensive dash readiness and cooldown scaling (0–1).</summary>
    public float DefensiveDashSkill { get; set; } = 0.5f;
    /// <summary>Smooth offensive finisher dash readiness (0–1).</summary>
    public float OffensiveDashSkill { get; set; } = 0.5f;
    /// <summary>Smooth multi-threat surround breakout dash readiness (0–1).</summary>
    public float SurroundEscapeSkill { get; set; } = 0.5f;
    /// <summary>Probability (0–1) to hesitate instead of executing a dash on a candidate tick.</summary>
    public float BoostHesitancy { get; set; } = 0.1f;
    public int MinimumShipsToOffensiveDash { get; set; } = 16;
    public int MinimumShipsToDefensiveDash { get; set; } = 6;
    /// <summary>Tendency (0–1) to travel-boost across empty space toward the leader or roam target.</summary>
    public float TravelBoostTendency { get; set; } = 0.35f;
    /// <summary>Likelihood and responsiveness (0–1) for reclaiming own abandoned ships after boosting.</summary>
    public float ReclaimAbandonedSkill { get; set; } = 0.4f;

    // Sensory & off-screen perception parameters
    public long OffscreenMemoryDurationMs { get; set; } = 3000;
    public bool TracksOffscreenBullets { get; set; } = true;

    // Leader hunt parameters
    /// <summary>Tendency (0–1) to roam and fight toward the leaderboard #1 leader arrow in FFA.</summary>
    public float LeaderHuntTendency { get; set; } = 0.72f;
    /// <summary>Deterministic seeded exception (~6% of non-KingHunter bots) that prefers roaming over leader hunting.</summary>
    public bool IsLoneWolf { get; set; } = false;

    /// <summary>Linearly interpolates between <paramref name="a"/> and <paramref name="b"/>.</summary>
    public static float Lerp(float a, float b, float t) => a + (b - a) * Math.Clamp(t, 0f, 1f);

    /// <summary>Evaluates a <c>C1</c>-smooth Hermite step from 0 to 1 over [<paramref name="edge0"/>, <paramref name="edge1"/>].</summary>
    public static float SmoothStep(float edge0, float edge1, float x)
    {
        if (MathF.Abs(edge1 - edge0) < 1e-6f)
            return x >= edge1 ? 1f : 0f;
        float t = Math.Clamp((x - edge0) / (edge1 - edge0), 0f, 1f);
        return t * t * (3f - 2f * t);
    }

    /// <summary>
    /// Maps a high-level skill level [0.0–1.0] and playstyle to smooth low-level behavioral parameters
    /// with deterministic name-seeded individuality.
    /// </summary>
    public void ApplySkillLevel(float skill, string playstyle = "Balanced", int? seed = null)
    {
        if (IsCustom) return;

        _skillLevel = Math.Clamp(skill, 0f, 1f);
        _playstyle = playstyle ?? "Balanced";

        var rand = seed.HasValue ? new Random(seed.Value) : Random.Shared;
        float Jitter(float baseVal, float variancePct)
        {
            float delta = (float)(rand.NextDouble() * 2.0 - 1.0) * variancePct;
            return baseVal * (1.0f + delta);
        }

        float s = _skillLevel;

        // 1. Aiming & Cursor Mechanics
        FlickAimSpeed = Math.Clamp(Lerp(0.14f, 0.97f, MathF.Pow(s, 0.95f)) * Jitter(1f, 0.04f), 0.12f, 0.985f);
        CruisingSpeed = Math.Clamp(Lerp(0.10f, 0.46f, s) * Jitter(1f, 0.06f), 0.08f, 0.52f);
        AimJitter = Math.Clamp(Lerp(0.42f, 0.008f, MathF.Pow(s, 0.85f)) * Jitter(1f, 0.12f), 0.006f, 0.48f);
        CursorTremorRadius = Math.Clamp(Lerp(30f, 1.0f, s) * Jitter(1f, 0.15f), 0.5f, 38f);
        PredictiveAimFactor = Math.Clamp(SmoothStep(0.08f, 0.92f, s) * Jitter(1f, 0.06f), 0f, 1f);
        AimInFlightDirectionWeight = Math.Clamp(Lerp(0.92f, 0f, SmoothStep(0.05f, 0.50f, s)) * Jitter(1f, 0.08f), 0f, 0.95f);
        FireHesitationChance = Math.Clamp(Lerp(0.55f, 0f, SmoothStep(0.05f, 0.48f, s)) * Jitter(1f, 0.12f), 0f, 0.65f);
        FiringAngleTolerance = Math.Clamp(Lerp(0.62f, 0.075f, MathF.Pow(s, 0.85f)), 0.06f, 0.68f);
        ReactionLatencyMs = (int)Math.Clamp(Jitter(Lerp(480f, 65f, MathF.Pow(s, 0.85f)), 0.08f), 50f, 560f);
        PreAimWindowMs = (int)Math.Clamp(Lerp(95f, 55f, s), 45f, 110f);
        DangerZoneBuffer = Math.Clamp(Lerp(110f, 340f, s), 90f, 380f);

        // 2. Probabilistic Bullet Dodging
        BulletDodgeProbability = Math.Clamp(Lerp(0.10f, 0.995f, MathF.Pow(s, 0.72f)) * Jitter(1f, 0.04f), 0.08f, 0.995f);
        BulletDodgeAngularError = Math.Clamp(Lerp(0.68f, 0.015f, MathF.Pow(s, 0.90f)) * Jitter(1f, 0.08f), 0.01f, 0.75f);
        BulletDodgeSkill = Math.Clamp(Lerp(0.10f, 1.0f, MathF.Pow(s, 0.85f)), 0.08f, 1.0f);
        DodgeSafetyMargin = Math.Clamp(Lerp(6f, 26f, SmoothStep(0.20f, 0.90f, s)), 4f, 30f);

        // 3. Movement & Strategy Noise
        SteeringNoiseAmplitude = Math.Clamp(Lerp(0.46f, 0.04f, s) * Jitter(1f, 0.10f), 0.02f, 0.55f);
        PerceptualNoise = Math.Clamp(Lerp(0.32f, 0.01f, s), 0.005f, 0.36f);

        // 4. Smooth Dash & Travel-Boost Mechanics (avoids reckless small-fleet splits)
        DefensiveDashSkill = SmoothStep(0.26f, 0.85f, s);
        OffensiveDashSkill = SmoothStep(0.48f, 0.92f, s);
        SurroundEscapeSkill = SmoothStep(0.32f, 0.88f, s);
        DefensiveDashEnabled = s >= 0.28f && (s >= 0.45f || rand.NextDouble() < SmoothStep(0.28f, 0.45f, s));
        OffensiveDashEnabled = s >= 0.50f && (s >= 0.68f || rand.NextDouble() < SmoothStep(0.50f, 0.68f, s));
        BoostHesitancy = Math.Clamp(Lerp(0.75f, 0.02f, SmoothStep(0.15f, 0.85f, s)), 0.01f, 0.85f);
        MinimumShipsToDefensiveDash = (int)Math.Round(Lerp(10f, 4f, SmoothStep(0.25f, 0.90f, s)));
        MinimumShipsToOffensiveDash = (int)Math.Round(Lerp(22f, 14f, SmoothStep(0.45f, 0.95f, s)));
        TravelBoostTendency = Math.Clamp(SmoothStep(0.42f, 0.88f, s) * 0.85f * Jitter(1f, 0.12f), 0f, 0.92f);
        ReclaimAbandonedSkill = Math.Clamp(SmoothStep(0.40f, 0.85f, s) * Jitter(1f, 0.08f), 0f, 1.0f);

        // 5. Off-Screen Perception & Healthy Fleet Size Targets
        OffscreenMemoryDurationMs = (long)Math.Clamp(Jitter(Lerp(400f, 4800f, SmoothStep(0.10f, 0.85f, s)), 0.12f), 250f, 6000f);
        TracksOffscreenBullets = s >= 0.35f && (s >= 0.55f || rand.NextDouble() < SmoothStep(0.35f, 0.55f, s));
        // Keep pros farming to healthy 36–42 ship fleets (kills grow unlimited beyond target)
        TargetFleetSize = (int)Math.Clamp(Jitter(Lerp(32f, 42f, s), 0.14f), 24f, 58f);

        // 6. Kiting & Retreat Thresholds
        KitingSkill = SmoothStep(0.15f, 0.90f, s);
        RetreatThreshold = Math.Clamp(Lerp(0.42f, 0.18f, SmoothStep(0.10f, 0.85f, s)), 0.15f, 0.50f);

        // 7. Playstyle Archetypes & Leader Hunting
        IsLoneWolf = !_playstyle.Equals("KingHunter", StringComparison.OrdinalIgnoreCase) && rand.NextDouble() < 0.06;

        switch (_playstyle.ToLowerInvariant())
        {
            case "aggressive":
            case "hunter":
                EngageAdvantageRatio = Jitter(1.1f, 0.08f);
                SafeDistance = Jitter(220f, 0.08f);
                PursuitDistance = Jitter(165f, 0.08f);
                LeaderHuntTendency = IsLoneWolf ? 0.18f : Math.Clamp(Jitter(0.90f, 0.06f), 0.78f, 0.98f);
                TargetFleetSize = Math.Max(22, TargetFleetSize - 3);
                FlickAimSpeed = Math.Clamp(FlickAimSpeed * 1.04f, 0.12f, 0.985f);
                break;

            case "cautious":
            case "farmer":
                EngageAdvantageRatio = Jitter(1.8f, 0.08f);
                SafeDistance = Jitter(310f, 0.08f);
                PursuitDistance = Jitter(235f, 0.08f);
                DefensiveDashEnabled = s >= 0.24f;
                LeaderHuntTendency = IsLoneWolf ? 0.10f : Math.Clamp(Jitter(0.55f, 0.10f), 0.38f, 0.72f);
                TargetFleetSize += 8;
                break;

            case "kinghunter":
                EngageAdvantageRatio = Jitter(1.25f, 0.08f);
                SafeDistance = Jitter(245f, 0.08f);
                PursuitDistance = Jitter(185f, 0.08f);
                LeaderHuntTendency = Math.Clamp(Jitter(0.97f, 0.03f), 0.92f, 1.0f);
                break;

            case "swarm":
                EngageAdvantageRatio = Jitter(1.4f, 0.08f);
                SafeDistance = Jitter(285f, 0.08f);
                PursuitDistance = Jitter(215f, 0.08f);
                TargetFleetSize = Math.Max(42, (int)Jitter(52f, 0.12f));
                LeaderHuntTendency = IsLoneWolf ? 0.12f : Math.Clamp(Jitter(0.68f, 0.09f), 0.52f, 0.82f);
                break;

            case "balanced":
            default:
                EngageAdvantageRatio = Jitter(1.45f, 0.08f);
                SafeDistance = Jitter(255f, 0.08f);
                PursuitDistance = Jitter(195f, 0.08f);
                LeaderHuntTendency = IsLoneWolf ? 0.15f : Math.Clamp(Jitter(0.82f, 0.07f), 0.68f, 0.94f);
                break;
        }
    }
}
