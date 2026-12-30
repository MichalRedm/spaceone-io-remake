namespace Game.Engine.Core.SystemActors
{
    public class Advertisement : SystemActorBase
    {
        private uint EmptySince = 0;

        protected override void CycleThink()
        {
            int count = 0;
            var players = Player.GetWorldPlayers(World);
            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if ((p.IsAlive || p.IsStillPlaying) && !(p is Robot))
                    count++;
            }
            World.AdvertisedPlayerCount = count;

            if (World.AdvertisedPlayerCount > 0)
                EmptySince = World.Time;
        }

        protected override void CycleCreateDestroy()
        {
            base.CycleCreateDestroy();
            if (World.Hook.AutoRemoveOnEmptyThreshold > 0
                && EmptySince > 0
                && (World.Time - EmptySince) > World.Hook.AutoRemoveOnEmptyThreshold
            )
            {
                Worlds.Destroy(World.WorldKey);
                EmptySince = 0;
            }
        }
    }
}