FROM arm64v8/ros:jazzy

ENV DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-c"]

# 同 ros2_ws/Dockerfile(v4)：先装curl，供pick_ros2_mirror.sh做"真实内容抓取"
# 测试用（裸TCP连接测不出"握手成功但取内容被限流"的情况）。
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ARG ROS2_APT_BASE_URL=http://packages.ros.org/ros2/ubuntu
COPY nl_middleware/pick_ros2_mirror.sh /tmp/pick_ros2_mirror.sh
RUN chmod +x /tmp/pick_ros2_mirror.sh && /tmp/pick_ros2_mirror.sh "${ROS2_APT_BASE_URL}"

RUN set -e; \
    for i in 1 2 3; do apt-get update && break || { echo "重试 $i"; sleep 5; }; done && \
    apt-get install -y --no-install-recommends \
        python3-venv \
        python3-pip \
        python3-colcon-common-extensions \
        ros-jazzy-rmw-cyclonedds-cpp \
    && rm -rf /var/lib/apt/lists/*

# --------------------------------------------------------------------
# 构建 arm_bridge_interfaces（自定义ROS2服务接口，与 arm-bridge 容器共用同一份
# 定义，见 ros2_ws/src/arm_bridge_interfaces）。中间件容器需要能
# `from arm_bridge_interfaces.srv import ...`，因此这里单独把接口包也构建一份，
# 并在 entrypoint.sh 中 source 这个workspace。
# --------------------------------------------------------------------
WORKDIR /ros2_ws
COPY ros2_ws/src/arm_bridge_interfaces /ros2_ws/src/arm_bridge_interfaces
RUN source /opt/ros/jazzy/setup.bash && \
    colcon build --symlink-install --packages-select arm_bridge_interfaces

# --------------------------------------------------------------------
# Python依赖：Docker容器隔离 + venv二次隔离
# --system-site-packages 让venv继续复用apt/colcon装好的 rclpy 与
# arm_bridge_interfaces 的Python绑定，第三方包（ROSA/LangChain/Gradio）只装在
# venv内，不污染系统Python，方便调试时单独重建venv。
# --------------------------------------------------------------------
WORKDIR /app
COPY nl_middleware/requirements.txt /app/requirements.txt
RUN python3 -m venv --system-site-packages /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt

COPY nl_middleware/ /app/

COPY nl_middleware/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV PATH="/opt/venv/bin:${PATH}"
# 修正：Python 在非TTY环境(Docker容器)下默认对stdout使用块缓冲而不是行缓冲，
# 导致 print()/ROSA的verbose日志/我们工具函数里的输出全部堆在缓冲区里，
# `docker compose logs` 什么都看不到（不是没打印，是没flush出来）。
# PYTHONUNBUFFERED=1 强制stdout/stderr无缓冲，配合CMD里的 -u 双重保险。
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python3", "-u", "ui_app.py"]
