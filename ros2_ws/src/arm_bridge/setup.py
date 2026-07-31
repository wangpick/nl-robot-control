from setuptools import find_packages, setup

package_name = "arm_bridge"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/bringup.launch.py"]),
        ("share/" + package_name + "/config", ["config/moveit_cpp.yaml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="robot-team",
    maintainer_email="you@example.com",
    description="MoveIt2桥接节点(move_group_bridge) + 急停闸门(estop_gate)",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "move_group_bridge = arm_bridge.move_group_bridge:main",
            "estop_gate = arm_bridge.estop_gate:main",
        ],
    },
)
