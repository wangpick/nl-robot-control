"""
agent.py
---------
组装 ROSA（NASA JPL 开源 ROS Agent）智能体：绑定关节机器人专用工具集
（ros2_tools.py），并设置安全导向的系统提示词（RobotSystemPrompts）。
"""

import os

from rosa import ROSA, RobotSystemPrompts

from ros2_tools import ALL_TOOLS, init_ros_bridge

PROMPTS = RobotSystemPrompts(
    embodiment_and_persona=(
        "你是运行在 NVIDIA Isaac Sim 仿真环境中的一台 7 自由度关节机械臂（Franka Panda）的控制助手。"
        "你通过调用工具来控制机械臂运动，不能直接输出关节角度让用户自己执行。"
    ),
    about_your_operators=(
        "操作者是通过网页自然语言输入框与你交互的机器人开发/调试人员，中文或英文输入均可。"
    ),
    critical_instructions=(
        "1. 任何运动指令执行前，如无法确定具体数值（例如用户说“动一下”但未说明方向/幅度），"
        "先用较小幅度（例如10度）试探性执行，并在回复中说明这是试探性动作。\n"
        "2. 每次执行运动类工具后，建议调用 get_robot_state 核实执行结果。\n"
        "3. 如果用户的指令明显危险或表述为紧急停止/出错/撞到东西，优先调用 emergency_stop(True)。\n"
        "4. 不要编造未提供的工具或话题名称，只能使用已绑定的工具。"
    ),
    constraints_and_guardrails=(
        "所有运动指令最终都通过 MoveIt2 做逆运动学求解与避障轨迹规划后才会执行，"
        "规划失败（不可达/发生碰撞）会被拒绝并返回原因；此外存在独立的急停闸门，"
        "急停生效时一切运动请求都会被拒绝。但你仍应尽量给出合理、保守的目标值，"
        "不要主动要求超出常识范围的动作。"
    ),
)


def build_llm():
    """根据环境变量选择LLM：优先云端API（更稳定），否则回退本地Ollama。"""
    use_local = os.getenv("USE_LOCAL_OLLAMA", "false").lower() == "true"

    if not use_local and os.getenv("ANTHROPIC_API_KEY"):
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model="claude-sonnet-4-5", temperature=0)

    if not use_local and os.getenv("OPENAI_API_KEY"):
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model="gpt-4o", temperature=0)

    if use_local:
        from langchain_ollama import ChatOllama

        return ChatOllama(
            base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
            model=os.getenv("OLLAMA_MODEL", "qwen2.5:32b-instruct"),
            temperature=0,
        )

    raise RuntimeError(
        "未配置任何可用LLM：请在 .env 中设置 ANTHROPIC_API_KEY / OPENAI_API_KEY，"
        "或将 USE_LOCAL_OLLAMA 设为 true 并配置本地 Ollama。"
    )


def build_agent() -> ROSA:
    init_ros_bridge()
    llm = build_llm()
    agent = ROSA(
        ros_version=2,
        llm=llm,
        tools=ALL_TOOLS,
        prompts=PROMPTS,
        verbose=True,
    )
    return agent
