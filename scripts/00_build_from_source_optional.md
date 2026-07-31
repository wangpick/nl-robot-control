# （可选/备用）从源码编译 Isaac Sim

本项目默认使用 NVIDIA 官方多架构容器镜像 `nvcr.io/nvidia/isaac-sim:6.0.0`（见 `docker-compose.yml`），
**不需要**执行本文件中的步骤。以下仅作为容器镜像不可用时的备用方案记录。

```bash
sudo apt update && sudo apt install -y gcc-11 g++-11
sudo update-alternatives --install /usr/bin/gcc gcc /usr/bin/gcc-11 200
sudo update-alternatives --install /usr/bin/g++ g++ /usr/bin/g++-11 200

git clone -b main https://github.com/isaac-sim/IsaacSim.git isaacsim
cd isaacsim
git lfs install && git lfs pull

# DGX Spark 为 aarch64，构建脚本会自动识别平台；如遇编译器版本检查报错，
# 可加 --skip-compiler-version-check（不建议在生产环境长期使用）
./build.sh

export ISAACSIM_PATH="${PWD}/_build/linux-aarch64/release"
export ISAACSIM_PYTHON_EXE="${ISAACSIM_PATH}/python.sh"
```

编译耗时约 10-15 分钟（DGX Spark Grace CPU 全核编译），产物位于
`_build/linux-aarch64/release`。编译后可将 `isaac_sim/franka_ros2_scene.py`
替换本项目容器内的启动脚本路径，用 `$ISAACSIM_PYTHON_EXE franka_ros2_scene.py --headless`
方式启动，效果与容器方案一致。

> 建议：只有在 NGC 镜像拉取受限（网络策略等原因）时才使用该路径，
> 源码编译对系统依赖版本（GCC11、X11 dev headers等）要求更严格，出错概率更高。
