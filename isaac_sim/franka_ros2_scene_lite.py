#!/usr/bin/env python
"""
franka_ros2_scene_lite.py
---------------------------
【备用/简化方案，非本项目默认路径】

默认方案请使用同目录下的 run_isaac_moveit.sh，它会拉起 MoveIt 官方维护的
isaac_moveit.py（moveit2_tutorials 仓库），提供真正的逆运动学+避障轨迹规划。

本脚本是不依赖 MoveIt2 的最简化版本：只做直接关节位置发布/订阅，
仅用于在尚未部署 MoveIt2 时，快速验证 "Isaac Sim 是否能通过 ROS2 话题被外部
控制" 这一层链路是否连通（排障用），不建议作为正式的自然语言控制方案使用
（没有逆运动学求解、没有碰撞检测）。

为与 MoveIt2 方案的话题命名保持一致，本脚本同样使用：
  /isaac_joint_states    (发布, sensor_msgs/JointState)
  /isaac_joint_commands  (订阅, sensor_msgs/JointState)
"""

import argparse
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--headless", action="store_true", help="无头模式运行")
parser.add_argument("--livestream", action="store_true", help="启用WebRTC/Websocket流式画面")
args, _ = parser.parse_known_args()

from isaacsim import SimulationApp  # noqa: E402

simulation_app = SimulationApp(
    {
        "headless": args.headless,
        "renderer": "RayTracedLighting",
    }
)

# ------------------------------------------------------------------
# 以下 import 必须在 SimulationApp 实例化之后才能进行（Isaac Sim 约定）
# ------------------------------------------------------------------
import carb  # noqa: E402
import omni.graph.core as og  # noqa: E402
from isaacsim.core.api import World  # noqa: E402
from isaacsim.core.utils.stage import add_reference_to_stage  # noqa: E402
from isaacsim.core.utils.nucleus import get_assets_root_path  # noqa: E402
from isaacsim.core.prims import Articulation  # noqa: E402

FRANKA_PRIM_PATH = "/World/Franka"
FRANKA_USD_RELATIVE = "/Isaac/Robots/Franka/franka_alt_fingers.usd"


def build_scene():
    world = World(stage_units_in_meters=1.0)
    world.scene.add_default_ground_plane()

    assets_root_path = get_assets_root_path()
    if assets_root_path is None:
        carb.log_error("无法获取 Isaac Sim 资产根路径，请检查网络/Nucleus 配置。")
        simulation_app.close()
        sys.exit(1)

    franka_usd_path = assets_root_path + FRANKA_USD_RELATIVE
    add_reference_to_stage(usd_path=franka_usd_path, prim_path=FRANKA_PRIM_PATH)

    world.reset()
    return world


def build_ros2_action_graph():
    """
    创建 ROS2 Bridge ActionGraph：
      OnPlaybackTick -> IsaacReadSimulationTime -> PublishJointState -> /joint_states
                     -> SubscribeJointState -> ArticulationController（写入关节目标）

    修正说明（2026-07 复核）：Isaac Sim 官方 ROS2 教程中，PublishJointState /
    SubscribeJointState / PublishClock 均显式创建并连接一个 ROS2Context 节点
    （inputs:context），而不是依赖节点内部的隐式默认 context。这一点在本脚本
    初版中被遗漏，会导致多容器/自定义 ROS_DOMAIN_ID 场景下上下文不一致，这里
    统一修正。
    """
    graph_path = "/ActionGraph/Ros2Bridge"

    keys = og.Controller.Keys
    og.Controller.edit(
        {"graph_path": graph_path, "evaluator_name": "execution"},
        {
            keys.CREATE_NODES: [
                ("OnTick", "omni.graph.action.OnPlaybackTick"),
                ("Context", "isaacsim.ros2.bridge.ROS2Context"),
                ("ReadSimTime", "isaacsim.core.nodes.IsaacReadSimulationTime"),
                ("PublishJointState", "isaacsim.ros2.bridge.ROS2PublishJointState"),
                ("SubscribeJointState", "isaacsim.ros2.bridge.ROS2SubscribeJointState"),
                ("ArticulationController", "isaacsim.core.nodes.IsaacArticulationController"),
                ("PublishClock", "isaacsim.ros2.bridge.ROS2PublishClock"),
            ],
            keys.CONNECT: [
                ("OnTick.outputs:tick", "PublishJointState.inputs:execIn"),
                ("OnTick.outputs:tick", "SubscribeJointState.inputs:execIn"),
                ("OnTick.outputs:tick", "PublishClock.inputs:execIn"),
                ("OnTick.outputs:tick", "ArticulationController.inputs:execIn"),
                ("ReadSimTime.outputs:simulationTime", "PublishJointState.inputs:timeStamp"),
                ("ReadSimTime.outputs:simulationTime", "PublishClock.inputs:timeStamp"),
                # 显式接入 ROS2Context，保证与 ROS_DOMAIN_ID / RMW 配置一致
                ("Context.outputs:context", "PublishJointState.inputs:context"),
                ("Context.outputs:context", "SubscribeJointState.inputs:context"),
                ("Context.outputs:context", "PublishClock.inputs:context"),
                ("SubscribeJointState.outputs:jointNames", "ArticulationController.inputs:jointNames"),
                (
                    "SubscribeJointState.outputs:positionCommand",
                    "ArticulationController.inputs:positionCommand",
                ),
                (
                    "SubscribeJointState.outputs:velocityCommand",
                    "ArticulationController.inputs:velocityCommand",
                ),
            ],
            keys.SET_VALUES: [
                ("PublishJointState.inputs:targetPrim", FRANKA_PRIM_PATH),
                ("PublishJointState.inputs:topicName", "isaac_joint_states"),
                ("SubscribeJointState.inputs:topicName", "isaac_joint_commands"),
                ("ArticulationController.inputs:targetPrim", FRANKA_PRIM_PATH),
                ("PublishClock.inputs:topicName", "clock"),
            ],
        },
    )


def main():
    build_scene()
    build_ros2_action_graph()

    world = World.instance()
    world.reset()

    print("[franka_ros2_scene] 场景与 ROS2 ActionGraph 就绪，开始仿真循环……")
    while simulation_app.is_running():
        world.step(render=True)

    simulation_app.close()


if __name__ == "__main__":
    main()
