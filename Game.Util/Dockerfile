# Build from repository root: docker build -f Game.Util/Dockerfile .
FROM mcr.microsoft.com/dotnet/sdk:7.0 AS build
WORKDIR /src

COPY NuGet.Config ./
COPY Game.API.Common/Game.API.Common.csproj Game.API.Common/
COPY Game.API.Client/Game.API.Client.csproj Game.API.Client/
COPY Game.Engine.Networking.FlatBuffers/Game.Engine.Networking.FlatBuffers.csproj Game.Engine.Networking.FlatBuffers/
COPY Game.Robots/Game.Robots.csproj Game.Robots/
COPY Game.Util/Game.Util.csproj Game.Util/

RUN dotnet restore Game.Util/Game.Util.csproj --source https://api.nuget.org/v3/index.json

COPY Game.API.Common/ Game.API.Common/
COPY Game.API.Client/ Game.API.Client/
COPY Game.Engine.Networking.FlatBuffers/ Game.Engine.Networking.FlatBuffers/
COPY Game.Robots/ Game.Robots/
COPY Game.Util/ Game.Util/

RUN dotnet publish Game.Util/Game.Util.csproj -c Release -o /app/publish --no-restore

FROM mcr.microsoft.com/dotnet/runtime:7.0 AS runtime
WORKDIR /app

COPY --from=build /app/publish ./
ENTRYPOINT ["dotnet", "Game.Util.dll"]
