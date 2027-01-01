cmake_minimum_required(VERSION 3.8)
project(nursing_care_gazebo)

find_package(ament_cmake REQUIRED)

install(DIRECTORY launch worlds maps config models
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
