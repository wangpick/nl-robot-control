#!/bin/bash
# 冒烟测试：直接对 arm-bridge 容器暴露的ROS2服务发起调用，验证
# "MoveIt2规划 -> ros2_control -> Isaac Sim /isaac_joint_commands -> 机械臂运动
#  -> /isaac_joint_states -> joint_state_broadcaster -> /joint_states" 整条链路，
# 不依赖 LLM / 网页UI，用于快速定位是ROS2/MoveIt链路问题还是Agent/LLM问题。
set -euo pipefail

echo "== 测试1：查看当前可用服务 =="
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && ros2 service list | grep agent"

echo ""
echo "== 测试2：查询当前关节状态 =="
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && timeout 3 ros2 topic echo /joint_states --once" || true

echo ""
echo "== 测试3：调用 move_to_named_pose('ready')，触发MoveIt2规划+执行 =="
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && \
   ros2 service call /agent/move_to_named_pose arm_bridge_interfaces/srv/MoveToNamedPose \"{pose_name: 'ready'}\""

echo ""
echo "== 测试4：触发急停后再次调用（预期被拒绝） =="
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && \
   ros2 service call /estop arm_bridge_interfaces/srv/EmergencyStop \"{activate: true}\""
sleep 1
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && \
   ros2 service call /agent/move_to_named_pose arm_bridge_interfaces/srv/MoveToNamedPose \"{pose_name: 'extended'}\""
echo "  (预期 response.success=false，message中包含 '急停生效中')"

echo ""
echo "== 测试5：解除急停 =="
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && \
   ros2 service call /estop arm_bridge_interfaces/srv/EmergencyStop \"{activate: false}\""

echo ""
echo "冒烟测试完成。"
