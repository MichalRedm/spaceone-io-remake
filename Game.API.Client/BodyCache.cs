namespace Game.API.Client
{
    using Game.API.Common;
    using System.Collections.Generic;
    using System.Numerics;

    public class BodyCache
    {
        private readonly Dictionary<uint, Body> _bodies = new Dictionary<uint, Body>();
        private readonly Dictionary<uint, Group> _groups = new Dictionary<uint, Group>();

        public void RemoveBody(uint id) => _bodies.Remove(id);

        public void RemoveGroup(uint id) => _groups.Remove(id);

        public void UpsertBody(
            uint id,
            uint definitionTime,
            Vector2 originalPosition,
            Vector2 momentum,
            float originalAngle,
            float angularVelocity,
            int size,
            Sprites sprite,
            uint groupId)
        {
            if (_bodies.TryGetValue(id, out var existing))
            {
                existing.DefinitionTime = definitionTime;
                existing.OriginalAngle = originalAngle;
                existing.AngularVelocity = angularVelocity;
                existing.OriginalPosition = originalPosition;
                existing.Momentum = momentum;
                existing.Size = size;
                existing.Sprite = sprite;
                existing.GroupID = groupId;
            }
            else
            {
                _bodies.Add(id, new Body
                {
                    ID = id,
                    DefinitionTime = definitionTime,
                    OriginalAngle = originalAngle,
                    AngularVelocity = angularVelocity,
                    OriginalPosition = originalPosition,
                    Momentum = momentum,
                    Size = size,
                    Sprite = sprite,
                    GroupID = groupId,
                    Cache = this
                });
            }
        }

        public void UpsertGroup(
            uint id,
            string caption,
            GroupTypes type,
            uint zIndex,
            uint owner,
            string color,
            string customData)
        {
            if (_groups.TryGetValue(id, out var existing))
            {
                existing.Caption = caption;
                existing.Type = type;
                existing.ZIndex = zIndex;
                existing.Owner = owner;
                existing.Color = color;
                existing.CustomData = customData;
            }
            else
            {
                _groups.Add(id, new Group
                {
                    ID = id,
                    Caption = caption,
                    Type = type,
                    ZIndex = zIndex,
                    Owner = owner,
                    Color = color,
                    CustomData = customData
                });
            }
        }

        public void ProjectAll(long time)
        {
            foreach (var body in _bodies.Values)
                body.Project(time);
        }

        public void Update(
            IEnumerable<Body> updates,
            IEnumerable<uint> deletes,
            IEnumerable<Group> groups,
            IEnumerable<uint> groupDeletes,
            long time
        )
        {
            foreach (var id in deletes)
                _bodies.Remove(id);

            foreach (var update in updates)
            {
                if (!_bodies.TryGetValue(update.ID, out var existing))
                {
                    _bodies.Add(update.ID, update);
                    update.Cache = this;
                }
                else
                {
                    existing.DefinitionTime = update.DefinitionTime;

                    existing.OriginalAngle = update.OriginalAngle;
                    existing.AngularVelocity = update.AngularVelocity;
                    existing.OriginalPosition = update.OriginalPosition;
                    existing.Momentum = update.Momentum;

                    existing.Size = update.Size;
                    existing.Sprite = update.Sprite;
                    existing.GroupID = update.GroupID;
                }
            }

            foreach (var id in groupDeletes)
                _groups.Remove(id);

            foreach (var group in groups)
            {
                if (!_groups.TryGetValue(group.ID, out var existing))
                    _groups.Add(group.ID, group);
                else
                {
                    existing.Caption = group.Caption;
                    existing.Type = group.Type;
                    existing.ZIndex = group.ZIndex;
                }
            }

            foreach (var body in _bodies.Values)
                body.Project(time);
        }

        public Dictionary<uint, Body>.ValueCollection BodiesCollection => _bodies.Values;

        public IEnumerable<Body> Bodies
        {
            get
            {
                return this._bodies.Values;
            }
        }

        public Group GetGroup(uint group)
        {
            return _groups.TryGetValue(group, out var g) ? g : null;
        }
    }
}
