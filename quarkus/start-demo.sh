#!/bin/sh
# Starts the Quarkus demo on http://localhost:8090. Stop it with Ctrl+C.
# Elastic (Docker) and Ollama must be able to run on this computer. Nothing is installed.
set -e
cd "$(dirname "$0")"
if lsof -nP -iTCP:8090 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Already running: http://localhost:8090. To stop it: pkill -f quarkus-run.jar"
  exit 0
fi
docker compose -f ../docker-compose.yml up -d
JAR=target/quarkus-app/quarkus-run.jar
# Build again only if the code is newer than the last build
if [ ! -f "$JAR" ] || [ -n "$(find src/main pom.xml -newer "$JAR" -print | head -1)" ]; then
  echo "Building..."
  mvn -q -B package -DskipTests
fi
echo "Open http://localhost:8090"
exec java -Xmx256m -Ddemo.enabled=true -jar "$JAR"
