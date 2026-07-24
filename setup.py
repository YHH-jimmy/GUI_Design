from glob import glob
from setuptools import find_packages, setup

package_name = "tum_bag_gui"

setup(
    name=package_name,
    version="0.8.0",
    packages=find_packages(exclude=("tests",)),
    package_data={package_name: ["assets/*.png"]},
    include_package_data=True,
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/config", glob("config/*")),
        ("share/" + package_name + "/docs", glob("docs/*")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Jimmy",
    maintainer_email="jimmy@example.com",
    description="TUM, ROS2 bag image, and LIO-SAM PCD playback comparison GUI",
    license="Apache-2.0",
    entry_points={"console_scripts": ["tum_bag_gui = tum_bag_gui.main:main"]},
)
