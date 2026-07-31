#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
    echo "未找到 .env，正在从 .env.example 复制，请先编辑填入 LLM API Key 后重新运行。"
    cp .env.example .env
    exit 1
fi

echo "== 构建并启动 isaac-sim / arm-bridge / nl-middleware =="
docker compose --env-file .env up --build -d

echo ""
echo "启动完成，查看日志：docker compose logs -f"
echo "网页控制台：   http://<DGX Spark IP>:${UI_PORT:-7860}"
echo "Isaac Sim 画面：http://<DGX Spark IP>:8211  (或使用 Omniverse Streaming Client)"
