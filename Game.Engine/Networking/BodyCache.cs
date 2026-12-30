namespace Game.Engine.Networking
{
    using Game.Engine.Core;
    using System;
    using System.Collections.Generic;
    using System.Linq;
    using System.Numerics;

    public class BodyCache
    {
        private readonly Dictionary<long, BucketBody> Bodies = new Dictionary<long, BucketBody>();
        private readonly Dictionary<long, BucketGroup> Groups = new Dictionary<long, BucketGroup>();

        private readonly List<BucketBody> _bodiesByErrorList = new List<BucketBody>();
        private readonly List<BucketGroup> _groupsByErrorList = new List<BucketGroup>();
        private readonly List<BucketBody> _staleBodiesList = new List<BucketBody>();
        private readonly List<BucketGroup> _staleGroupsList = new List<BucketGroup>();
        private readonly List<uint> _staleBodyIds = new List<uint>();
        private readonly List<uint> _staleGroupIds = new List<uint>();

        public const byte PriorityFarOffScreen = 0;
        public const byte PriorityNearScreen = 1;
        public const byte PriorityStaleOffScreen = 2;
        public const byte PriorityOnScreen = 3;
        public const byte PriorityOwnFleet = 4;

        private const float OnScreenHalfWidth = 650f;
        private const float OnScreenHalfHeight = 420f;
        private const float ClientGuardHalfWidth = 750f;
        private const float ClientGuardHalfHeight = 520f;
        private const float NearScreenHalfWidth = 1050f;
        private const float NearScreenHalfHeight = 800f;
        private const float ClientGuardDivergenceThreshold = 20f;
        private const float StaleOffScreenDistanceThreshold = 350f;

        private const int MaxBodyPoolSize = 512;
        private const int MaxGroupPoolSize = 256;
        private readonly Stack<BucketBody> _bodyBucketPool = new Stack<BucketBody>(128);
        private readonly Stack<BucketGroup> _groupBucketPool = new Stack<BucketGroup>(64);

        public void Update(IEnumerable<Body> bodies, uint time)
        {
            // update cache items and flag missing ones as stale
            UpdateLocalBodies(bodies);

            // project the current bodies and calculate errors
            foreach (var bucket in Bodies.Values)
            {
                if (!bucket.Stale)
                    bucket.Project(time);
                else
                    bucket.Error = 0f;
            }

            foreach (var bucket in Groups.Values)
            {
                if (!bucket.Stale)
                    bucket.CalculateError();
                else
                    bucket.Error = 0f;
            }
        }

        public void Update(IReadOnlyList<Body> dynamicBodies, IReadOnlyList<Body> staticBodies, uint time)
        {
            Update(dynamicBodies, staticBodies, time, Vector2.Zero, 0u, 40f);
        }

        public void Update(
            IReadOnlyList<Body> dynamicBodies,
            IReadOnlyList<Body> staticBodies,
            uint time,
            Vector2 cameraPosition,
            uint followFleetId,
            float stepTimeMs = 40f)
        {
            foreach (var bucket in Groups.Values)
                bucket.Stale = true;

            foreach (var bucket in Bodies.Values)
                bucket.Stale = true;

            MarkBodiesVisible(dynamicBodies);
            MarkBodiesVisible(staticBodies);

            foreach (var bucket in Bodies.Values)
            {
                if (!bucket.Stale)
                    bucket.Project(time, cameraPosition, followFleetId, stepTimeMs);
                else
                    bucket.Error = 0f;
            }

            foreach (var bucket in Groups.Values)
            {
                if (!bucket.Stale)
                    bucket.CalculateError();
                else
                    bucket.Error = 0f;
            }
        }

        private BucketBody RentBodyBucket(Body body)
        {
            BucketBody bucket = _bodyBucketPool.Count > 0 ? _bodyBucketPool.Pop() : new BucketBody();
            bucket.BodyUpdated = body;
            bucket.HasClient = false;
            bucket.Stale = false;
            bucket.Error = 0f;
            bucket.Priority = 0;
            return bucket;
        }

        private BucketGroup RentGroupBucket(Group group)
        {
            BucketGroup bucket = _groupBucketPool.Count > 0 ? _groupBucketPool.Pop() : new BucketGroup();
            bucket.GroupUpdated = group;
            bucket.HasClient = false;
            bucket.Stale = false;
            bucket.Error = 0f;
            return bucket;
        }

        private void MarkBodiesVisible(IReadOnlyList<Body> bodies)
        {
            for (int i = 0; i < bodies.Count; i++)
            {
                var obj = bodies[i];
                if (Bodies.TryGetValue(obj.ID, out var bodyBucket))
                {
                    bodyBucket.Stale = false;
                    bodyBucket.BodyUpdated = obj;
                }
                else
                {
                    Bodies.Add(obj.ID, RentBodyBucket(obj));
                }

                if (obj.Group != null)
                {
                    if (Groups.TryGetValue(obj.Group.ID, out var groupBucket))
                    {
                        groupBucket.Stale = false;
                        groupBucket.GroupUpdated = obj.Group;
                    }
                    else
                    {
                        Groups.Add(obj.Group.ID, RentGroupBucket(obj.Group));
                    }
                }
            }
        }

        private static readonly Comparison<BucketBody> _bodyErrorComparer = (a, b) =>
        {
            int p = b.Priority.CompareTo(a.Priority);
            return p != 0 ? p : b.Error.CompareTo(a.Error);
        };
        private static readonly Comparison<BucketGroup> _groupErrorComparer = (a, b) => b.Error.CompareTo(a.Error);

        public List<BucketBody> BodiesByError()
        {
            // find the bodies with the largest error
            _bodiesByErrorList.Clear();
            foreach (var b in Bodies.Values)
            {
                if (!b.Stale && b.Error > 0)
                    _bodiesByErrorList.Add(b);
            }
            _bodiesByErrorList.Sort(_bodyErrorComparer);
            return _bodiesByErrorList;
        }

        public List<BucketGroup> GroupsByError()
        {
            // find the groups with the largest error
            _groupsByErrorList.Clear();
            foreach (var g in Groups.Values)
            {
                if (!g.Stale && g.Error > 0)
                    _groupsByErrorList.Add(g);
            }
            _groupsByErrorList.Sort(_groupErrorComparer);
            return _groupsByErrorList;
        }

        private void UpdateLocalGroups(IEnumerable<Group> groups)
        {
            foreach (var bucket in Groups.Values)
                bucket.Stale = true;

            foreach (var obj in groups)
            {
                if (Groups.TryGetValue(obj.ID, out var bucket))
                {
                    bucket.Stale = false;
                }
                else
                {
                    Groups.Add(obj.ID, new BucketGroup
                    {
                        GroupUpdated = obj,
                        Stale = false
                    });
                }
            }
        }

        private void UpdateLocalBodies(IEnumerable<Body> bodies)
        {
            foreach (var bucket in Groups.Values)
                bucket.Stale = true;

            foreach (var bucket in Bodies.Values)
                bucket.Stale = true;

            foreach (var obj in bodies)
            {
                if (Bodies.TryGetValue(obj.ID, out var bodyBucket))
                {
                    bodyBucket.Stale = false;
                    bodyBucket.BodyUpdated = obj;
                }
                else
                {
                    Bodies.Add(obj.ID, RentBodyBucket(obj));
                }

                if (obj.Group != null)
                {
                    if (Groups.TryGetValue(obj.Group.ID, out var groupBucket))
                    {
                        groupBucket.Stale = false;
                        groupBucket.GroupUpdated = obj.Group;
                    }
                    else
                    {
                        Groups.Add(obj.Group.ID, RentGroupBucket(obj.Group));
                    }
                }
            }
        }

        public List<BucketBody> CollectStaleBuckets()
        {
            _staleBodiesList.Clear();
            foreach (var b in Bodies.Values)
            {
                if (b.Stale)
                    _staleBodiesList.Add(b);
            }

            for (int i = 0; i < _staleBodiesList.Count; i++)
                Bodies.Remove(_staleBodiesList[i].BodyUpdated.ID);

            return _staleBodiesList;
        }

        public List<BucketGroup> CollectStaleGroups()
        {
            _staleGroupsList.Clear();
            foreach (var g in Groups.Values)
            {
                if (g.Stale)
                    _staleGroupsList.Add(g);
            }

            for (int i = 0; i < _staleGroupsList.Count; i++)
                Groups.Remove(_staleGroupsList[i].GroupUpdated.ID);

            return _staleGroupsList;
        }

        public List<uint> CollectStaleBodyIds()
        {
            _staleBodiesList.Clear();
            _staleBodyIds.Clear();
            foreach (var b in Bodies.Values)
            {
                if (b.Stale)
                    _staleBodiesList.Add(b);
            }

            for (int i = 0; i < _staleBodiesList.Count; i++)
            {
                var bucket = _staleBodiesList[i];
                uint id = bucket.BodyUpdated.ID;
                _staleBodyIds.Add(id);
                Bodies.Remove(id);
                bucket.BodyUpdated = null;
                bucket.HasClient = false;
                bucket.Stale = false;
                bucket.Error = 0f;
                bucket.Priority = 0;
                if (_bodyBucketPool.Count < MaxBodyPoolSize)
                    _bodyBucketPool.Push(bucket);
            }

            return _staleBodyIds;
        }

        public List<uint> CollectStaleGroupIds()
        {
            _staleGroupsList.Clear();
            _staleGroupIds.Clear();
            foreach (var g in Groups.Values)
            {
                if (g.Stale)
                    _staleGroupsList.Add(g);
            }

            for (int i = 0; i < _staleGroupsList.Count; i++)
            {
                var bucket = _staleGroupsList[i];
                uint id = bucket.GroupUpdated.ID;
                _staleGroupIds.Add(id);
                Groups.Remove(id);
                bucket.GroupUpdated = null;
                bucket.HasClient = false;
                bucket.Stale = false;
                bucket.Error = 0f;
                if (_groupBucketPool.Count < MaxGroupPoolSize)
                    _groupBucketPool.Push(bucket);
            }

            return _staleGroupIds;
        }

        public class BucketGroup
        {
            public Group GroupUpdated { get; set; }
            public Group GroupClient { get; set; }
            public bool HasClient { get; set; }

            public bool Stale { get; set; }
            public float Error { get; set; }

            public void CalculateError()
            {
                if (!HasClient
                    || GroupClient == null
                    || GroupClient.CustomData != GroupUpdated.CustomData
                    || GroupClient.Color != GroupUpdated.Color
                    || GroupClient.GroupType != GroupUpdated.GroupType
                    || GroupClient.Caption != GroupUpdated.Caption
                    )

                    Error = 1;
                else
                    Error = 0;
            }
        }

        public class BucketBody
        {
            public Body BodyUpdated { get; set; }
            public Body BodyClient { get; set; }
            public bool HasClient { get; set; }

            public float Error { get; set; }
            public byte Priority { get; set; }
            public bool Stale { get; set; }

            private const int DISTANCE_THRESHOLD = 0;
            private const float WEIGHT_DISTANCE = 1;
            private const float WEIGHT_ANGLE = 10;
            private const float WEIGHT_SPRITE = 1;
            private const float WEIGHT_SIZE = 1;
            private const float WEIGHT_MODE = 1;
            private const float WEIGHT_MISSING = float.MaxValue;

            public void Project(uint time)
            {
                Project(time, Vector2.Zero, 0u, 40f);
            }

            public void Project(uint time, Vector2 cameraPosition, uint followFleetId, float stepTimeMs = 40f)
            {
                byte priority;
                if (followFleetId != 0 && BodyUpdated.Group != null && BodyUpdated.Group.ID == followFleetId)
                {
                    priority = PriorityOwnFleet;
                }
                else
                {
                    float dx = MathF.Abs(BodyUpdated.Position.X - cameraPosition.X);
                    float dy = MathF.Abs(BodyUpdated.Position.Y - cameraPosition.Y);
                    if (dx <= OnScreenHalfWidth && dy <= OnScreenHalfHeight)
                        priority = PriorityOnScreen;
                    else if (dx <= NearScreenHalfWidth && dy <= NearScreenHalfHeight)
                        priority = PriorityNearScreen;
                    else
                        priority = PriorityFarOffScreen;
                }

                if (HasClient && BodyClient != null)
                {
                    if (BodyClient.DefinitionTime == BodyUpdated.DefinitionTime)
                        Error = 0;
                    else
                    {
                        BodyClient.Project(time);
                        var distance = Vector2.Distance(BodyClient.Position, BodyUpdated.Position);
                        var velocityDistance = Vector2.Distance(BodyClient.Momentum, BodyUpdated.Momentum) * stepTimeMs;
                        var angleDiff = MathF.Abs(BodyClient.Angle - BodyUpdated.Angle);
                        var angularVelocityDiff = MathF.Abs(BodyClient.AngularVelocity - BodyUpdated.AngularVelocity) * stepTimeMs;
                        Error =
                            (distance > DISTANCE_THRESHOLD
                                ? WEIGHT_DISTANCE * distance
                                : 0f)
                            + WEIGHT_DISTANCE * velocityDistance
                            + WEIGHT_ANGLE * (angleDiff + angularVelocityDiff)
                            + WEIGHT_SIZE * MathF.Abs(BodyClient.Size - BodyUpdated.Size)
                            + WEIGHT_MODE * MathF.Abs(BodyClient.Mode - BodyUpdated.Mode)
                            + WEIGHT_SPRITE * (BodyClient.Sprite != BodyUpdated.Sprite ? 1f : 0f);

                        if (priority < PriorityOnScreen)
                        {
                            float cdx = MathF.Abs(BodyClient.Position.X - cameraPosition.X);
                            float cdy = MathF.Abs(BodyClient.Position.Y - cameraPosition.Y);
                            if ((cdx <= OnScreenHalfWidth && cdy <= OnScreenHalfHeight)
                                || (distance > ClientGuardDivergenceThreshold && cdx <= ClientGuardHalfWidth && cdy <= ClientGuardHalfHeight))
                            {
                                priority = PriorityOnScreen;
                            }
                            else if (distance > StaleOffScreenDistanceThreshold)
                            {
                                priority = PriorityStaleOffScreen;
                            }
                            else if (priority < PriorityNearScreen && cdx <= NearScreenHalfWidth && cdy <= NearScreenHalfHeight)
                            {
                                priority = PriorityNearScreen;
                            }
                        }
                    }
                }
                else
                    Error = WEIGHT_MISSING;

                Priority = priority;
            }
        }
    }
}
