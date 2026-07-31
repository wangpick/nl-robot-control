#!/bin/bash
# 主机环境自检：架构 / 驱动 / Docker / NVIDIA Container Toolkit
set -uo pipefail

pass() { echo -e "  ✅ $1"; }
fail() { echo -e "  ❌ $1"; }
warn() { echo -e "  ⚠️  $1"; }

echo "== 1. 系统架构 =="
ARCH=$(uname -m)
if [ "$ARCH" = "aarch64" ]; then
    pass "架构为 aarch64 (符合 DGX Spark 预期)"
else
    warn "架构为 $ARCH，本方案针对 DGX Spark(ARM64) 编写，请确认硬件是否匹配"
fi

echo "== 2. Ubuntu 版本 =="
if command -v lsb_release >/dev/null 2>&1; then
    lsb_release -a 2>/dev/null | sed 's/^/  /'
else
    cat /etc/os-release | sed 's/^/  /'
fi

echo "== 3. NVIDIA 驱动 =="
if command -v nvidia-smi >/dev/null 2>&1; then
    if nvidia-smi | grep -q "GB10"; then
        pass "检测到 NVIDIA GB10 (DGX Spark)"
    else
        warn "nvidia-smi 可用，但未检测到 GB10 型号字符串，请人工确认"
    fi
    nvidia-smi --query-gpu=driver_version,name --format=csv,noheader | sed 's/^/  驱动信息: /'
else
    fail "未找到 nvidia-smi，请先安装 NVIDIA 驱动（DGX Spark 建议 580 系列以上）"
fi

echo "== 4. Docker =="
if command -v docker >/dev/null 2>&1; then
    pass "Docker 已安装：$(docker --version)"
    if docker info 2>/dev/null | grep -qi "nvidia"; then
        pass "Docker 默认/可用 runtime 中包含 nvidia"
    else
        warn "docker info 中未看到 nvidia runtime，请检查 NVIDIA Container Toolkit 配置"
        echo "     参考修复命令（DGX Spark 官方 ARM64 仓库）："
        echo "       sudo apt-get install -y nvidia-container-toolkit"
        echo "       sudo nvidia-ctk runtime configure --runtime=docker"
        echo "       sudo systemctl restart docker"
    fi
else
    fail "未安装 Docker，请先安装 Docker CE（DGX Spark 官方 nvidia-system-extra 元包会自动带上）"
fi

echo "== 5. GPU 可在容器内访问性测试 =="
if docker run --rm --gpus all ubuntu:24.04 bash -lc 'echo GPU_OK' 2>/dev/null | grep -q GPU_OK; then
    pass "容器内可正常访问 GPU"
else
    fail "容器内无法访问 GPU，请检查 NVIDIA Container Toolkit / 驱动安装"
fi

echo "== 6. docker compose 插件 =="
if docker compose version >/dev/null 2>&1; then
    pass "docker compose 可用：$(docker compose version --short 2>/dev/null)"
else
    fail "未检测到 docker compose 插件，请安装 docker-compose-plugin"
fi

echo ""
echo "自检完成。若存在 ❌ 项，请先解决后再执行 02_pull_images.sh。"
