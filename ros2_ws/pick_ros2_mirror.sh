#!/bin/bash
# pick_ros2_mirror.sh (v4)
# ---------------------------------------------------------------------------
# v1: 靠 apt-get update 退出码判断——它对连不通的第三方源只报警告，退出码仍是0。
# v2: 改成"改一份已存在的源文件"，但基础镜像根本没留下这份文件。
# v3: 改成从零写新文件 + 裸TCP连接(/dev/tcp)探测。
# v4 修正：裸TCP连接测不出"握手成功但实际取内容被限流/丢包"这种常见干扰模式
#     （对 raw.githubusercontent.com / packages.ros.org 这类域名很典型）。
#     现在改用 curl 真实抓取一次具体文件内容来判断，更准确。
#     （需要 curl 已提前装好——Dockerfile 中已在调用本脚本前先装好 curl）
# ---------------------------------------------------------------------------
set -euo pipefail

FORCE_URL="${1:-}"
DEFAULT_URL="http://packages.ros.org/ros2/ubuntu"
KEYRING="/usr/share/keyrings/ros-archive-keyring.gpg"
NEW_LIST="/etc/apt/sources.list.d/ros2-mirror.list"
CODENAME=$(. /etc/os-release && echo "${UBUNTU_CODENAME:-noble}")

for f in /etc/apt/sources.list.d/*; do
    [ -f "$f" ] || continue
    [ "$f" = "$NEW_LIST" ] && continue
    if grep -q "packages.ros.org" "$f" 2>/dev/null; then
        echo "[pick_ros2_mirror] 发现旧ROS源配置 $f，禁用之（重命名为 .bak）"
        mv "$f" "$f.bak"
    fi
done
if [ -f /etc/apt/sources.list ] && grep -q "packages.ros.org" /etc/apt/sources.list 2>/dev/null; then
    sed -i '/packages\.ros\.org/s/^/#/' /etc/apt/sources.list
fi

if [ ! -f "$KEYRING" ]; then
    echo "[pick_ros2_mirror] 未找到 $KEYRING，尝试补装..."
    mkdir -p "$(dirname "$KEYRING")"
    curl -fsSL --max-time 10 https://raw.githubusercontent.com/ros/rosdistro/master/ros.key -o "$KEYRING" \
        || echo "[pick_ros2_mirror] 警告：keyring下载失败，若原镜像已有keyring应无影响。"
fi

# 真实内容抓取测试：请求每个候选源上一个确定存在的小文件(InRelease)，
# 而不是只测TCP端口是否能连上。
content_reachable() {
    local url="$1"
    curl -fsSL --max-time 10 -o /dev/null "${url}/dists/${CODENAME}/InRelease" 2>/dev/null
}

if [ -n "$FORCE_URL" ] && [ "$FORCE_URL" != "$DEFAULT_URL" ]; then
    echo "[pick_ros2_mirror] 用户显式指定 ROS2_APT_BASE_URL=$FORCE_URL，直接采用（不做探测）。"
    PICKED="$FORCE_URL"
else
    CANDIDATES=(
        "http://packages.ros.org/ros2/ubuntu"
        "https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu"
        "https://mirrors.ustc.edu.cn/ros2/ubuntu"
    )
    PICKED=""
    for url in "${CANDIDATES[@]}"; do
        echo "[pick_ros2_mirror] 实际抓取测试: ${url}/dists/${CODENAME}/InRelease ..."
        if content_reachable "$url"; then
            echo "[pick_ros2_mirror] 成功，采用: $url"
            PICKED="$url"
            break
        else
            echo "[pick_ros2_mirror] 抓取失败，尝试下一个候选源。"
        fi
    done
    if [ -z "$PICKED" ]; then
        echo "[pick_ros2_mirror] 所有候选ROS2源均无法实际抓取内容，请检查宿主机网络。"
        exit 1
    fi
fi

ARCH=$(dpkg --print-architecture)
echo "deb [arch=${ARCH} signed-by=${KEYRING}] ${PICKED} ${CODENAME} main" > "$NEW_LIST"
echo "[pick_ros2_mirror] 已写入 $NEW_LIST:"
cat "$NEW_LIST"
