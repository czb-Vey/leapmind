#!/usr/bin/env bash
# LeapMind 一键部署脚本
#
# 用法：
#   ./deploy.sh frontend   只更新前端（改了 aitutor-frontend）
#   ./deploy.sh java       只更新 Java 后端（改了 aitutor-backend-java）
#   ./deploy.sh python     只更新 Python 后端（改了 aitutor-backend-python）
#   ./deploy.sh all        全部更新
#   ./deploy.sh check      只做健康检查
#
# 环境变量（一般不用改）：
#   LEAPMIND_HOST        默认 root@8.130.21.114
#   LEAPMIND_KEY         SSH 私钥路径，默认 /d/soft/leapmind-deploy/leapmind_deploy_key
#   LEAPMIND_REMOTE_DIR  服务器项目目录，默认 /opt/leapmind
#
# 每次部署前会自动备份：前端 dist、Java jar 各留一份带时间戳的副本。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${LEAPMIND_HOST:-root@8.130.21.114}"
KEY="${LEAPMIND_KEY:-/d/soft/leapmind-deploy/leapmind_deploy_key}"
REMOTE_DIR="${LEAPMIND_REMOTE_DIR:-/opt/leapmind}"
TARGET="${1:-all}"
STAMP="$(date +%Y%m%d-%H%M%S)"

# 远端路径会拼进远程命令，只允许安全字符，防止误配置注入
[[ "$REMOTE_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || { echo "LEAPMIND_REMOTE_DIR 含非法字符：$REMOTE_DIR" >&2; exit 1; }

log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m✓ %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

remote() { ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=15 "$HOST" "$@"; }
upload() { scp -i "$KEY" -o BatchMode=yes "$1" "$HOST:$2"; }

# 维护模式：部署期间全站显示"系统正在更新中"，部署完成即恢复
maint_on()  { remote "mkdir -p $REMOTE_DIR/deploy-flag && touch $REMOTE_DIR/deploy-flag/.deploying" >/dev/null 2>&1 || true; }
maint_off() { remote "rm -f $REMOTE_DIR/deploy-flag/.deploying" >/dev/null 2>&1 || true; }

require_file() { [ -f "$1" ] || die "找不到文件：$1"; }

check() {
  log "健康检查"
  local code
  code=$(remote "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8899/" 2>/dev/null || true)
  printf '  服务器本机 8899 首页: %s\n' "${code:-连接失败}"
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 http://8.130.21.114:8899/ 2>/dev/null || true)
  printf '  公网主入口(IP:8899):  %s\n' "${code:-连接失败}"
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "https://costs-brilliant-console-lyric.trycloudflare.com/" 2>/dev/null || true)
  printf '  隧道入口首页:   %s\n' "${code:-连接失败}"
  remote 'cd '"$REMOTE_DIR"' && docker compose ps --format "table {{.Name}}\t{{.Status}}"'
}

deploy_frontend() {
  log "构建前端（npm run build）"
  cd "$ROOT/aitutor-frontend"
  npm run build
  require_file dist/index.html

  log "打包上传 dist"
  local tmp; tmp="$(mktemp -d)"
  tar czf "$tmp/dist.tgz" -C dist .
  upload "$tmp/dist.tgz" /tmp/leapmind-dist.tgz
  rm -rf "$tmp"

  log "服务器上切换 dist 并重启 nginx（先备份旧版本）"
  maint_on; trap maint_off EXIT
  remote "set -e
    cd $REMOTE_DIR
    rm -rf /tmp/dist-old && mkdir -p /tmp/dist-old
    cp -a dist/. /tmp/dist-old/ 2>/dev/null || true
    rm -rf dist.new && mkdir -p dist.new
    tar xzf /tmp/leapmind-dist.tgz -C dist.new
    rm -rf dist && mv dist.new dist && chmod -R 755 dist
    rm -f /tmp/leapmind-dist.tgz
    docker restart leapmind-nginx >/dev/null
    mkdir -p /opt/leapmind-backups && mv /tmp/dist-old /opt/leapmind-backups/dist-$STAMP"
  ok "前端已更新（旧版本备份在服务器 /opt/leapmind-backups/dist-$STAMP）"
}

deploy_java() {
  log "构建 Java 后端（mvn clean package，跳过测试编译）"
  cd "$ROOT/aitutor-backend-java"
  mvn clean package -Dmaven.test.skip=true -q
  local jar
  jar="$(ls -t target/*.jar 2>/dev/null | grep -v sources | head -1 || true)"
  require_file "${jar:-}"
  ok "构建产物：$jar"

  log "上传 jar（先备份旧的）"
  maint_on; trap maint_off EXIT
  remote "cp $REMOTE_DIR/java/leapmind-tts.jar /opt/leapmind-backups/leapmind-tts-$STAMP.jar 2>/dev/null || (mkdir -p /opt/leapmind-backups && cp $REMOTE_DIR/java/leapmind-tts.jar /opt/leapmind-backups/leapmind-tts-$STAMP.jar)"
  upload "$jar" "$REMOTE_DIR/java/leapmind-tts.jar"

  log "重启 java 并等待就绪"
  remote "docker restart leapmind-java >/dev/null"
  local i status
  for i in $(seq 1 40); do
    sleep 5
    # 用容器健康状态判断：维护模式下 nginx 返回 503，不能通过站点探测
    status=$(remote "docker inspect -f '{{.State.Health.Status}}' leapmind-java" 2>/dev/null || true)
    if [ "$status" = "healthy" ]; then
      ok "Java 已就绪（第 $((i*5)) 秒）"; return 0
    fi
  done
  die "Java 启动超时，请执行：ssh $HOST 'docker logs leapmind-java --since 10m | tail -50'"
}

deploy_python() {
  log "打包上传 Python 源码"
  cd "$ROOT/aitutor-backend-python"
  local tmp; tmp="$(mktemp -d)"
  tar czf "$tmp/src.tgz" -C src .
  upload "$tmp/src.tgz" /tmp/leapmind-python-src.tgz
  rm -rf "$tmp"

  log "服务器上覆盖源码并重启 python（先备份旧版本）"
  maint_on; trap maint_off EXIT
  remote "set -e
    cd $REMOTE_DIR
    rm -rf /tmp/py-src-old && mkdir -p /tmp/py-src-old
    cp -a python-src/src/. /tmp/py-src-old/ 2>/dev/null || true
    rm -rf python-src/src.new && mkdir -p python-src/src.new
    tar xzf /tmp/leapmind-python-src.tgz -C python-src/src.new
    rm -rf python-src/src && mv python-src/src.new python-src/src
    rm -f /tmp/leapmind-python-src.tgz
    docker restart leapmind-python >/dev/null
    mkdir -p /opt/leapmind-backups && mv /tmp/py-src-old /opt/leapmind-backups/py-src-$STAMP"

  log "等待 python 就绪"
  local i
  for i in $(seq 1 24); do
    sleep 5
    if remote "docker exec leapmind-nginx wget -qO- http://python:8000/docs >/dev/null 2>&1"; then
      ok "Python 已就绪（第 $((i*5)) 秒）"; return 0
    fi
  done
  die "Python 启动超时，请执行：ssh $HOST 'docker logs leapmind-python --since 5m | tail -50'"
}

case "$TARGET" in
  frontend) deploy_frontend ;;
  java)     deploy_java ;;
  python)   deploy_python ;;
  all)      deploy_frontend; deploy_java; deploy_python ;;
  check)    check; exit 0 ;;
  *)        die "未知参数：$TARGET（可用：frontend | java | python | all | check）" ;;
esac

maint_off
check
ok "部署完成"
