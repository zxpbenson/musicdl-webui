#!/bin/bash
set -e
cd "$(dirname "$0")"

docker compose build
docker compose up -d
echo
echo "启动完成：http://localhost:8000"
docker compose ps
