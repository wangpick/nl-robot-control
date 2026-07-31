#!/bin/bash
# run_isaac_moveit.sh
# ---------------------
# 在 Isaac Sim 官方容器内启动"官方"的 MoveIt2 + Isaac Sim 集成场景。
#
# 修正说明（相对于V1方案）：
#   V1版本中我们自己手写了一个 ActionGraph Python 脚本来搭建 ROS2 Bridge，
#   其中的节点类型名/话题名并未经过与当前 Isaac Sim 版本的逐一核对，存在出错风险。
#   V2改为直接复用 MoveIt 官方仓库 moveit2_tutorials 中 isaac_panda 教程自带的
#   标准脚本 `isaac_moveit.py`（该脚本由 MoveIt/PickNik 官方维护、随
#   moveit2_tutorials 仓库分发，是本方案里"NL→机器人命令"链路中 Isaac Sim
#   一侧真正稳定可靠的开源实现），话题约定为：
#     /isaac_joint_states    (sensor_msgs/JointState，机械臂状态)
#     /isaac_joint_commands  (sensor_msgs/JointState，topic_based_ros2_control目标)
#     /rgb /camera_info /depth （机械臂手部相机，附带能力，本项目未使用但保留）
#
# 已知问题（GitHub moveit/moveit2_tutorials#706）：早期 Isaac Sim 版本在纯无头
# （无viewport）模式下运行该脚本，脚本末尾 `rs_viewport.dock_in(...)` 可能因
# viewport为None而报错。若在 Isaac Sim 6.0 上仍然遇到该报错，请改用
# --livestream（保留内部viewport用于推流）而非纯 --headless，或参照下方
# "已知问题处理"注释直接注释掉脚本最后的 dock_in 调用。

set -euo pipefail

WORKDIR="/workspace/moveit2_tutorials"

# 修正：$WORKDIR 是 Docker 具名卷的挂载点，容器一启动 Docker 就会把它自动创建成
# 一个空目录——所以原来 `if [ ! -d "$WORKDIR" ]` 这个判断从第一次运行开始就恒为假，
# git clone 从未被真正执行过（不管重启多少次都一样，因为"目录存在"这个条件
# 从容器诞生那一刻起就已经满足了，跟"有没有克隆过"完全是两回事）。
# 改为检查 $WORKDIR/.git 是否存在，这才是"真的克隆成功过"的正确判据。
if [ ! -d "$WORKDIR/.git" ]; then
    echo "[run_isaac_moveit] moveit2_tutorials 尚未克隆成功（或此前失败/不完整），开始拉取..."
    command -v git >/dev/null 2>&1 || (apt-get update && apt-get install -y --no-install-recommends git)

    # 清空可能残留的部分克隆内容（不能直接 rm -rf "$WORKDIR" 本身，否则会把
    # Docker 卷的挂载点一起删掉；只清空其内容）
    find "$WORKDIR" -mindepth 1 -delete 2>/dev/null || true

    CLONE_OK=0
    for attempt in 1 2 3; do
        echo "[run_isaac_moveit] git clone 尝试第 ${attempt} 次..."
        if git clone --depth 1 -b main https://github.com/moveit/moveit2_tutorials.git "$WORKDIR"; then
            CLONE_OK=1
            break
        fi
        echo "[run_isaac_moveit] 第 ${attempt} 次 git clone 失败，清理残留后重试..."
        find "$WORKDIR" -mindepth 1 -delete 2>/dev/null || true
        sleep 5
    done

    if [ "$CLONE_OK" != "1" ]; then
        echo "[run_isaac_moveit] 错误：git clone 重试3次仍失败，请检查容器到 github.com 的网络连通性"
        echo "                   （可参考 README 里 packages.ros.org / raw.githubusercontent.com 那几节的排查思路，"
        echo "                    同一类问题：GitHub相关域名在部分网络下连接不稳定）。"
        exit 1
    fi
    echo "[run_isaac_moveit] 克隆完成。"
