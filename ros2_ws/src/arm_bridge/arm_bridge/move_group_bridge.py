#!/usr/bin/env python3
"""
move_group_bridge.py
----------------------
这是"NL-Agent 可调用的机器人命令层"与"MoveIt2 运动规划"之间的桥接节点。

设计要点（相对于V1方案的修正）：
  - V1版本中，Agent 的工具直接发布裸的关节角目标（sensor_msgs/JointState）给
    Isaac Sim，没有做逆运动学/避障轨迹规划，"MoveIt"组件完全缺失。
  - 本版本中，Agent 只能调用本节点暴露的 ROS2 服务（MoveToNamedPose / MoveToPose /
    MoveJointRelative / SetGripper），本节点内部用 **moveit_py**（MoveIt2官方Python
    绑定）做真正的规划（IK求解 + OMPL避障轨迹规划）与执行，规划结果通过
    ros2_control -> topic_based_ros2_control -> `/isaac_joint_commands` 话题
    下发给 Isaac Sim，状态通过 `/isaac_joint_states` 回流、经 joint_state_broadcaster
    转为标准的 `/joint_states` 供 MoveIt 与 RViz 使用。
  - 执行前统一检查 estop_gate 节点发布的 `/estop_state`，急停生效时拒绝一切规划请求。
  - 对笛卡尔目标位姿额外做一个工作空间包围盒校验，防止目标明显超出机械臂可达范围。

依赖（通过 apt 安装，随镜像固化，见 ros2_ws/Dockerfile）：
  ros-jazzy-moveit-py, ros-jazzy-moveit,
  ros-jazzy-moveit-resources-panda-moveit-config
"""

import os
from typing import Dict, Optional

import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Pose, PoseStamped
from moveit.core.robot_state import RobotState
from moveit.planning import MoveItPy
from moveit_configs_utils import MoveItConfigsBuilder
from rclpy.node import Node
from rclpy.callback_groups import ReentrantCallbackGroup
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool

from arm_bridge_interfaces.srv import (
    EmergencyStop,
    MoveJointRelative,
    MoveToNamedPose,
    MoveToPose,
    SetGripper,
)

PLANNING_GROUP = "panda_arm"
GRIPPER_GROUP = "hand"
JOINT_NAMES = [f"panda_joint{i}" for i in range(1, 8)]

# 命名姿态：优先使用 panda_moveit_config SRDF 中自带的 group state 名称
# （ready / extended），中文/常用别名做映射，避免Agent因为用词不同而调用失败。
NAMED_POSE_ALIASES: Dict[str, str] = {
    "home": "ready",
    "初始位": "ready",
    "零点": "ready",
    "准备姿态": "ready",
    "ready": "ready",
    "extended": "extended",
    "伸展": "extended",
}

# 工作空间包围盒（米），基于 world/panda_link0 坐标系，用于笛卡尔目标的粗校验。
# 仅作应用层"合理性"校验，真正的碰撞检测/可达性判断仍由 MoveIt 规划器完成。
WORKSPACE_BOUNDS = {
    "x": (-0.05, 0.9),
    "y": (-0.9, 0.9),
    "z": (0.0, 1.2),
}


def in_bounds(pose: Pose) -> Optional[str]:
    if not (WORKSPACE_BOUNDS["x"][0] <= pose.position.x <= WORKSPACE_BOUNDS["x"][1]):
        return f"x={pose.position.x:.3f} 超出工作空间范围 {WORKSPACE_BOUNDS['x']}"
    if not (WORKSPACE_BOUNDS["y"][0] <= pose.position.y <= WORKSPACE_BOUNDS["y"][1]):
        return f"y={pose.position.y:.3f} 超出工作空间范围 {WORKSPACE_BOUNDS['y']}"
    if not (WORKSPACE_BOUNDS["z"][0] <= pose.position.z <= WORKSPACE_BOUNDS["z"][1]):
        return f"z={pose.position.z:.3f} 超出工作空间范围 {WORKSPACE_BOUNDS['z']}"
    return None


