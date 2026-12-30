# Build from repository root: docker build -f Game.Registry/Dockerfile .
FROM mcr.microsoft.com/dotnet/sdk:7.0 AS build
WORKDIR /src

COPY NuGet.Config ./
COPY Game.API.Common/Game.API.Common.csproj Game.API.Common/
COPY Game.API.Client/Game.API.Client.csproj Game.API.Client/
COPY Game.Engine.Networking.FlatBuffers/Game.Engine.Networking.FlatBuffers.csproj Game.Engine.Networking.FlatBuffers/
COPY Game.Registry/Game.Registry.csproj Game.Registry/

RUN dotnet restore Game.Registry/Game.Registry.csproj --source https://api.nuget.org/v3/index.json

COPY Game.API.Common/ Game.API.Common/
COPY Game.API.Client/ Game.API.Client/
COPY Game.Engine.Networking.FlatBuffers/ Game.Engine.Networking.FlatBuffers/
COPY Game.Registry/ Game.Registry/

RUN dotnet publish Game.Registry/Game.Registry.csproj -c Release -o /app/publish --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:7.0 AS runtime
WORKDIR /app

COPY --from=build /app/publish ./
EXPOSE 5001
ENTRYPOINT ["dotnet", "Game.Registry.dll"]
