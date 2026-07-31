"""
bringup.launch.py
-------------------
一次性拉起"MoveIt2 + Isaac Sim 桥接"所需的完整ROS2节点栈（不包含Isaac Sim本身，
Isaac Sim运行在单独的容器/服务中）：

  robot_state_publisher   —— 发布 TF
  ros2_control_node       —— controller_manager，加载 panda 的
                              ros2_control.xacro（hardware_type=isaac），
                              通过 topic_based_ros2_control 与 Isaac Sim 的
                              /isaac_joint_states /isaac_joint_commands 通信
  joint_state_broadcaster —— 把硬件状态转换为标准 /joint_states（MoveIt/RViz消费）
  panda_arm_controller / panda_hand_controller —— 关节轨迹控制器
  estop_gate              —— 急停闸门（本项目自定义）
  move_group_bridge       —— MoveIt2规划桥接（本项目自定义，内部用moveit_py，
                              注意：不再额外启动官方 move_group 节点，避免出现
                              "两个move_group同时抢占执行"的已知问题）

RViz 未包含在此文件中（DGX Spark 常见为无桌面环境，如需可视化调试，
请在开发机上另行运行 `ros2 launch moveit_resources_panda_moveit_config demo_rviz.launch.py`
并把 RViz 指向同一个 ROS_DOMAIN_ID，不要同时启动它自带的 move_group）。
"""

from launch import LaunchDescription
from launch.actions import RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch_ros.actions import Node
from moveit_configs_utils import MoveItConfigsBuilder


def generate_launch_description():
    moveit_config = (
        MoveItConfigsBuilder("moveit_resources_panda")
        .robot_description(
            file_path="config/panda.urdf.xacro",
            mappings={"ros2_control_hardware_type": "isaac"},
        )
        .to_moveit_configs()
    )

    robot_state_publisher = Node(
        package="robot_state_publisher",
        executable="robot_state_publisher",
        output="screen",
        parameters=[moveit_config.robot_description],
    )

    ros2_control_node = Node(
        package="controller_manager",
        executable="ros2_control_node",
        parameters=[
            moveit_config.robot_description,
            str(moveit_config.package_path / "config" / "ros2_controllers.yaml"),
        ],
        output="screen",
    )

    joint_state_broadcaster_spawner = Node(
        package="controller_manager",
        executable="spawner",
        arguments=["joint_state_broadcaster", "--controller-manager", "/controller_manager"],
    )

    panda_arm_controller_spawner = Node(
        package="controller_manager",
        executable="spawner",
        arguments=["panda_arm_controller", "--controller-manager", "/controller_manager"],
    )

    panda_hand_controller_spawner = Node(
        package="controller_manager",
        executable="spawner",
        arguments=["panda_hand_controller", "--controller-manager", "/controller_manager"],
    )

    estop_gate = Node(package="arm_bridge", executable="estop_gate", name="estop_gate", output="screen")

    move_group_bridge = Node(
        package="arm_bridge",
        executable="move_group_bridge",
        name="move_group_bridge",
        output="screen",
    )

    return LaunchDescription(
        [
            robot_state_publisher,
            ros2_control_node,
            joint_state_broadcaster_spawner,
            RegisterEventHandler(
                OnProcessExit(
                    target_action=joint_state_broadcaster_spawner,
                    on_exit=[panda_arm_controller_spawner, panda_hand_controller_spawner],
                )
            ),
            estop_gate,
            move_group_bridge,
        ]
    )
