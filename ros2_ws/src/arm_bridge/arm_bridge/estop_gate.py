#!/usr/bin/env python3
"""
estop_gate.py
--------------
独立的急停状态服务：维护一个全局急停标志位，move_group_bridge 在执行任何运动前
都会先查询这个标志位。把急停逻辑独立出来（而不是塞进MoveIt桥接节点内部），
是为了让"任何调用方"（网页UI、命令行、未来接入的物理急停按钮/GPIO）都能直接
调用同一个服务触发/解除急停，不必经过Agent或MoveIt。
"""

import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool

from arm_bridge_interfaces.srv import EmergencyStop


class EstopGate(Node):
    def __init__(self):
        super().__init__("estop_gate")
        self._active = False
        self.srv = self.create_service(EmergencyStop, "estop", self._on_request)
        # 额外发布一个话题，供 move_group_bridge 等节点订阅查询当前急停状态
        # （服务本身是"设置型"接口，不适合用来查询状态）
        self.pub_state = self.create_publisher(Bool, "estop_state", 10)
        self._timer = self.create_timer(0.2, self._publish_state)
        self.get_logger().info("estop_gate 已启动，服务名: /estop，状态话题: /estop_state")

    def _publish_state(self):
        msg = Bool()
        msg.data = self._active
        self.pub_state.publish(msg)

    def _on_request(self, request, response):
        self._active = request.activate
        response.success = True
        response.message = "急停已触发" if self._active else "急停已解除"
        self.get_logger().warn(response.message) if self._active else self.get_logger().info(
            response.message
        )
        return response

    @property
    def active(self) -> bool:
        return self._active


def main():
    rclpy.init()
    node = EstopGate()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
