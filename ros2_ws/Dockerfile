FROM arm64v8/ros:jazzy

ENV DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-c"]

# ------------------------------------------------------------------
# 修正(v4)：之前用裸TCP连接（bash /dev/tcp）判断某个域名是否"可达"是不够的——
# 常见的干扰方式是"TCP三次握手能成功，但实际请求具体内容时随机丢包/超时"
# （raw.githubusercontent.com 这类域名很典型）。纯TCP探测测不出这种情况，
# 会误判"可达"进而选错源。这里先装好curl，后续探测一律替换成"真的请求一次
# 具体内容"，能真正区分"连得上"和"连得上但拿不到数据"。
# ------------------------------------------------------------------
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ARG ROS2_APT_BASE_URL=https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu
COPY pick_ros2_mirror.sh /tmp/pick_ros2_mirror.sh
RUN chmod +x /tmp/pick_ros2_mirror.sh && /tmp/pick_ros2_mirror.sh "${ROS2_APT_BASE_URL}"

RUN set -e; \
    for i in 1 2 3; do \
        apt-get update && break || { echo "apt-get update 第 ${i} 次失败，5秒后重试..."; sleep 5; }; \
        if [ "$i" = "3" ]; then echo "apt-get update 重试3次仍失败"; exit 1; fi; \
    done && \
    apt-get install -y --no-install-recommends \
        python3-colcon-common-extensions \
        python3-rosdep \
        python3-vcstool \
        python3-pip \
        git \
        curl \
        ros-jazzy-rmw-fastrtps-cpp \
        ros-jazzy-moveit \
        ros-jazzy-moveit-py \
        ros-jazzy-moveit-configs-utils \
        ros-jazzy-moveit-resources-panda-moveit-config \
        ros-jazzy-ros2-control \
        ros-jazzy-ros2-controllers \
        ros-jazzy-joint-state-broadcaster \
        ros-jazzy-joint-trajectory-controller \
        ros-jazzy-robot-state-publisher \
    && rm -rf /var/lib/apt/lists/*

# ------------------------------------------------------------------
# topic_based_ros2_control：Isaac Sim <-> ros2_control 的话题桥接硬件接口
# （由 PickNik Robotics 维护的社区功能包）。
# 优先尝试apt安装官方Jazzy二进制；若仓库中尚未发布该二进制（第三方包发布节奏
# 可能滞后于ROS核心包），自动回退为从源码colcon构建，两种路径都能在arm64上工作。
# ------------------------------------------------------------------
RUN ( for i in 1 2 3; do apt-get update && break || sleep 5; done && \
        apt-get install -y --no-install-recommends ros-jazzy-topic-based-ros2-control \
        && rm -rf /var/lib/apt/lists/*) \
    || echo "apt中未找到 ros-jazzy-topic-based-ros2-control，稍后将从源码构建"

WORKDIR /ros2_ws
RUN mkdir -p src
RUN if ! dpkg -s ros-jazzy-topic-based-ros2-control >/dev/null 2>&1; then \
        git clone --depth 1 -b jazzy https://gh-proxy.org/https://github.com/PickNikRobotics/topic_based_ros2_control.git \
            src/topic_based_ros2_control \
        || git clone --depth 1 https://gh-proxy.org/https://github.com/PickNikRobotics/topic_based_ros2_control.git \
            src/topic_based_ros2_control ; \
    fi

COPY src /ros2_ws/src

# 修正：rosdep update 需要连 raw.githubusercontent.com 拉取 rosdistro 索引
# （跟 ROS2 apt 源是完全不同的域名/问题）。观察到的现象是"部分小文件能拉到，
# 拉 humble/jazzy 的 distribution.yaml 这种稍大的文件就超时"——典型的间歇性
# 限流，而不是彻底不通，所以重试大概率还是会反复超时。ROSDISTRO_INDEX_URL是
# rosdep官方支持的环境变量，指向国内镜像（如清华）后，index本身和每个发行版的
# distribution.yaml都从镜像站拉取，彻底避开raw.githubusercontent.com。
# 修正(v2)：裸TCP连接(bash /dev/tcp)测不出"握手成功但实际取内容被限流/丢包"
# 这种典型GFW干扰模式——上一次构建就是被这个坑：探测认为raw.githubusercontent.com
# "可达"，选用了官方源，结果实际请求index-v4.yaml/distribution.yaml时依然超时。
# 现在改用curl真实抓取一次index-v4.yaml的内容来判断，每个候选最多重试2次。
RUN ROSDISTRO_URL=""; \
    for url in \
        "https://raw.githubusercontent.com/ros/rosdistro/master/index-v4.yaml" \
        "https://mirrors.tuna.tsinghua.edu.cn/rosdistro/index-v4.yaml" \
        "https://mirrors.ustc.edu.cn/rosdistro/index-v4.yaml" \
    ; do \
        ok=0; \
        for attempt in 1 2; do \
            echo "[rosdistro mirror] 实际抓取测试(第${attempt}次): ${url}"; \
            if curl -fsSL --max-time 10 -o /dev/null "$url"; then \
                ok=1; break; \
            fi; \
        done; \
        if [ "$ok" = "1" ]; then \
            echo "[rosdistro mirror] 抓取成功，采用: $url"; \
            ROSDISTRO_URL="$url"; \
            break; \
        fi; \
        echo "[rosdistro mirror] 两次尝试均失败，换下一个候选源。"; \
    done; \
    if [ -z "$ROSDISTRO_URL" ]; then echo "[rosdistro mirror] 所有候选均无法实际抓取内容"; exit 1; fi; \
    echo "ROSDISTRO_INDEX_URL=${ROSDISTRO_URL}" > /etc/environment_rosdistro && \
    cat /etc/environment_rosdistro

# --------------------------------------------------------------
# 使用 rosdepc 替代 rosdep，自动处理国内镜像，避免手动维护 20-default.list
# --------------------------------------------------------------
RUN . /etc/environment_rosdistro && export ROSDISTRO_INDEX_URL && \
    pip3 install --no-cache-dir --break-system-packages -i https://pypi.tuna.tsinghua.edu.cn/simple rosdepc && \
    for i in 1 2 3; do \
        echo "rosdepc update 尝试 $i"; \
        rosdepc update && break || \
        { echo "rosdepc update 第 $i 次失败，5秒后重试..."; sleep 5; }; \
        if [ "$i" = "3" ]; then echo "rosdepc update 重试3次仍失败"; exit 1; fi; \
    done && \
    (for i in 1 2 3 4 5; do apt-get update && break || { echo "apt-get update 重试 $i"; sleep 5; }; done) && \
    (rosdepc install --from-paths src --ignore-src -r -y --rosdistro jazzy \
        || rosdepc install --from-paths src --ignore-src -r -y --rosdistro jazzy --skip-keys "topic_based_ros2_control") \
    && rm -rf /var/lib/apt/lists/*

RUN source /opt/ros/jazzy/setup.bash && \
    colcon build --symlink-install --cmake-args -DCMAKE_BUILD_TYPE=Release

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
CMD ["ros2", "launch", "arm_bridge", "bringup.launch.py"]