class MoveGroupBridge(Node):
    def __init__(self):
        super().__init__("move_group_bridge")

        cb_group = ReentrantCallbackGroup()

        # ------------------------------------------------------------------
        # 初始化 MoveItPy —— 使用 panda_moveit_config 官方功能包组装配置
        # （与 moveit2_tutorials/isaac_panda 教程使用同一套 moveit_resources
        #   panda_moveit_config，只是把 ros2_control_hardware_type 换成 'isaac'，
        #   使其通过 topic_based_ros2_control 与 Isaac Sim 通信）
        #
        # 修正(v3)：v2 同时保留了 .planning_pipelines(pipelines=["ompl"]) 和
        # .moveit_cpp(file_path=...) 两个调用，两者对同名字段(request_adapters/
        # response_adapters)的类型约定不一致——.planning_pipelines() 会自动加载
        # moveit_resources_panda_moveit_config 包自带的 ompl_planning.yaml，
        # 那份文件用的是经典 move_group 节点的老约定(单个空格分隔字符串)，
        # 与 moveit_cpp.yaml 里的数组格式（MoveItPy/moveit_cpp 通道要求的类型）
        # 合并后互相冲突，导致同样的 "expected [string_array] got [string]"。
        # 官方 MoveItPy 教程的标准写法本就不调用 .planning_pipelines()，只用
        # .trajectory_execution() + .moveit_cpp()，这里去掉冲突的调用。
        # ------------------------------------------------------------------
        pkg_share = get_package_share_directory("arm_bridge")
        moveit_config = (
            MoveItConfigsBuilder("moveit_resources_panda")
            .robot_description(
                file_path="config/panda.urdf.xacro",
                mappings={"ros2_control_hardware_type": "isaac"},
            )
            .trajectory_execution()
            .moveit_cpp(
                file_path=os.path.join(pkg_share, "config", "moveit_cpp.yaml")
            )
            .to_moveit_configs()
        )
        self.panda = MoveItPy(node_name="moveit_py_bridge", config_dict=moveit_config.to_dict())
        self.arm = self.panda.get_planning_component(PLANNING_GROUP)
        self.gripper = self.panda.get_planning_component(GRIPPER_GROUP)

        # ------------------------------------------------------------------
        # 急停状态 & 当前关节状态订阅（标准 /joint_states，由 joint_state_broadcaster
        # 从 /isaac_joint_states 转换而来，MoveIt与RViz本身也消费这个标准话题）
        # ------------------------------------------------------------------
        self._estopped = False
        self._last_joint_state: Dict[str, float] = {}
        self.create_subscription(Bool, "estop_state", self._on_estop_state, 10, callback_group=cb_group)
        self.create_subscription(JointState, "joint_states", self._on_joint_state, 10, callback_group=cb_group)

        # ------------------------------------------------------------------
        # 对外服务
        # ------------------------------------------------------------------
        self.create_service(MoveToNamedPose, "agent/move_to_named_pose", self._srv_named_pose, callback_group=cb_group)
        self.create_service(MoveToPose, "agent/move_to_pose", self._srv_move_to_pose, callback_group=cb_group)
        self.create_service(MoveJointRelative, "agent/move_joint_relative", self._srv_move_joint_relative, callback_group=cb_group)
        self.create_service(SetGripper, "agent/set_gripper", self._srv_set_gripper, callback_group=cb_group)

        self.get_logger().info(
            "move_group_bridge 已启动，暴露服务："
            "/agent/move_to_named_pose /agent/move_to_pose "
            "/agent/move_joint_relative /agent/set_gripper"
        )

    # ---------------------------- 订阅回调 ----------------------------
    def _on_estop_state(self, msg: Bool):
        self._estopped = msg.data

    def _on_joint_state(self, msg: JointState):
        for name, pos in zip(msg.name, msg.position):
            self._last_joint_state[name] = pos

    # ---------------------------- 内部工具 ----------------------------
    def _plan_and_execute(self, component) -> (bool, str):
        plan_result = component.plan()
        if not plan_result:
            return False, "MoveIt规划失败：目标不可达或与场景发生碰撞。"
        self.panda.execute(plan_result.trajectory, controllers=[])
        return True, "规划并执行成功。"

    # ---------------------------- 服务实现 ----------------------------
    def _srv_named_pose(self, request, response):
        if self._estopped:
            response.success = False
            response.message = "急停生效中，已拒绝本次运动请求。"
            return response

        pose_name = NAMED_POSE_ALIASES.get(request.pose_name.strip().lower())
        if pose_name is None:
            response.success = False
            response.message = (
                f"未知姿态名 '{request.pose_name}'，可选：{sorted(set(NAMED_POSE_ALIASES.values()))}"
            )
            return response

        self.arm.set_start_state_to_current_state()
        self.arm.set_goal_state(configuration_name=pose_name)
        ok, msg = self._plan_and_execute(self.arm)
        response.success = ok
        response.message = f"[{pose_name}] {msg}"
        return response

    def _srv_move_to_pose(self, request, response):
        if self._estopped:
            response.success = False
            response.message = "急停生效中，已拒绝本次运动请求。"
            return response

        reason = in_bounds(request.target_pose)
        if reason:
            response.success = False
            response.message = f"目标位姿被拒绝：{reason}"
            return response

        self.arm.set_start_state_to_current_state()
        pose_stamped = PoseStamped()
        pose_stamped.header.frame_id = "panda_link0"
        pose_stamped.pose = request.target_pose
        self.arm.set_goal_state(pose_stamped_msg=pose_stamped, pose_link="panda_hand")
        ok, msg = self._plan_and_execute(self.arm)
        response.success = ok
        response.message = msg
        return response

    def _srv_move_joint_relative(self, request, response):
        if self._estopped:
            response.success = False
            response.message = "急停生效中，已拒绝本次运动请求。"
            return response

        if not (1 <= request.joint_index <= 7):
            response.success = False
            response.message = "关节编号必须在 1 到 7 之间。"
            return response

        joint_name = JOINT_NAMES[request.joint_index - 1]
        current = self._last_joint_state.get(joint_name)
        if current is None:
            response.success = False
            response.message = "尚未收到 /joint_states，无法计算相对运动目标。"
            return response

        delta_rad = request.delta_degrees * 3.14159265 / 180.0
        target_positions = dict(self._last_joint_state)
        target_positions[joint_name] = current + delta_rad

        robot_model = self.panda.get_robot_model()
        joint_model_group = robot_model.get_joint_model_group(PLANNING_GROUP)
        robot_state = RobotState(robot_model)
        ordered_values = [target_positions.get(j, 0.0) for j in JOINT_NAMES]
        robot_state.set_joint_group_positions(PLANNING_GROUP, ordered_values)

        from moveit.core.kinematic_constraints import construct_joint_constraint

        joint_constraint = construct_joint_constraint(
            robot_state=robot_state, joint_model_group=joint_model_group
        )
        self.arm.set_start_state_to_current_state()
        self.arm.set_goal_state(motion_plan_constraints=[joint_constraint])
        ok, msg = self._plan_and_execute(self.arm)
        response.success = ok
        response.message = f"{joint_name} 相对转动 {request.delta_degrees} 度: {msg}"
        return response

    def _srv_set_gripper(self, request, response):
        if self._estopped:
            response.success = False
            response.message = "急停生效中，已拒绝本次运动请求。"
            return response

        state_name = "open" if request.state == "open" else "close"
        self.gripper.set_start_state_to_current_state()
        self.gripper.set_goal_state(configuration_name=state_name)
        ok, msg = self._plan_and_execute(self.gripper)
        response.success = ok
        response.message = f"夹爪{'张开' if state_name == 'open' else '闭合'}: {msg}"
        return response


def main():
    rclpy.init()
    from rclpy.executors import MultiThreadedExecutor

    node = MoveGroupBridge()
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
