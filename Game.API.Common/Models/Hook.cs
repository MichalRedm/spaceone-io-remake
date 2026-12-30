namespace Game.API.Common.Models
{
    using Game.API.Common;
    using System.Numerics;

    public class Hook
    {
        public static Hook Default
        {
            get
            {
                return new Hook
                {
                    WorldSize = 1500, // restored default
                    WorldResizeEnabled = false,
                    WorldSizeBasic = 1500,
                    WorldSizeMax = 0,
                    WorldSizeDeltaPerPlayer = 400,
                    WorldResizeSpeed = 5,
                    WorldMinPlayersToResize = 4,
                    
                    // sizes
                    BulletSize = 5,

                    EarnedShipDelay = 0,
                    MutualDestructionCooldown = 100,

                    ShipAddRadius = 3,
                    ShipAddMomentumMultiplier = 0.05f,
                    ShipSpawnCatchupMultiplier = 1.0f,
                    ShipSpawnRampTicks = 7,
                    ShipSpawnRampDecay = 0.56f,
                    ShipSpawnSettledPushScale = 0.0f,
                    ShipSpawnForwardLead = 1.70f,

                    // Empirical unbiased |dx|/5 cruise fit across 17 archived Spaceone.io recordings:
                    // N=1..3 empirical medians; N=4..100 shifted power law V(N) = 19.2263 * (N + 1.70)^(-0.2653)
                    BaseThrust = new[] {
                        0.000f, // 0 size
                        14.430f, 14.190f, 13.000f, 12.116f, 11.607f, 11.187f, 10.830f, 10.522f, 10.252f, 10.012f, // 1 - 10 size
                        9.796f, 9.601f, 9.423f, 9.260f, 9.110f, 8.970f, 8.840f, 8.719f, 8.605f, 8.498f, // 11 - 20 size
                        8.397f, 8.302f, 8.211f, 8.125f, 8.043f, 7.965f, 7.891f, 7.819f, 7.751f, 7.685f, // 21 - 30 size
                        7.622f, 7.562f, 7.503f, 7.447f, 7.392f, 7.340f, 7.289f, 7.240f, 7.192f, 7.146f, // 31 - 40 size
                        7.101f, 7.058f, 7.016f, 6.975f, 6.935f, 6.896f, 6.858f, 6.821f, 6.785f, 6.750f, // 41 - 50 size
                        6.716f, 6.682f, 6.650f, 6.618f, 6.587f, 6.556f, 6.526f, 6.497f, 6.469f, 6.441f, // 51 - 60 size
                        6.413f, 6.386f, 6.360f, 6.334f, 6.309f, 6.284f, 6.260f, 6.236f, 6.212f, 6.189f, // 61 - 70 size
                        6.166f, 6.144f, 6.122f, 6.101f, 6.079f, 6.059f, 6.038f, 6.018f, 5.998f, 5.978f, // 71 - 80 size
                        5.959f, 5.940f, 5.921f, 5.903f, 5.885f, 5.867f, 5.849f, 5.832f, 5.815f, 5.798f, // 81 - 90 size
                        5.781f, 5.765f, 5.749f, 5.733f, 5.717f, 5.701f, 5.686f, 5.671f, 5.656f, 5.641f // 91 - 100 size
                    },
                    BaseThrustConverter = 0.0020032f,
                    MaxMomentumCoefficient = 6.5f,

                    KinematicMovement = true,
                    TurnRate = 0.150f,
                    TurnRateMulti = 0.315f,
                    TurnRateRampHalfN = 1.5f,
                    SpeedDip = 0.300f,
                    BoostTurnRate = 0.040f,
                    BoostTurnRateMulti = 0.084f,
                    BoostPeakBase = 56.50f,
                    BoostPeakSlope = 5.99f,
                    BoostPeakExponent = 0.195f,
                    BoostSustainRatio = 0.735f,
                    BoostDecelExponent = 1.35f,
                    BoostImmediateSurge = true,
                    BoostSplitUseAimProjection = true,

                    DragAbandoned = 0.975f,

                    BoomDrag = 0.92f,
                    BoomLife = 500,

                    BoostCooldownTimeM = 0.0f,
                    BoostCooldownTimeB = 1000.0f,

                    BoostSpeed = 0f,
                    BoostDuration2 = 1000,
                    BoostDuration = 1000,

                    AbandonBuffer = 120,
                    AbandonNoiseVelocity = 0.033f,
                    AbandonNoiseLateralRatio = 0.48f,
                    AbandonNoiseRotation = 0.0004f,
                    AbandonedShipLifespan = 0,

                    ShotCooldownTimeBotM = 22,
                    ShotCooldownTimeBotB = 1100,

                    // Empirical original server bullet velocity law across 17 archived Spaceone.io recordings
                    // (89,059 fresh bullets + 822 multi-packet tracks): V_bullet(N) = round(45 * N^-0.32) orig px/tick.
                    // Paired with unity ShotThrustConverter = 0.0013021f and BulletLifeTable[N] for strictly monotonic range.
                    ShotThrust = new[] {
                        0.0f, // 0 size
                        45.0f, 36.0f, 32.0f, 29.0f, 27.0f, 25.0f, 24.0f, 23.0f, 22.0f, 22.0f, // 1 - 10 size
                        21.0f, 20.0f, 20.0f, 19.0f, 19.0f, 19.0f, 18.0f, 18.0f, 18.0f, 17.0f, // 11 - 20 size
                        17.0f, 17.0f, 16.0f, 16.0f, 16.0f, 16.0f, 16.0f, 15.0f, 15.0f, 15.0f, // 21 - 30 size
                        15.0f, 15.0f, 15.0f, 15.0f, 14.0f, 14.0f, 14.0f, 14.0f, 14.0f, 14.0f, // 31 - 40 size
                        14.0f, 14.0f, 14.0f, 13.0f, 13.0f, 13.0f, 13.0f, 13.0f, 13.0f, 13.0f, // 41 - 50 size
                        13.0f, 13.0f, 13.0f, 13.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, // 51 - 60 size
                        12.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, 12.0f, // 61 - 70 size
                        12.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, // 71 - 80 size
                        11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, 11.0f, // 81 - 90 size
                        11.0f, 11.0f, 11.0f, 11.0f, 10.0f, 10.0f, 10.0f, 10.0f, 10.0f, 10.0f  // 91 - 100 size
                    },
                    ShotThrustConverter = 0.0013021f,

                    HealthHitCost = 100,
                    HealthRegenerationPerFrame = 0.0f,
                    MaxHealth = 100,

                    MaxHealthBot = 50,
                    BulletLife = 1560,
                    
                    BulletLifeB = 1985,
                    BulletLifeM = 25,
                    BulletLifeTable = new[] {
                        0, 1560, 1760, 1840, 1960, 2040, 2160, 2160, 2240, 2280,     // 0 - 9 size
                        2240, 2320, 2400, 2400, 2480, 2440, 2440, 2560, 2520, 2520,  // 10 - 19 size
                        2640, 2600, 2600, 2720, 2720, 2680, 2680, 2680, 2840, 2800,  // 20 - 29 size
                        2800, 2800, 2760, 2760, 2760, 2920, 2920, 2920, 2880, 2880,  // 30 - 39 size
                        2880, 2880, 2840, 2840, 3040, 3040, 3040, 3040, 3000, 3000,  // 40 - 49 size
                        3000, 3040, 3040, 3040, 3040, 3080, 3080, 3080, 3080, 3120,  // 50 - 59 size
                        3120, 3120, 3120, 3120, 3160, 3160, 3160, 3160, 3160, 3200,  // 60 - 69 size
                        3200, 3200, 3200, 3200, 3240, 3240, 3240, 3240, 3240, 3240,  // 70 - 79 size
                        3280, 3280, 3280, 3280, 3280, 3280, 3320, 3320, 3320, 3320,  // 80 - 89 size
                        3320, 3320, 3320, 3360, 3360, 3360, 3360, 3360, 3360, 3400,  // 90 - 99 size
                        3400                                                         // 100 size
                    },
                    
                    BotPerXPoints = 500,
                    BotBase = 0,
                    BotRespawnDelay = 10000,
                    BotMaxRespawnDelay = 60000,

                    StepTime = 40,

                    Obstacles = 0, // ignored if WorldResizeEnabled = true
                    ObstaclesMultiplier = 0.0005, // used when WorldResizeEnabled = true
                    ObstacleMaxMomentum = 0.1f,
                    ObstacleMaxMomentumWeatherMultiplier = 1.0f,
                    ObstacleMinSize = 300,
                    ObstacleMaxSize = 600,
                    ObstacleBorderBuffer = 1000,

                    TeamMode = false,
                    CTFMode = false,
                    CTFCarryBurden = 0.2f,
                    CTFSpawnDistance = 1200,

                    BotHellMode = false,
                    BotHellMinBots = 3,
                    BotHellMaxBotsPerPlayer = 18,
                    BotHellRampUpDelay = 2500,
                    BotHellRampDownDelay = 3500,
                    BotSpawnStepDelay = 1200,
                    BotRetireStepDelay = 4000,

                    SpawnShipCount = 3,
                    SpawnInvulnerabilityTime = 3000,
                    InvulnerabilityBlinkPeriod = 250,

                    // Food settings
                    Food = 180,
                    FoodDensity = 1.5,
                    FoodSpeed = 1.0f,
                    FoodSpeedRange = 0.2f,
                    FoodSectorSize = 1000f,
                    FoodSelectionPressure = 1.5f,

                    FlockContinuousSolver = true,
                    FlockSolidDiameter = 15.2f,
                    FlockPushStiffness = 0.35f,
                    FlockContactDamping = 0.15f,
                    FlockAlignmentWeight = 0.20f,
                    FlockAlignmentRadius = 23.4f,
                    FlockCohesionDistance = 18.0f,
                    FlockCohesionWeight = 0.030f,
                    FlockRelaxationIterations = 2,
                    FlockVelocityCoupling = 1.0f,
                    FlockVelocityDamping = 0.55f,
                    FlockMaxImpulseRatio = 0.40f,
                    FlockCursorCompactionRadius = 37.5f,
                    FlockCursorPullStrength = 0.25f,
                    FlockSteeringFadeRadius = 62.5f,
                    FlockMaxConvergenceAngle = 0.015f,
                    
                    OutOfBoundsDecayStart = 3000,
                    OutOfBoundsDecayInterval = 2000,
                    OutOfBoundsDecayIntervalMin = 300,
                    OutOfBoundsDecayIntervalMax = 2000,
                    OutOfBoundsDeathLine = 750,

                    SpawnLocationMode = "QuietSpot", // Corners, QuietSpot, Static
                    SpawnLocation = Vector2.Zero,

                    PointsPerKillShip = 1,
                    PointsPerUniverseDeath = -1,
                    PointsMultiplierDeath = 0.5f,
                    PointsPerKillFleet = 55, // to resolve some problems in Worlds.cs
                    PointsPerKillFleetMax = 55,
                    PointsPerKillFleetStep = 5,
                    PointsPerKillFleetPerStep = 50,

                    PlayerCountGracePeriodMS = 15000,

                    AllowedColors = AllColors,
                    Name = "FFA",

                    LeaderboardRefresh = 30,

                    MaxNameLength = 15,
                    
                    PrecisionBullets = true,
                    PrecisionBulletsMinimumRange = 16384f,
                };
            }
        }


        public int WorldSize { get; set; }
        public bool WorldResizeEnabled { get; set; }
        public int WorldResizeSpeed { get; set; }
        public int WorldSizeBasic { get; set; }
        public int WorldSizeMax { get; set; } = 0;
        public int WorldSizeDeltaPerPlayer { get; set; }
        public int WorldMinPlayersToResize { get; set; }
        
        public int BulletSize { get; set; }

        public int ShipAddRadius { get; set; }
        public float ShipAddMomentumMultiplier { get; set; }
        public float ShipSpawnCatchupMultiplier { get; set; }
        public int ShipSpawnRampTicks { get; set; }
        public float ShipSpawnRampDecay { get; set; }
        public float ShipSpawnSettledPushScale { get; set; }
        public float ShipSpawnForwardLead { get; set; }

        public float[] BaseThrust { get; set; }
        public float BaseThrustConverter { get; set; }
        public float MaxMomentumCoefficient { get; set; }

        public float BoostCooldownTimeM { get; set; }
        public float BoostCooldownTimeB { get; set; }

        public int BoostDuration { get; set; }
        public int BoostDuration2 { get; set; }
        public float BoostSpeed { get; set; }

        public float DragAbandoned { get; set; }

        public bool KinematicMovement { get; set; } = true;
        public float TurnRate { get; set; } = 0.150f;
        public float TurnRateMulti { get; set; } = 0.315f;
        public float TurnRateRampHalfN { get; set; } = 1.5f;
        public float SpeedDip { get; set; } = 0.300f;
        public float BoostTurnRate { get; set; } = 0.040f;
        /// <summary>Asymptotic large-fleet boost turn rate (rad/tick) reached via the same hyperbolic ramp as <see cref="TurnRateMulti"/>.</summary>
        public float BoostTurnRateMulti { get; set; } = 0.084f;
        public float BoostPeakBase { get; set; } = 56.50f;
        /// <summary>Legacy logarithmic slope used only when <see cref="BoostPeakExponent"/> &lt;= 0.</summary>
        public float BoostPeakSlope { get; set; } = 5.99f;
        /// <summary>Power-law exponent in <c>BoostPeakBase * N^(-BoostPeakExponent)</c>. Values &lt;= 0 fall back to legacy logarithmic formula.</summary>
        public float BoostPeakExponent { get; set; } = 0.195f;
        /// <summary>Fraction of peak boost speed held during Phase 2 sustained jet burn.</summary>
        public float BoostSustainRatio { get; set; } = 0.735f;
        /// <summary>Convexity exponent for Phase 3 boost deceleration: <c>(1 - progress)^BoostDecelExponent</c>.</summary>
        public float BoostDecelExponent { get; set; } = 1.35f;
        /// <summary>When true, Phase 1 boost ramps immediately on click tick k=0 via <c>(tBoost + 1) / 5</c> matching original <c>Cell.cpp</c> (<c>ACCELERATION_END = MAX_DASH_TICKS / 5</c>).</summary>
        public bool BoostImmediateSurge { get; set; } = true;
        /// <summary>When true, boost splits abandon the rearmost <c>floor(N/2)</c> ships along the unit aim ray (Idea 2 half-space projection). When false, uses legacy Euclidean distance from <c>FleetCenter + AimTarget</c>.</summary>
        public bool BoostSplitUseAimProjection { get; set; } = true;


        public int BoomLife { get; set; }
        public float BoomDrag { get; set; }

        public int PointsPerKillShip { get; set; }
        public int PointsPerUniverseDeath { get; set; }
        public float PointsMultiplierDeath { get; set; }
        public int PointsPerKillFleet { get; set; }
        public int PointsPerKillFleetMax { get; set; }
        public int PointsPerKillFleetStep { get; set; }
        public float PointsPerKillFleetPerStep { get; set; }

        public int HealthHitCost { get; set; }
        public float HealthRegenerationPerFrame { get; set; }

        public int SpawnShipCount { get; set; }

        public float ShotCooldownTimeBotM { get; set; }
        public float ShotCooldownTimeBotB { get; set; }

        public float[] ShotThrust { get; set; }
        public float ShotThrustConverter { get; set; }

        public int MaxHealth { get; set; }
        public int MaxHealthBot { get; set; }
        public float PrecisionBulletsNoise { get; set; }
        public bool PrecisionBullets { get; set; }
        public float PrecisionBulletsMinimumRange { get; set; }

        public int BulletLife { get; set; }
        public int BulletLifeB { get; set; }
        public int BulletLifeM { get; set; }
        public int[] BulletLifeTable { get; set; }
        public int BotBase { get; set; }
        public int BotPerXPoints { get; set; }

        public int Obstacles { get; set; }

        public double ObstaclesMultiplier { get; set; }
        public float ObstacleMaxMomentum { get; set; }
        public int ObstacleMinSize { get; set; }
        public int ObstacleMaxSize { get; set; }
        public float ObstacleMaxMomentumWeatherMultiplier { get; set; }
        public int ObstacleBorderBuffer { get; set; }

        public bool TeamMode { get; set; }
        public bool CTFMode { get; set; }
        public float CTFCarryBurden { get; set; }
        public int CTFSpawnDistance { get; set; }
        public bool BotHellMode { get; set; }
        public int BotHellMinBots { get; set; } = 3;
        public int BotHellMaxBotsPerPlayer { get; set; } = 18;
        public int BotHellRampUpDelay { get; set; } = 2500;
        public int BotHellRampDownDelay { get; set; } = 3500;
        public int BotSpawnStepDelay { get; set; } = 1200;
        public int BotRetireStepDelay { get; set; } = 4000;

        public int LeaderboardRefresh { get; set; }

        public int Food { get; set; } = 0;
        public double FoodDensity { get; set; } = 1.5;
        public float FoodSpeed { get; set; } = 1.0f;
        public float FoodSpeedRange { get; set; } = 0.2f;
        public float FoodSectorSize { get; set; } = 1000f;
        public float FoodSelectionPressure { get; set; } = 1.5f;

        /// <summary>When true and velocity coupling is active, uses the single-pass momentum-conserving continuous swarm solver; otherwise uses legacy multi-iteration PBD.</summary>
        public bool FlockContinuousSolver { get; set; } = true;
        public float FlockSolidDiameter { get; set; } = 15.2f;
        public float FlockPushStiffness { get; set; } = 0.35f;
        /// <summary>Dimensionless radial contact dashpot damping opposing closing velocity inside <see cref="FlockSolidDiameter"/> (clamped to [0, 1]). Applied symmetrically to both ships in a pair, so total closing velocity removed per tick is <c>2 * d</c> (0.15 removes 30%/tick).</summary>
        public float FlockContactDamping { get; set; } = 0.15f;
        /// <summary>Local neighbor velocity alignment gain inside <see cref="FlockAlignmentRadius"/> (clamped to [0, 1]).</summary>
        public float FlockAlignmentWeight { get; set; } = 0.20f;
        /// <summary>Neighborhood radius in remake world units for local velocity alignment (scaled from 45 orig px).</summary>
        public float FlockAlignmentRadius { get; set; } = 23.4f;
        public float FlockCohesionDistance { get; set; } = 18.0f;
        public float FlockCohesionWeight { get; set; } = 0.030f;
        public int FlockRelaxationIterations { get; set; } = 2;
        /// <summary>Fraction of PBD relaxation displacement converted into velocity impulse (0 = legacy position-only, 1 = full velocity-coupled).</summary>
        public float FlockVelocityCoupling { get; set; } = 1.0f;
        /// <summary>Per-tick exponential retention factor for <c>Ship.FlockVelocity</c> (dimensionless in [0, 0.95]).</summary>
        public float FlockVelocityDamping { get; set; } = 0.55f;
        /// <summary>Maximum allowed <c>|Ship.FlockVelocity| / effectiveSpeed</c> ratio for stability.</summary>
        public float FlockMaxImpulseRatio { get; set; } = 0.40f;
        /// <summary>Local cursor compaction radius in remake world units (scaled from 60 orig px).</summary>
        public float FlockCursorCompactionRadius { get; set; } = 37.5f;
        /// <summary>Maximum per-iteration cursor compaction pull in remake world units (scaled from 0.4 orig px).</summary>
        public float FlockCursorPullStrength { get; set; } = 0.25f;
        /// <summary>Distance in remake world units over which steering convergence fades to 0 near cursor (scaled from 100 orig px).</summary>
        public float FlockSteeringFadeRadius { get; set; } = 62.5f;
        /// <summary>Maximum angular convergence bias (radians) toward the aim target ray.</summary>
        public float FlockMaxConvergenceAngle { get; set; } = 0.015f;

        public int StepTime { get; set; }
        public float OutOfBoundsDeathLine { get; set; } = 100;
        public float OutOfBoundsBorder { get; set; } = 0;
        public float OutOfBoundsDecayDistance { get; set; } = 100;
        public uint OutOfBoundsDecayStart { get; set; }
        public uint OutOfBoundsDecayInterval { get; set; }
        public uint OutOfBoundsDecayIntervalMin { get; set; } = 300;
        public uint OutOfBoundsDecayIntervalMax { get; set; } = 2000;
        public int BotRespawnDelay { get; set; }
        public int BotMaxRespawnDelay { get; set; }

        public string SpawnLocationMode { get; set; }
        public Vector2 SpawnLocation { get; set; }

        public int PlayerCountGracePeriodMS { get; set; }
        public int SpawnInvulnerabilityTime { get; set; }
        public int InvulnerabilityBlinkPeriod { get; set; } = 250;

        public static readonly string[] AllColors = new[] {
            "ship_blue",
            "ship_cyan",
            "ship_green",
            "ship_yellow",
            "ship_orange",
            "ship_red",
            "ship_pink"
        };
        public static readonly string[] TeamColors = new[] {
            "ship_red",
            "ship_blue"
        };

        public string Name { get; set; }
        public string Description { get; set; }
        public string Instructions { get; set; }

        public bool Hidden { get; set; }
        public string[] AllowedColors { get; set; }

        public int Weight { get; set; }
        public int MaxNameLength { get; set; }
        public int AutoRemoveOnEmptyThreshold { get; set; }
        public uint ExplosionTime { get; set; }
        public int AbandonBuffer { get; set; }
        public float AbandonNoiseVelocity { get; set; } = 0.033f;
        /// <summary>Lateral-to-longitudinal amplitude ratio for anisotropic uniform abandoned-ship dispersion noise (clamped to [0, 1]).</summary>
        public float AbandonNoiseLateralRatio { get; set; } = 0.48f;
        public float AbandonNoiseRotation { get; set; } = 0.0004f;
        public int AbandonedShipLifespan { get; set; } = 0;
        public int EarnedShipDelay { get; set; }
        public int MutualDestructionCooldown { get; set; }

        public int CalculateShotCooldown(int shipCount)
        {
            int n = System.Math.Max(1, shipCount);
            return (13 + n - (n + 4) / 10) * (StepTime > 0 ? StepTime : 40);
        }

        /// <summary>
        /// Returns unscaled projectile speed (<c>orig px/tick</c>) for a fleet of <paramref name="shipCount"/> ships,
        /// reading <see cref="ShotThrust"/> when available and falling back to <c>max(1, round(45 * N^-0.32))</c>.
        /// </summary>
        public float CalculateShotThrust(int shipCount)
        {
            int n = System.Math.Max(1, shipCount);
            if (ShotThrust != null && n < ShotThrust.Length)
                return ShotThrust[n];
            return System.MathF.Max(1.0f, System.MathF.Round(45.0f * System.MathF.Pow(n, -0.32f), System.MidpointRounding.AwayFromZero));
        }

        /// <summary>
        /// Computes the fleet-size-dependent cruise turn rate (rad/tick), smoothly ramping
        /// from <see cref="TurnRate"/> at N=1 toward <see cref="TurnRateMulti"/> with half-point <see cref="TurnRateRampHalfN"/>.
        /// </summary>
        public float CalculateTurnRate(int shipCount)
        {
            float baseRate = float.IsFinite(TurnRate) ? TurnRate : 0.150f;
            if (shipCount <= 1 || !float.IsFinite(TurnRateMulti) || TurnRateMulti <= 0f)
                return baseRate;
            if (float.IsPositiveInfinity(TurnRateRampHalfN))
                return baseRate;
            float halfN = float.IsFinite(TurnRateRampHalfN) && TurnRateRampHalfN > 0f ? TurnRateRampHalfN : 0f;
            if (halfN <= 0f)
                return TurnRateMulti;
            float excess = shipCount - 1;
            return baseRate + (TurnRateMulti - baseRate) * (excess / (excess + halfN));
        }

        /// <summary>
        /// Computes the unscaled boost peak speed coefficient for <paramref name="shipCount"/> post-split ships.
        /// Uses <c>BoostPeakBase * N^(-BoostPeakExponent)</c> when <see cref="BoostPeakExponent"/> &gt; 0,
        /// or falls back to the legacy logarithmic curve <c>BoostPeakBase - BoostPeakSlope * ln(N)</c>.
        /// </summary>
        public float CalculateBoostPeak(int shipCount)
        {
            int n = System.Math.Max(1, shipCount);
            float peakBase = float.IsFinite(BoostPeakBase) && BoostPeakBase > 0f ? BoostPeakBase : 56.50f;
            if (float.IsFinite(BoostPeakExponent) && BoostPeakExponent > 0f)
                return peakBase * System.MathF.Pow(n, -BoostPeakExponent);
            float slope = float.IsFinite(BoostPeakSlope) ? BoostPeakSlope : 0f;
            return System.MathF.Max(1f, peakBase - slope * System.MathF.Log(n));
        }

        /// <summary>
        /// Computes the fleet-size-dependent Phase 1-2 boost turn rate (rad/tick), smoothly ramping
        /// from <see cref="BoostTurnRate"/> at N=1 toward <see cref="BoostTurnRateMulti"/> with half-point <see cref="TurnRateRampHalfN"/>.
        /// </summary>
        public float CalculateBoostTurnRate(int shipCount)
        {
            float baseRate = float.IsFinite(BoostTurnRate) ? BoostTurnRate : 0.040f;
            if (shipCount <= 1 || !float.IsFinite(BoostTurnRateMulti) || BoostTurnRateMulti <= 0f)
                return baseRate;
            if (float.IsPositiveInfinity(TurnRateRampHalfN))
                return baseRate;
            float halfN = float.IsFinite(TurnRateRampHalfN) && TurnRateRampHalfN > 0f ? TurnRateRampHalfN : 0f;
            if (halfN <= 0f)
                return BoostTurnRateMulti;
            float excess = shipCount - 1;
            return baseRate + (BoostTurnRateMulti - baseRate) * (excess / (excess + halfN));
        }

        public Hook Clone()
        {
            return this.MemberwiseClone() as Hook;
        }
    }
}
