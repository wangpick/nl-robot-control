"""
ros2_tools.py
--------------
把"关节机器人可执行命令"包装成 LangChain @tool 函数，供 ROSA Agent 调用。

V2修正说明（相对于V1）：
  V1版本中，这些工具直接发布裸的 sensor_msgs/JointState 目标给 Isaac Sim，
  没有做逆运动学求解、没有碰撞检测，"MoveIt"这一层完全缺失。
  V2版本中，工具只调用 arm_bridge 容器（ros2_ws/src/arm_bridge）暴露的
  ROS2服务，真正的运动规划（IK + OMPL避障轨迹规划）由 arm_bridge 内部的
  move_group_bridge 节点通过 moveit_py 完成，Agent 不再有能力绕过规划
  直接下发关节角度。

设计原则：
  - Agent 只能通过这些具名工具影响机器人，不能任意执行代码/发布任意话题。
  - 所有工具函数返回人类可读的字符串，方便 Agent 做下一步推理判断是否成功。
"""

import threading
import time
from typing import Optional

import rclpy
from langchain.agents import tool
from rclpy.node import Node
from sensor_msgs.msg import JointState

from arm_bridge_interfaces.srv import (
    EmergencyStop,
    MoveJointRelative,
    MoveToNamedPose,
    MoveToPose,
    SetGripper,
)

_node: Optional[Node] = None
_spin_thread: Optional[threading.Thread] = None

_CLIENT_TIMEOUT_SEC = 15.0


class _AgentRosNode(Node):
    def __init__(self):
        super().__init__("nl_agent_client")
        self.cli_named_pose = self.create_client(MoveToNamedPose, "agent/move_to_named_pose")
        self.cli_move_pose = self.create_client(MoveToPose, "agent/move_to_pose")
        self.cli_move_joint = self.create_client(MoveJointRelative, "agent/move_joint_relative")
        self.cli_gripper = self.create_client(SetGripper, "agent/set_gripper")
        self.cli_estop = self.create_client(EmergencyStop, "estop")
        self.latest_joint_state: dict = {}
        self.create_subscription(JointState, "joint_states", self._on_joint_state, 10)

    def _on_joint_state(self, msg: JointState):
        for name, pos in zip(msg.name, msg.position):
            self.latest_joint_state[name] = pos


def init_ros_bridge():
    """在中间件进程启动时调用一次，建立后台ROS2节点与spin线程。"""
    global _node, _spin_thread
    if _node is not None:
        return
    if not rclpy.ok():
        rclpy.init()
    _node = _AgentRosNode()
    _spin_thread = threading.Thread(target=rclpy.spin, args=(_node,), daemon=True)
    _spin_thread.start()


def _require_node() -> _AgentRosNode:
    if _node is None:
        raise RuntimeError("ROS2桥接尚未初始化，请先调用 init_ros_bridge()")
    return _node


def _call(client, request, service_name: str) -> str:
    if not client.wait_for_service(timeout_sec=_CLIENT_TIMEOUT_SEC):
        return (
            f"服务 '{service_name}' 当前不可用（等待超时）。请确认 arm-bridge 容器"
            "（move_group_bridge 节点）已启动并且ROS2网络连通。"
        )
    future = client.call_async(request)
    # 修正：_node 已经在 init_ros_bridge() 里被一个后台线程持续 rclpy.spin()，
    # 用来处理订阅回调/服务响应。这里如果再调用 rclpy.spin_until_future_complete(
    # _node, ...)，等于对同一个节点从另一个线程发起第二次spin，rclpy会直接抛
    # "Executor is already spinning"。既然后台线程已经在处理回调、future会被它
    # 填充结果，这里只需要轮询等待 future.done() 即可，不需要（也不能）自己spin。
    start = time.monotonic()
    while not future.done():
        if time.monotonic() - start > _CLIENT_TIMEOUT_SEC:
            return f"调用服务 '{service_name}' 超时，请检查 arm-bridge 日志。"
        time.sleep(0.05)
    if future.result() is None:
        exc = future.exception()
        return f"调用服务 '{service_name}' 失败：{exc}" if exc else f"调用服务 '{service_name}' 失败或超时。"
    resp = future.result()
    return resp.message