fi

SCRIPT_PATH="$WORKDIR/doc/how_to_guides/isaac_panda/launch/isaac_moveit.py"

if [ ! -f "$SCRIPT_PATH" ]; then
    echo "[run_isaac_moveit] 错误：未在仓库中找到 $SCRIPT_PATH，"
    echo "                   moveit2_tutorials 仓库结构可能已变化，请人工核对后更新本脚本路径。"
    exit 1
fi

# 修正：moveit2_tutorials 里这份官方脚本硬编码的 Franka 资产路径
# `/Isaac/Robots/Franka/franka_alt_fingers.usd` 是针对 Isaac Sim 4.x 及更早版本的，
# Isaac Sim 5.0/6.0 把机器人资产目录重新整理过，该文件已被下线（实测该URL返回
# AWS S3 404），新路径是 `/Isaac/Robots/FrankaRobotics/FrankaPanda/franka.usd`
# （新版本把"标准指尖"/"alt fingers"合并成了同一个USD文件的两个Variant，不再是
# 两个独立文件）。这里做幂等的sed替换：每次启动都检查一次，已经打过补丁则跳过。
if grep -q '/Isaac/Robots/Franka/franka_alt_fingers\.usd' "$SCRIPT_PATH" 2>/dev/null; then
    echo "[run_isaac_moveit] 检测到旧版 Franka 资产路径，自动打补丁为 Isaac Sim 6.0 新路径..."
    sed -i \
        's|/Isaac/Robots/Franka/franka_alt_fingers\.usd|/Isaac/Robots/FrankaRobotics/FrankaPanda/franka.usd|g' \
        "$SCRIPT_PATH"
    echo "[run_isaac_moveit] 补丁完成。"
fi

# 修正：CAMERA_PRIM_PATH = f"{FRANKA_STAGE_PATH}/panda_hand/geometry/realsense/realsense_camera"
# 这个手部相机 prim 路径是按旧版 franka_alt_fingers.usd 的内部层级硬编码的。
# 上面把机器人资产换成 Isaac Sim 6.0 的 FrankaRobotics/FrankaPanda/franka.usd 后，
# 新资产内部层级大多已不同，导致 GetPrimAtPath(CAMERA_PRIM_PATH) 拿到无效 prim，
# 脚本紧接着对它调用 .GetHorizontalApertureAttr().Set(...) 直接抛
# "RuntimeError: Accessed schema on invalid prim"，整个仿真崩溃重启。
# 本项目未使用这枚手部相机，这里做幂等补丁：给这段相机校准代码加一层prim
# 有效性判断，无效就打印警告并跳过，不影响机械臂本身的控制链路。
if ! grep -q 'run_isaac_moveit patch.*相机prim' "$SCRIPT_PATH" 2>/dev/null; then
    echo "[run_isaac_moveit] 给手部相机校准代码打补丁：无效 prim 时跳过而不是崩溃..."
    # 注意：Isaac Sim 官方镜像里没有独立的系统级 python3（它自带的是通过
    # ./python.sh 调用的打包解释器，不在 PATH 里），这里跟前面装 git 一样，
    # 按需装一个系统 python3 用来跑这个纯文本补丁脚本。
    command -v python3 >/dev/null 2>&1 || (apt-get update && apt-get install -y --no-install-recommends python3)
    python3 - "$SCRIPT_PATH" <<'PYEOF'
import sys

path = sys.argv[1]
with open(path, "r") as f:
    content = f.read()

old = '''# Fix camera settings since the defaults in the realsense model are inaccurate
realsense_prim = camera_prim = UsdGeom.Camera(
    stage.get_current_stage().GetPrimAtPath(CAMERA_PRIM_PATH)
)
realsense_prim.GetHorizontalApertureAttr().Set(20.955)
realsense_prim.GetVerticalApertureAttr().Set(15.7)
realsense_prim.GetFocalLengthAttr().Set(18.8)
realsense_prim.GetFocusDistanceAttr().Set(400)

set_targets(
    prim=stage.get_current_stage().GetPrimAtPath(GRAPH_PATH + "/setCamera"),
    attribute="inputs:cameraPrim",
    target_prim_paths=[CAMERA_PRIM_PATH],
)'''

