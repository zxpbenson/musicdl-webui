#!/bin/bash
set -e
cd "$(dirname "$0")"
CUR_DIR=`dirname "${BASH_SOURCE[0]}"`
CUR_DIR=`(cd $CUR_DIR/.; pwd)`
cd $CUR_DIR
pwd

docker compose down
#docker compose build --no-cache
#docker compose up -d --force-recreate
docker compose up -d --build --force-recreate
echo
echo "启动完成：http://localhost:8000"
docker compose ps
