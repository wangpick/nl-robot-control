#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then
    set -a; source .env; set +a
fi

ISAAC_SIM_IMAGE="${ISAAC_SIM_IMAGE:-nvcr.io/nvidia/isaac-sim:6.0.0}"

echo "== 拉取 Isaac Sim 官方镜像（多架构，DGX Spark 上自动选择 aarch64）=="
echo "    注意：需先执行 'docker login nvcr.io'（用户名 \$oauthtoken，密码为 NGC API Key）"
docker pull "$ISAAC_SIM_IMAGE"

echo "== 拉取 ROS2 Jazzy ARM64 基础镜像 =="
docker pull arm64v8/ros:jazzy

echo "全部镜像拉取完成。"
