from glob import glob
import os
from setuptools import find_packages, setup

package_name = "bari_pi_nav2_bridge"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{package_name}"]),
        (f"share/{package_name}", ["package.xml"]),
        (os.path.join("share", package_name, "launch"), glob("launch/*.launch.py")),
        (os.path.join("share", package_name, "scenarios"), glob("scenarios/*.json")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="BARI Technologies",
    maintainer_email="engineering@baritechnologies.com",
    description="Simulation-only BARI Physical Intelligence Nav2 mission worker",
    license="MIT",
    entry_points={
        "console_scripts": [
            "bari_pi_nav2_worker = bari_pi_nav2_bridge.mission_worker:main",
            "bari_pi_nav2_scenarios = bari_pi_nav2_bridge.scenario_runner:main",
        ],
    },
)