# ---------------------------------------------------------------------
# 以下是暴露给 ROSA Agent 的工具函数
# ---------------------------------------------------------------------


@tool
def move_to_named_pose(pose_name: str) -> str:
    """将机械臂通过MoveIt2规划并执行，移动到一个预设命名姿态。

    :param pose_name: 姿态名称，例如 'home'/'ready'/'准备姿态'（机械臂SRDF中的ready状态）
        或 'extended'/'伸展'（伸展姿态）。
    """
    node = _require_node()
    req = MoveToNamedPose.Request()
    req.pose_name = pose_name
    return _call(node.cli_named_pose, req, "agent/move_to_named_pose")


@tool
def move_joint_relative(joint_index: int, delta_degrees: float) -> str:
    """相对当前角度，通过MoveIt2规划并执行，转动机械臂某一个关节若干度
    （规划过程包含避障碰撞检测，若目标会导致碰撞或不可达，会规划失败并返回原因）。

    :param joint_index: 关节编号，从1到7（对应 panda_joint1 ~ panda_joint7）。
    :param delta_degrees: 相对转动角度（单位：度），正负表示方向。
    """
    node = _require_node()
    req = MoveJointRelative.Request()
    req.joint_index = joint_index
    req.delta_degrees = delta_degrees
    return _call(node.cli_move_joint, req, "agent/move_joint_relative")


@tool
def move_to_cartesian_pose(x: float, y: float, z: float) -> str:
    """通过MoveIt2规划并执行，将机械臂末端(panda_hand)移动到指定的笛卡尔坐标位置
    （单位：米，坐标系为机器人基座 world/panda_link0）。姿态（朝向）保持当前姿态不变。
    目标会先做工作空间范围校验，再由MoveIt做逆运动学求解与避障轨迹规划。

    :param x: 目标位置X坐标（米）
    :param y: 目标位置Y坐标（米）
    :param z: 目标位置Z坐标（米）
    """
    node = _require_node()
    req = MoveToPose.Request()
    req.target_pose.position.x = x
    req.target_pose.position.y = y
    req.target_pose.position.z = z
    req.target_pose.orientation.w = 1.0
    return _call(node.cli_move_pose, req, "agent/move_to_pose")


@tool
def set_gripper(state: str) -> str:
    """控制夹爪张开或闭合（通过MoveIt2的 hand 规划组规划并执行）。

    :param state: 'open' 表示张开夹爪，'close' 表示闭合夹爪。
    """
    node = _require_node()
    req = SetGripper.Request()
    req.state = state
    return _call(node.cli_gripper, req, "agent/set_gripper")


@tool
def get_robot_state() -> str:
    """查询机械臂当前所有关节的实际角度（弧度，来自标准 /joint_states 话题），
    用于状态确认或异常诊断。"""
    node = _require_node()
    state = node.latest_joint_state
    if not state:
        return "尚未收到 /joint_states 数据，请确认 arm-bridge 与 Isaac Sim 是否已正常启动。"
    lines = [f"  {name}: {pos:.4f} rad" for name, pos in state.items()]
    return "当前关节状态：\n" + "\n".join(lines)


@tool
def emergency_stop(activate: bool) -> str:
    """触发或解除急停。触发后，arm_bridge会拒绝一切新的运动规划请求，直至被解除。

    :param activate: True表示触发急停，False表示解除急停。
    """
    node = _require_node()
    req = EmergencyStop.Request()
    req.activate = activate
    return _call(node.cli_estop, req, "estop")


ALL_TOOLS = [
    move_to_named_pose,
    move_joint_relative,
    move_to_cartesian_pose,
    set_gripper,
    get_robot_state,
    emergency_stop,
]
