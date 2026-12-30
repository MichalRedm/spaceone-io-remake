# Stage 1: Build WebGL/Pixi.js client
FROM node:20-slim AS client-build
WORKDIR /client

COPY Game.Engine/wwwroot/package.json Game.Engine/wwwroot/package-lock.json ./
RUN npm ci

COPY Game.Engine/wwwroot/ ./
RUN npm run build

# Stage 2: Build and publish ASP.NET Core game server
FROM mcr.microsoft.com/dotnet/sdk:7.0 AS server-build
WORKDIR /src

COPY NuGet.Config ./
COPY Game.API.Common/Game.API.Common.csproj Game.API.Common/
COPY Game.API.Client/Game.API.Client.csproj Game.API.Client/
COPY Game.Engine.Networking.FlatBuffers/Game.Engine.Networking.FlatBuffers.csproj Game.Engine.Networking.FlatBuffers/
COPY Game.Robots/Game.Robots.csproj Game.Robots/
COPY Game.Util/Game.Util.csproj Game.Util/
COPY PKISharp.SimplePKI/PKISharp.SimplePKI.csproj PKISharp.SimplePKI/
COPY Game.Engine/Game.Engine.csproj Game.Engine/

RUN dotnet restore Game.Engine/Game.Engine.csproj --source https://api.nuget.org/v3/index.json

COPY Game.API.Common/ Game.API.Common/
COPY Game.API.Client/ Game.API.Client/
COPY Game.Engine.Networking.FlatBuffers/ Game.Engine.Networking.FlatBuffers/
COPY Game.Robots/ Game.Robots/
COPY Game.Util/ Game.Util/
COPY PKISharp.SimplePKI/ PKISharp.SimplePKI/
COPY Game.Engine/ Game.Engine/

RUN dotnet publish Game.Engine/Game.Engine.csproj -c Release -o /app/publish --no-restore -p:ErrorOnDuplicatePublishOutputFiles=false

# Stage 3: Minimal runtime image
FROM mcr.microsoft.com/dotnet/aspnet:7.0 AS runtime
WORKDIR /app

COPY --from=server-build /app/publish ./
COPY --from=client-build /client/dist ./wwwroot/dist

EXPOSE 5000
ENTRYPOINT ["dotnet", "Game.Engine.dll"]
