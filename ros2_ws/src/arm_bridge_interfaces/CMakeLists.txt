cmake_minimum_required(VERSION 3.8)
project(arm_bridge_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(geometry_msgs REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "srv/MoveToNamedPose.srv"
  "srv/MoveToPose.srv"
  "srv/MoveJointRelative.srv"
  "srv/SetGripper.srv"
  "srv/EmergencyStop.srv"
  DEPENDENCIES geometry_msgs
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
