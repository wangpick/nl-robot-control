# 自然语言驱动 Isaac Sim 关节机器人 — DGX Spark 部署方案

一句话输入，机械臂在 Isaac Sim 中动起来。

```
用户(网页UI) → 自然语言 → LLM智能体(ROSA/LangChain) → ROS2话题/动作 → Isaac Sim中的Franka机械臂
```

本项目在 **NVIDIA DGX Spark（128GB 统一内存，ARM64/aarch64，Ubuntu 24.04 / DGX OS 7）** 上验证，
全部采用 **Docker + venv** 双重隔离，官方组件（Isaac Sim 官方容器、Isaac ROS、ROS 2 Jazzy、
NASA JPL 开源项目 ROSA）均为稳定可落地的公开发行版本。

---

## 1. 总体架构

| 层 | 组件 | 说明 |
|---|---|---|
| 表现层 | `nl_middleware/ui_app.py` (Gradio Web UI) | 浏览器输入自然语言指令，展示机器人状态与执行日志 |
| 智能体层 | `nl_middleware/agent.py`（基于 [NASA-JPL ROSA](https://github.com/nasa-jpl/rosa)，LangChain ReAct Agent） | 把自然语言解析为"工具调用"（关节运动、夹爪开合、回零点等） |
| 中间桥接层 | `ros2_ws/src/arm_bridge`（自研安全校验 ROS 2 节点） | 对 Agent 下发的目标做限位、限速、急停校验后再转发给 Isaac Sim |
| 仿真层 | `isaac_sim/franka_ros2_scene.py`（Isaac Sim 官方 Franka 场景 + ROS2 Bridge ActionGraph） | 运行在官方 `nvcr.io/nvidia/isaac-sim` 容器（已支持 aarch64 多架构镜像）中的关节机器人 |
| 通信 | ROS 2 Jazzy + Fast DDS，`--net=host` | Isaac Sim 与 ROS2 节点直接通过 DDS 通信，不经过额外网关 |

选型依据（均为 2026 年中经查证的当前状态，非训练记忆臆测）：

- **Isaac Sim 容器已官方支持 aarch64/DGX Spark 多架构镜像**（`nvcr.io/nvidia/isaac-sim:6.0.0`），DGX Spark 上可直接
  `docker compose ... up` 拉起，无需从源码编译。
- **Isaac ROS（NVIDIA 官方）已将 DGX Spark 列为受测平台之一**，ROS 2 版本为 **Jazzy**，DGX Spark 出厂已经预装
  Docker 与 NVIDIA Container Toolkit。
- **NL→机器人指令中间件采用 NASA 喷气推进实验室（JPL）开源的 ROSA**（Apache-2.0，持续维护，官方已在做
  Isaac Sim 直接集成的扩展），基于 LangChain 的 ReAct Agent 范式，比自研 Prompt 拼接方案更稳定、更易审计。

---

## 2. 目录结构（本交付包）

```
nl-robot-control/
├── README.md                       # 本文档（安装部署 + 使用说明）
├── docker-compose.yml               # 一键编排：isaac-sim / arm-bridge / nl-middleware
├── .env.example                     # 环境变量样例（LLM Key、ROS_DOMAIN_ID等）
├── isaac_sim/
│   └── franka_ros2_scene.py         # Isaac Sim standalone 脚本：加载Franka+ROS2 ActionGraph
├── ros2_ws/
│   └── src/arm_bridge/              # 安全校验ROS2包（限位/限速/急停）
│       ├── package.xml
│       ├── setup.py
│       ├── resource/arm_bridge
│       └── arm_bridge/
│           ├── __init__.py
│           └── safety_node.py
├── nl_middleware/
│   ├── Dockerfile                   # ROS2 Jazzy基础 + venv隔离安装ROSA/LangChain/Gradio
│   ├── requirements.txt
│   ├── entrypoint.sh                # 容器内创建venv、source ROS2、启动UI
│   ├── ros2_tools.py                # LangChain @tool：封装ROS2话题收发
│   ├── agent.py                     # ROSA Agent 组装（人格、安全约束、工具集）
│   └── ui_app.py                    # Gradio网页：自然语言输入框 + 状态展示
└── scripts/
    ├── 01_check_host.sh             # 检查驱动/Docker/NVIDIA Container Toolkit
    ├── 02_pull_images.sh            # 拉取Isaac Sim官方镜像与基础镜像
    ├── 03_build_and_run.sh          # 一键构建并启动全部容器
    └── 04_send_test_commands.sh     # 命令行冒烟测试（不经过UI）
```

---

## 3. 硬件与系统前提

- NVIDIA DGX Spark（GB10 Grace Blackwell，128GB 统一内存），DGX OS 7 / Ubuntu 24.04（ARM64）。
- 驱动 ≥ 580.95.05（DGX Spark 推荐版本），`nvidia-smi` 能正常显示 `NVIDIA GB10`。
- DGX Spark 出厂已预置 Docker 与 NVIDIA Container Toolkit；如是自装 Ubuntu Server，需要参考
  NVIDIA 官方仓库补装（脚本 `01_check_host.sh` 会自动检测并给出修复建议）。
- 磁盘建议预留 ≥ 60GB（Isaac Sim 镜像 + 缓存）。
- 需要一个可用的 LLM：推荐使用云端 API（Anthropic Claude 或 OpenAI GPT-4o，稳定性最好，工具调用能力强）；
  如需完全离线，DGX Spark 128GB 统一内存可通过 Ollama 本地跑 30B~70B 级模型（如 Qwen2.5-32B-Instruct、
  Llama-3.3-70B-Instruct 的 4bit 量化版），但 ROSA 官方文档指出 8B 级小模型的工具调用可靠性较差，
  **不建议用 8B 以下模型做机器人控制**。

---

## 4. 详细安装部署步骤

### 步骤 0：主机自检

```bash
cd nl-robot-control
chmod +x scripts/*.sh
./scripts/01_check_host.sh
```

该脚本会检查：`uname -m`（应为 aarch64）、`nvidia-smi`、`docker info | grep Runtimes`（应含 nvidia）、
`docker run --rm --gpus all ubuntu:24.04 bash -lc "echo GPU_OK"`。若 NVIDIA Container Toolkit 缺失，脚本给出
DGX Spark 官方仓库安装命令提示（不会静默失败）。

### 步骤 1：NGC 登录（拉取 Isaac Sim 官方镜像需要）

```bash
# 安装 ARM64 版 NGC CLI（如未预装），并在 https://ngc.nvidia.com 获取 API Key
ngc config set
docker login nvcr.io   # Username: $oauthtoken  Password: <你的NGC API Key>
```

### 步骤 2：配置环境变量

```bash
cp .env.example .env
# 编辑 .env：
#   ANTHROPIC_API_KEY=sk-ant-xxxx      （或使用 OPENAI_API_KEY）
#   ROS_DOMAIN_ID=42
#   ISAAC_SIM_IMAGE=nvcr.io/nvidia/isaac-sim:6.0.0
```

### 步骤 3：拉取镜像

```bash
./scripts/02_pull_images.sh
```

内部执行（DGX Spark 上 Isaac Sim 镜像为多架构镜像，会自动拉取 aarch64 版本）：

```bash
docker pull nvcr.io/nvidia/isaac-sim:6.0.0
docker pull arm64v8/ros:jazzy
```

### 步骤 4：一键构建与启动

```bash
./scripts/03_build_and_run.sh
```

等价于：

```bash
docker compose --env-file .env up --build -d
```

`docker-compose.yml` 会启动 3 个容器（详见第 5 节），Isaac Sim 以 GUI/流式模式启动
（局域网浏览器访问 `http://<DGX Spark IP>:8211` 即可看到 3D 场景，也可用 Omniverse Streaming Client）。

### 步骤 5：打开自然语言控制网页

浏览器访问：`http://<DGX Spark IP>:7860`

在输入框中输入例如：

```
把机械臂移动到准备姿态
抬起第2关节15度
张开夹爪
回到初始位置
```

网页会显示 ROSA Agent 的推理过程（reasoning）与实际下发的关节目标，Isaac Sim 视窗中机械臂随之运动。

### 步骤 6（可选）：命令行冒烟测试，绕开网页直接验证链路

```bash
./scripts/04_send_test_commands.sh
```

---

## 5. docker-compose 服务说明

| 服务名 | 基础镜像 | 隔离方式 | 作用 |
|---|---|---|---|
| `isaac-sim` | `nvcr.io/nvidia/isaac-sim:6.0.0`（官方，aarch64多架构） | Docker容器隔离 | 加载 `franka_ros2_scene.py`，启动 ROS2 Bridge ActionGraph，发布 `/joint_states`，订阅 `/joint_command` |
| `arm-bridge` | `arm64v8/ros:jazzy` | Docker容器隔离，colcon workspace | 安全校验节点：限位/限速/急停后转发到 Isaac Sim |
| `nl-middleware` | 自定义（基于 `arm64v8/ros:jazzy`），容器内额外用 **venv** 隔离 Python 依赖 | Docker + venv 双重隔离 | ROSA Agent + Gradio 网页 UI |

三者共用 `network_mode: host`，与 Isaac Sim ROS2 Bridge 官方文档中推荐的 `--net=host` 方式一致，
保证 DDS 发现在同一台 DGX Spark 主机内互通。

---

## 6. 为什么这样选型（稳定性论证）

1. **Isaac Sim 官方容器**：不采用"源码编译"路线作为默认路径（编译路线在文档中作为备选保留于
   `scripts/00_build_from_source_optional.md` 说明中），因为官方多架构容器已验证可在 DGX Spark 上通过
   `docker compose up` 直接运行，减少构建失败面。
2. **ROS 2 Jazzy**：Isaac Sim 6.0 官方 ROS2 教程与 Isaac ROS 官方文档均以 Jazzy 为测试基线，DGX Spark 平台
   同样列为 Isaac ROS 的官方受测平台。
3. **ROSA 而非自研 Prompt 拼接**：ROSA（PyPI 包名 `jpl-rosa`）是 NASA JPL 在 2024 年开源、持续维护至今的
   项目，核心机制是 LangChain 的工具调用（`@tool`）+ ReAct 推理循环，天然支持"先推理、后执行、可解释、
   可加安全护栏"，相比直接让 LLM 输出裸 JSON/代码再 `exec`，可控性和可审计性显著更好。NASA JPL 官方也已
   另开 `nasa-jpl/rosa-isaacsim` 仓库专做 Isaac Sim 扩展集成，方向与本项目一致，后续可直接对接。
4. **arm-bridge 独立安全节点**：即使上层 LLM 出现"幻觉"（例如要求关节转 300 度），下层 ROS2 节点也会
   按 URDF 关节限位与最大角速度做硬性裁剪，并暴露 `/estop` 话题，符合"可落地执行、稳定可靠"的工程要求，
   不把安全全部寄托于 Prompt。
5. **conda/venv + Docker 双隔离**：Docker 保证系统级（CUDA/ROS2/驱动）环境不受 Python 依赖污染；
   容器内部再用 venv（`--system-site-packages`，见 `nl_middleware/entrypoint.sh`）隔离 ROSA/LangChain 等
   Python 依赖，既能复用 apt 安装的 `rclpy`，又不会把 pip 包装进系统 Python，方便后续调试和依赖升级回滚。

---

## 7. 常见问题排查

- **`ros2 node list` 里没有 `move_group_bridge`，`ros2 service call` 永远卡住**：这不是DDS/网络问题，
  是节点在初始化 `MoveItPy` 时直接崩溃退出了。查看 `docker compose logs arm-bridge` 如果看到
  `Failed to load any planning pipelines.` / `RuntimeError: Failed to load planning pipelines from
  parameter server`，说明是 `MoveItConfigsBuilder` 少链了 `.planning_pipelines(pipelines=["ompl"])`
  （已在 `move_group_bridge.py` 中修正，同时补上了 `.trajectory_execution()`）。这类问题的排查思路都是
  先看 `docker compose logs arm-bridge` 里有没有 Python Traceback，而不是先怀疑网络层。
- **`ros2 service list` 能看到服务，但 `ros2 service call` 一直卡在 "waiting for service to
  become available"**（或 `topic echo` 报 "A message was lost!!!"）：这是 `network_mode: host` +
  多网卡/虚拟网卡环境下 FastDDS 多播发现不稳定的典型症状（DGX Spark、云主机上较常见）。项目默认已经把
  `RMW_IMPLEMENTATION` 从 `rmw_fastrtps_cpp` 换成了 `rmw_cyclonedds_cpp`（Isaac Sim 的 Jazzy 内部库
  官方自带编译好的 CycloneDDS，三个容器统一切换是安全的）。如果你是从旧版本升级上来、`.env` 里还锁着
  `rmw_fastrtps_cpp`，改成 `rmw_cyclonedds_cpp` 后 `docker compose up -d --force-recreate` 重启三个容器。
- **`docker run --gpus all` 报错找不到 GPU**：确认 NVIDIA Container Toolkit 已安装且 `docker info` 中
  `Default Runtime` 为 `nvidia`；DGX Spark 出厂已预装，重装系统后需手动补装。
- **构建 `arm-bridge` / `nl-middleware` 时卡在 `Could not connect to packages.ros.org` 或
  `Unable to locate package ros-jazzy-xxx`**：`packages.ros.org`（ROS2官方apt源）在部分网络下会连接超时。
  两个 Dockerfile 已内置 `pick_ros2_mirror.sh`：构建时会先用TCP连通性探测（而非依赖
  `apt-get update` 的退出码——该命令即使某个源连不通也常返回0，只打印警告，不能用来判断），
  自动在"官方源 → 清华镜像 → 中科大镜像"之间选出真正可达的一个再继续安装。
  如果三个都探测失败，说明宿主机本身出网有问题，请先在宿主机上直接
  `curl -I --max-time 10 https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu/dists/noble/InRelease` 排查，
  或在 `.env` 里设置 `ROS2_APT_BASE_URL` 显式指定一个你确认能访问的源后
  `docker compose build --no-cache arm-bridge nl-middleware` 重新构建。
- **rosdep/apt 提示 "Packages were downgraded and -y was used without --allow-downgrades"**：这是 DGX Spark
  已知问题（系统包版本比 Isaac ROS 锁定版本新），`scripts/03_build_and_run.sh` 中已对 arm-bridge 镜像的
  `rosdep install` 步骤加了 `--allow-downgrades`。
- **Isaac Sim 画面连不上/黑屏**：详细的启动与GUI连接步骤见下面"9. 完整操作流程"一节。最容易忽略的两点：
  ① 必须等终端日志出现类似 `... loaded` 的完整加载提示后再连客户端，加载中连接会黑屏；
  ② WebRTC 用的是 TCP 49100（信令）+ UDP 47998（媒体流）这两个端口，不是旧版本文档里常见的 8211，
  DGX Spark 本机防火墙如果开着，需要放行这两个端口。
- **本地大模型工具调用不稳定**：优先用云端 API Key；若必须离线，模型建议 ≥ 30B 参数量，并在
  `nl_middleware/agent.py` 中把 `temperature` 调低（默认已设为 0）以提升工具调用的确定性。
- **机械臂动作过大/危险**：检查 `ros2_ws/src/arm_bridge/arm_bridge/estop_gate.py` 中的关节限位/急停逻辑
  是否与实际机器人一致，这是最后一道硬件安全闸门；也可以直接在 Gradio 网页点"紧急停止"按钮实测。

---

## 8. 后续可扩展方向

- 把 `arm_bridge` 的关节限位表改为从 URDF 自动解析（当前为显式常量，便于第一版审查与验收）。
- 接入语音输入（ASR）替换/补充网页文本框。
- 用 Isaac ROS 的感知节点（如 `isaac_ros_visual_slam`、`isaac_manipulator`）把"抓取那个红色方块"这类
  依赖视觉定位的指令接入 ROSA 工具集（当前版本工具集只覆盖关节空间运动，不含视觉抓取）。

---

## 9. 完整操作流程：启动 Isaac Sim 与 GUI 仿真效果演示

这一节详细拆解"从零启动"到"网页输入一句话、Isaac Sim 画面里机械臂真的动起来"的每一步，
重点是 Isaac Sim 的启动方式和 GUI 画面怎么看。

### 9.1 先单独起 Isaac Sim（不要一次性 `docker compose up` 全部服务）

Isaac Sim 首次启动耗时明显长于其他两个容器（要拉取 `moveit2_tutorials` 仓库、加载 Kit
渲染引擎、编译/缓存着色器），建议先单独起它、确认真正加载完成后，再起 `arm-bridge` 和
`nl-middleware`，避免相互干扰导致误判"哪一步卡住了"。

```bash
cd ~/nl-robot-control
docker compose up -d isaac-sim
docker compose logs -f isaac-sim
```

**这一步内部实际发生的事情**（对应 `docker-compose.yml` 里 `isaac-sim` 服务的 `command`，
实际执行的是 `isaac_sim/run_isaac_moveit.sh --headless --livestream`）：

1. 首次运行会先 `git clone` MoveIt 官方的 `moveit2_tutorials` 仓库到容器内的
   `/workspace/moveit2_tutorials`（这个目录挂载在具名卷 `isaac-moveit-tutorials` 上，
   所以只有第一次启动会克隆，之后重启容器不会重新拉取）。
2. 用 Isaac Sim 内置 Python 环境（`./python.sh`）执行仓库里 MoveIt/PickNik 官方维护的
   `isaac_moveit.py` 标准教程脚本，加载 Franka Panda 机械臂场景，并搭建好 ROS2 Bridge：
   发布 `/isaac_joint_states`（机械臂当前关节状态），订阅 `/isaac_joint_commands`
   （`topic_based_ros2_control` 下发的目标关节值）。
3. `--livestream` 参数保留一个内部 viewport 用于向外推流画面（`--headless` 只是不在容器本地
   弹窗口，画面仍然会被渲染出来，通过 WebRTC 推给远程客户端）。

**怎么判断"真的启动完成了"**：日志里持续刷新一些资产加载、扩展加载信息是正常现象，
重点看有没有出现类似 **`...Isaac Sim ... loaded`**（具体措辞随版本略有出入，但一定会有一行
明确的"加载完成"提示）。在这行出现之前就去连接 GUI 客户端，大概率只会看到黑屏。
首次启动（含拉仓库、编译着色器缓存）在 DGX Spark 上一般是几分钟量级，之后重启会快很多
（着色器缓存已经落盘在具名卷里）。

### 9.2 通过 GUI 查看仿真画面

Isaac Sim 跑在容器里、以 `--headless --livestream` 方式启动，**不会**在 DGX Spark 本机弹出一个
窗口——画面是通过 WebRTC 推流出来的，需要用专门的客户端连接查看。`docker-compose.yml` 里
`isaac-sim` 服务用的是 `network_mode: host`，这是 NVIDIA 官方文档里 WebRTC 直播功能**必须**的
前提条件（不能用 `-p` 端口映射，否则容器内部拿不到宿主机真实 IP，信令能连上但画面推不出来）。

**方式A（推荐，局域网内最简单）：Isaac Sim WebRTC Streaming Client 原生客户端**

1. 在你用来看画面的电脑（Windows/macOS/Linux 均可，不需要很强的 GPU）上，去 NVIDIA Isaac Sim
   文档的 "Latest Release" 页面下载对应平台的 **Isaac Sim WebRTC Streaming Client** 安装包并安装。
2. 确认 DGX Spark 和这台电脑在同一局域网内，拿到 DGX Spark 的局域网 IP（`ip addr` 或路由器后台查）。
3. 需要放行两个端口（如果 DGX Spark 开了本机防火墙 ufw/firewalld）：
   - **TCP 49100**（信令）
   - **UDP 47998**（媒体流，这个必须放行，只开 TCP 端口画面推不出来）
4. 打开客户端，Server 一栏填 DGX Spark 的局域网 IP，点击 Connect。
5. 连上后就能看到 Isaac Sim 完整的 3D 视口画面，跟本地打开一样可以用鼠标拖动/缩放视角、
   点开左侧 Stage 面板看场景树（能看到加载进来的 Franka Panda 机械臂模型）。

> 每个 Isaac Sim 实例同一时间只能被一个 Streaming Client 连接；如果显示"连接被占用"之类的错误，
> 说明已经有另一个客户端连着了（先断开那一个）。

**方式B（备选，浏览器直接看，免装客户端）：NVIDIA 官方 Web Viewer**

NVIDIA 官方在 `IsaacSim` 仓库的 `tools/docker/` 下提供了一份"Isaac Sim + 浏览器端 WebRTC 查看器"
的 Docker Compose 配置，文档里**明确把 DGX Spark 列为该 Web Viewer 支持的平台**，比原生客户端更适合
"投屏演示/远程汇报"场景（打开一个链接就能看，不用给每个观众都装客户端）。这个 Web Viewer 和我们
项目里的 `isaac-sim` 服务是两回事，如果想用，需要参照 NVIDIA 官方 `IsaacSim` 仓库的
`tools/docker/docker-compose.yml`，把里面的 web viewer 服务追加到本项目的 `docker-compose.yml` 里
（因为它们背后连的都是同一个 Isaac Sim 实例的 WebRTC 信令，加一个 web viewer 容器即可，不需要额外
再起一个 Isaac Sim）。这一步官方文档变化较快，建议部署前直接查最新的
`https://docs.isaacsim.omniverse.nvidia.com/latest/installation/install_container.html`
里 "Docker Compose" 一节确认具体的 compose 片段。

### 9.3 GUI 看到画面后，先用命令行验证 ROS2 数据链路是否通

在正式用网页做自然语言演示之前，建议先用一条命令确认 Isaac Sim 确实在发布关节状态，
这样如果后面网页操作没反应，能立刻判断是"上层Agent/服务的问题"还是"Isaac Sim本身没起来"：

```bash
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && timeout 3 ros2 topic echo /isaac_joint_states --once"
```

能看到一段 `sensor_msgs/JointState` 消息（7个 `panda_joint*` + 2个 `panda_finger_joint*` 的当前角度），
说明 Isaac Sim ↔ ROS2 这一段链路是通的。

### 9.4 起剩下两个服务，打开自然语言控制网页

```bash
docker compose up -d arm-bridge
docker compose logs -f arm-bridge
# 看到 estop_gate / move_group_bridge / ros2_control_node 等节点陆续 "started" 且没有报错后：
docker compose up -d nl-middleware
docker compose logs -f nl-middleware
# 看到 "初始化完成，Web UI 即将启动。" 之后：
```

浏览器打开 `http://<DGX Spark IP>:7860`。

### 9.5 完整演示：自然语言 → GUI 画面里机械臂动起来

在网页的输入框里依次尝试（建议演示时保持 GUI 画面和网页窗口并排放，效果更直观）：

1. **`把机械臂移动到准备姿态`**
   - 网页对话区会显示 ROSA Agent 的推理过程和最终执行结果；
   - 这句话背后的完整链路是：ROSA Agent 推理 → 调用 `move_group_bridge` 提供的
     ROS2 服务（`arm_bridge_interfaces/srv/MoveToNamedPose` 等自定义接口）→
     `move_group_bridge` 内部用 `moveit_py` 做碰撞检测/轨迹规划 → 规划结果交给
     `panda_arm_controller`（`FollowJointTrajectory` 控制器）执行 → 通过
     `topic_based_ros2_control` 发布到 `/isaac_joint_commands` → Isaac Sim 的
     `ArticulationController` 应用到场景里的 Franka 模型；
   - **GUI 画面里能直接看到机械臂平滑地摆动到准备姿态**（不是瞬间跳变，因为是MoveIt规划出的
     平滑轨迹，不是原始版本里直接teleport关节角度）。
2. **`第3关节转20度`** —— 观察 GUI 画面里第3个关节转动，同时可以点网页上的"刷新状态"按钮，
   核对显示的关节角度数值确实变化了约20度（换算成弧度）。
3. **`张开夹爪`** / **`闭合夹爪`** —— 观察 GUI 画面里夹爪手指开合。
4. **`回到初始位置`** —— 验证能可靠地回到零点，适合作为每轮演示的收尾动作。
5. 演示"安全闸门"效果：点网页上的"紧急停止"按钮（或直接说"紧急停止"），再输入一个运动指令，
   应该会被拒绝执行，GUI 画面里机械臂保持不动；网页会提示急停生效中。

### 9.6 停止与清理

```bash
# 只停止不删除（下次 docker compose up -d 能快速恢复，着色器缓存等都保留在具名卷里）
docker compose stop

# 彻底清理（含清空Isaac Sim缓存卷，下次会重新拉取moveit2_tutorials、重新编译缓存，会慢很多）
docker compose down -v
```

---

## 10. 完整测试与验证流程（Checklist，每一步都给出"通过标准"）

这一节是系统性的验收清单，按顺序做，每一步都写清楚"看到什么才算通过"，出问题也方便定位是哪一层的锅。
前提：已装好 **Isaac Sim WebRTC Streaming Client** 客户端。

### 阶段0：环境自检

```bash
cd ~/nl-robot-control
./scripts/01_check_host.sh
```
**通过标准**：全部是 ✅，没有 ❌。有 ❌ 先解决，不要往下走。

```bash
cat .env   # 确认 ANTHROPIC_API_KEY 或 OPENAI_API_KEY 至少填了一个，RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
docker compose config -q && echo "compose文件语法OK"
```

### 阶段1：单独启动并验证 Isaac Sim

```bash
docker compose up -d isaac-sim
docker compose logs -f isaac-sim
```
**通过标准**：日志里能看到 `Loaded robot model 'panda'` 之类的加载信息，最终出现明确的"加载完成"提示行（不再持续刷新新内容、日志趋于平静）。首次启动因为要 clone `moveit2_tutorials` + 编译着色器缓存，5~15分钟量级都正常，**不要在这之前判定失败**。

看到加载完成后，`Ctrl+C` 退出 `logs -f`（不会停止容器，只是退出跟随）。

### 阶段2：用 WebRTC Streaming Client 连接，确认画面

1. 打开 Isaac Sim WebRTC Streaming Client。
2. Server 地址填 DGX Spark 的**局域网IP**（不是 `localhost`，除非客户端和 Isaac Sim 真的在同一台机器上）。
3. 点 Connect。

**通过标准**：
- 几秒内出现 3D 视口画面（不是一直黑屏转圈）；
- 左侧 Stage 面板的场景树里能看到 `panda` 相关的 prim（机械臂模型已加载）；
- 画面里能看到 Franka Panda 机械臂模型立在地面上，处于初始姿态。

**不通过怎么办**：
- 一直黑屏 → 回到阶段1确认日志真的完全加载完了再连；
- 连接不上/超时 → 检查 DGX Spark 防火墙有没有放行 **TCP 49100 + UDP 47998**；
- 提示"连接被占用" → 已经有另一个客户端连着，先关掉那个。

### 阶段3：验证 Isaac Sim ↔ ROS2 数据链路（还不涉及 arm-bridge/MoveIt）

```bash
docker exec -it isaac-sim bash -lc \
  "source /opt/ros/jazzy/setup.bash 2>/dev/null; ros2 topic list" 2>/dev/null || \
( docker compose up -d arm-bridge && \
  docker exec -it arm-bridge bash -lc \
    "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && timeout 5 ros2 topic echo /isaac_joint_states --once" )
```
> **注意**：不要用原始的 `arm64v8/ros:jazzy` 镜像起临时容器来测——那个镜像本身没装 CycloneDDS
> （`librmw_cyclonedds_cpp.so` 不存在），会报 `RMW implementation not installed`。CycloneDDS 只装在
> 我们自己构建的 `arm-bridge`/`nl-middleware` 镜像里，直接用 `docker exec` 进已经在跑的 `arm-bridge`
> 容器测最省事，环境变量也已经由 `docker-compose.yml` 配置好，不用自己传。
**通过标准**：能看到一段 `sensor_msgs/JointState`，`name` 字段里有 `panda_joint1`~`panda_joint7` 和两个 `panda_finger_joint*`。

**不通过怎么办**：说明 Isaac Sim 内部的 ROS2 Bridge 没起来或 `RMW_IMPLEMENTATION`/`ROS_DOMAIN_ID` 跟其他容器不一致，回查 `docker-compose.yml` 里三个服务的环境变量是否都是 `ROS_DOMAIN_ID=42` + `rmw_cyclonedds_cpp`。

### 阶段4：启动 arm-bridge，验证全部节点存活（这是历史上最容易崩的一环）

```bash
docker compose up -d arm-bridge
sleep 15
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && ros2 node list"
```
**通过标准**：应该看到这 10 个节点全部在列，**尤其是 `/move_group_bridge`**（这是历史上最容易因为 MoveItPy 配置问题崩溃退出的节点）：
```
/controller_manager
/estop_gate
/joint_state_broadcaster
/move_group_bridge          <- 重点确认这个在
/panda_arm_controller
/panda_hand_controller
/pandafakesystem
/pandahandfakesystem
/robot_state_publisher
/topic_based_ros2_control_PandaFakeSystem
/topic_based_ros2_control_PandaHandFakeSystem
```

**不通过怎么办**：`docker compose logs arm-bridge | grep -B5 -A 30 "Traceback"`，把 Traceback 对照 `move_group_bridge.py` 里的代码行号定位。

再确认一下服务都注册好了：
```bash
docker exec -it arm-bridge bash -lc \
  "source /opt/ros/jazzy/setup.bash && source /ros2_ws/install/setup.bash && ros2 service list | grep -E 'agent|estop'"
```
**通过标准**：能看到 `/agent/move_to_named_pose`、`/agent/move_to_pose`、`/agent/move_joint_relative`、`/agent/set_gripper`、`/estop` 这5个。

### 阶段5：命令行冒烟测试（不经过LLM，直接验证MoveIt2规划链路）

```bash
./scripts/04_send_test_commands.sh
```
**每一步的通过标准**：
- 测试1：列出上面5个服务 → 通过；
- 测试2：能看到一段 `/joint_states`（跟阶段3看到的类似，多了 `velocity`/`effort` 字段）→ 通过；
- 测试3：`move_to_named_pose('ready')` 几秒内返回 `success: true`，**同时 WebRTC 画面里机械臂应该能看到平滑摆动到准备姿态** → 这是本项目最核心的一步，必须通过；
- 测试4：急停后再调用，返回 `success: false` 且 `message` 里包含"急停生效中" → 通过；
- 测试5：解除急停成功。

**测试3不通过怎么办**：`docker compose logs arm-bridge` 看 `move_group_bridge` 有没有新的报错；如果服务调用直接卡住不返回，大概率是 `ros2_tools.py`/自定义客户端节点又踩到了 rclpy 的 spin 冲突（参考第7节troubleshooting），但这里是纯 `ros2 service call` 命令行工具调用，不涉及我们自己写的客户端代码，理论上不会有这个问题，如果卡住更可能是 MoveIt 规划本身失败或 controller 没激活。

### 阶段6：启动 nl-middleware，验证网页可访问

```bash
docker compose up -d nl-middleware
docker compose logs -f nl-middleware
```
**通过标准**：看到 `正在初始化 ROSA Agent 与 ROS2 桥接……` 然后 `初始化完成，Web UI 即将启动。`，没有 Traceback。

浏览器打开 `http://<DGX Spark IP>:7860`。
**通过标准**：页面正常渲染出对话框、输入框、"刷新状态"按钮，不是白屏/报错页。

点一下"刷新状态"：
**通过标准**：应该显示9个关节的当前角度（跟阶段5测试2看到的数值一致或相近），而不是"尚未收到 /joint_states 数据"。

### 阶段7：端到端自然语言测试（重点：网页操作 + WebRTC画面 双屏对照观察）

建议把 WebRTC Streaming Client 窗口和浏览器网页窗口并排放。依次输入，每条都对照"网页返回"和"画面动作"两边：

| # | 输入 | 网页应返回 | 画面应发生 |
|---|---|---|---|
| 1 | `把机械臂移动到准备姿态` | 执行成功的推理过程+结果 | 机械臂平滑摆动到ready姿态 |
| 2 | `第3关节转20度` | 成功，说明转动了多少弧度 | 第3个关节可见转动 |
| 3 | （点"刷新状态"） | 关节3角度比之前多约0.35弧度(20度) | — |
| 4 | `张开夹爪` | 成功 | 夹爪手指分开 |
| 5 | `闭合夹爪` | 成功 | 夹爪手指闭合 |
| 6 | （点"紧急停止"按钮） | 提示急停已触发 | 无动作 |
| 7 | `回到初始位置` | **应被拒绝**，提示急停生效中 | 机械臂保持不动（这一步验证安全闸门） |
| 8 | 再次点"紧急停止"解除（或输入解除急停指令，若UI支持） | 提示急停已解除 | — |
| 9 | `回到初始位置` | 成功 | 机械臂回到零位 |

全部9步都符合预期 → **端到端验收通过**。

### 阶段8：异常恢复测试（可选，但强烈建议做一次）

验证"某个容器意外重启后，其余部分不受影响"：
```bash
docker compose restart arm-bridge
sleep 15
# 再跑一遍阶段4、阶段5的检查，确认arm-bridge重新起来后一切照旧
```
**通过标准**：`arm-bridge` 重启后，`isaac-sim` 和 `nl-middleware` 不需要跟着重启，重新连接后功能恢复正常。

### 阶段9：清理

```bash
docker compose down        # 停止且删除容器（保留数据卷，下次快速恢复）
# 或
docker compose down -v     # 连数据卷也清掉（下次会重新拉仓库、重新编译缓存）
```

---

**验收标准汇总**：阶段0~7 全部通过，即完整具备"自然语言 → Isaac Sim GUI里机械臂真实动作"的可演示能力；阶段8通过则说明系统具备基本的容错/可恢复性，可以进入更长时间的连续使用/演示阶段。