new = '''# Fix camera settings since the defaults in the realsense model are inaccurate
# [run_isaac_moveit patch] 新版 Franka 资产内部层级已变化，手部相机prim路径
# 可能失效；本项目未使用该相机，无效时跳过而不是崩溃整个仿真。
_camera_prim_handle = stage.get_current_stage().GetPrimAtPath(CAMERA_PRIM_PATH)
if _camera_prim_handle.IsValid():
    realsense_prim = camera_prim = UsdGeom.Camera(_camera_prim_handle)
    realsense_prim.GetHorizontalApertureAttr().Set(20.955)
    realsense_prim.GetVerticalApertureAttr().Set(15.7)
    realsense_prim.GetFocalLengthAttr().Set(18.8)
    realsense_prim.GetFocusDistanceAttr().Set(400)

    set_targets(
        prim=stage.get_current_stage().GetPrimAtPath(GRAPH_PATH + "/setCamera"),
        attribute="inputs:cameraPrim",
        target_prim_paths=[CAMERA_PRIM_PATH],
    )
else:
    print(
        f"[run_isaac_moveit patch] 警告：未找到手部相机prim {CAMERA_PRIM_PATH}，"
        "跳过相机参数设置（本项目未使用该相机，不影响机械臂控制）。"
    )'''

if old not in content:
    print("[run_isaac_moveit] 警告：未能在脚本中定位相机校准代码块，可能上游脚本又变了，跳过此补丁。")
    sys.exit(0)

content = content.replace(old, new)
with open(path, "w") as f:
    f.write(content)
print("[run_isaac_moveit] 相机prim补丁完成。")
PYEOF
fi

echo "[run_isaac_moveit] 启动官方 isaac_moveit.py（$SCRIPT_PATH）..."
# 已知问题处理（如遇 rs_viewport.dock_in 报错，取消下面一行注释做兜底修补）：
# sed -i 's/^\(\s*rs_viewport\.dock_in\)/# \1/' "$SCRIPT_PATH"

# 修正：容器里没有独立安装 ROS2 jazzy（系统里也没有 /opt/ros/jazzy），
# isaacsim.ros2.core 扩展会 fallback 到自带的"backup internal ROS2 jazzy distro"，
# 但它启动日志里明确说明必须手动导出以下环境变量，内部库才能被正确加载
# （否则会报 "ROS2 Bridge startup failed" / 找不到 libament_index_cpp.so，
# 进而导致后面搭 OmniGraph ROS2Context 节点失败、场景没建好，脚本跑到操作
# 相机 prim 时因为 prim 无效直接崩溃、容器不断重启）。
#
# 注意：RMW_IMPLEMENTATION 不能无条件覆盖成 rmw_fastrtps_cpp！
# docker-compose.yml 里 arm-bridge / nl-middleware 两个容器用的都是
# rmw_cyclonedds_cpp（且 isaac-sim 服务本身的 environment 里默认值也是它），
# 如果这里用 export 强行覆盖成 FastRTPS，会导致 Isaac Sim 这一侧的 ROS2
# 节点跟 arm-bridge/nl-middleware 用的 DDS 实现不一致，互相发现不了对方，
# 表现为调用任何 ROS2 服务（估停、关节控制...）全部超时。只在环境变量
# 确实没设置时才兜底给默认值，尊重 docker-compose 传进来的配置。
export ROS_DISTRO="${ROS_DISTRO:-jazzy}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp}"
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}:/isaac-sim/exts/isaacsim.ros2.core/jazzy/lib"

exec ./python.sh "$SCRIPT_PATH" "$@"
