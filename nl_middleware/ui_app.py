"""
ui_app.py
----------
自然语言控制关节机器人 —— 网页验证入口。

浏览器访问 http://<DGX Spark IP>:7860，输入自然语言指令，
经 ROSA Agent 推理后调用工具，通过ROS2下发到 Isaac Sim 中的机械臂。
"""

import os

import gradio as gr

from agent import build_agent
from ros2_tools import get_robot_state

print("正在初始化 ROSA Agent 与 ROS2 桥接……")
agent = build_agent()
print("初始化完成，Web UI 即将启动。")


def handle_message(message: str, history):
    try:
        result = agent.invoke(message)
        # ROSA 的 invoke 返回字符串或包含 'output' 字段的dict，做兼容处理
        if isinstance(result, dict):
            reply = result.get("output", str(result))
        else:
            reply = str(result)
    except Exception as exc:  # noqa: BLE001
        reply = f"⚠️ 执行出错：{exc}"
    return reply


def refresh_state():
    return get_robot_state.invoke({})


with gr.Blocks(title="自然语言机械臂控制 · DGX Spark + Isaac Sim") as demo:
    gr.Markdown(
        "# 🤖 自然语言机械臂控制\n"
        "输入中文或英文自然语言指令，控制 Isaac Sim 中的 Franka 机械臂。\n\n"
        "示例：`把机械臂移动到准备姿态` / `第3关节转20度` / `张开夹爪` / `回到初始位置`"
    )

    # 不同 Gradio 版本对 Chatbot 的 `type` 参数支持不一致：
    #   - 较早版本(< ~4.44) 不认识 `type` 关键字参数，会直接抛 TypeError
    #   - 较新版本(某些 5.x/6.x) 已将 messages 格式设为默认/唯一格式，
    #     部分构建甚至移除了 `type` 这个显式关键字
    # 用 try/except 做兼容处理，避免因为镜像里实际装到的 gradio 具体版本
    # 与预期不一致而导致容器反复重启。
    try:
        chatbot = gr.Chatbot(label="对话与执行日志", height=420, type="messages")
    except TypeError:
        chatbot = gr.Chatbot(label="对话与执行日志", height=420)
    msg = gr.Textbox(
        label="自然语言指令",
        placeholder="例如：把机械臂移动到准备姿态",
        lines=1,
    )
    with gr.Row():
        send_btn = gr.Button("发送", variant="primary")
        estop_btn = gr.Button("🛑 紧急停止", variant="stop")
        clear_btn = gr.Button("清空对话")

    state_box = gr.Textbox(label="机器人当前关节状态", lines=10, interactive=False)
    refresh_btn = gr.Button("刷新状态")

    def on_send(user_message, chat_history):
        chat_history = chat_history or []
        chat_history.append({"role": "user", "content": user_message})
        reply = handle_message(user_message, chat_history)
        chat_history.append({"role": "assistant", "content": reply})
        return "", chat_history

    def on_estop():
        from ros2_tools import emergency_stop

        emergency_stop.invoke({"activate": True})
        return [{"role": "assistant", "content": "🛑 已触发急停，机械臂已停止响应运动指令。"}]

    send_btn.click(on_send, [msg, chatbot], [msg, chatbot])
    msg.submit(on_send, [msg, chatbot], [msg, chatbot])
    estop_btn.click(on_estop, None, chatbot)
    clear_btn.click(lambda: [], None, chatbot)
    refresh_btn.click(refresh_state, None, state_box)

if __name__ == "__main__":
    demo.queue().launch(
        server_name="0.0.0.0",
        server_port=int(os.getenv("UI_PORT", "7860")),
    )
