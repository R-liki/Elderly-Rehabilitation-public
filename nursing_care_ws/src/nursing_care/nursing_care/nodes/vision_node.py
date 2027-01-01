#!/usr/bin/env python3
"""Optional head-camera vision node.

Privacy boundary (from the project design):
  * only publishes an anonymous face *count* (no identity, no embedding, no
    image is stored or re-published);
  * the Haar cascade runs locally on the head camera image;
  * identity always comes from the wrist band device id, never from the face.

The node is optional for the core demo — the health / medication / patrol
loop works without it.
"""
from __future__ import annotations

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import Int32

from nursing_care.topics import TOPIC_VISION_FACE_COUNT

try:
    import cv2
    import numpy as np
except Exception:  # pragma: no cover - handled at runtime
    cv2 = None
    np = None


class VisionNode(Node):
    def __init__(self) -> None:
        super().__init__("vision")
        self.declare_parameter("process_every_n", 5)
        self.declare_parameter("min_face_size_px", 24)
        self.declare_parameter("image_topic", "/camera/image_raw")
        self.every_n = max(1, int(self.get_parameter("process_every_n").value))
        self.min_face = int(self.get_parameter("min_face_size_px").value)
        self.image_topic = str(self.get_parameter("image_topic").value)

        self.face_pub = self.create_publisher(Int32, TOPIC_VISION_FACE_COUNT, 10)
        self._cascade = None
        self._counter = 0
        if cv2 is not None:
            path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            self._cascade = cv2.CascadeClassifier(path)
            if self._cascade.empty():
                self.get_logger().warn(f"failed to load Haar cascade from {path}")
                self._cascade = None
        else:
            self.get_logger().warn(
                "OpenCV is not installed; vision node will only log frames"
            )
        # camera drivers publish best-effort -> use the sensor-data QoS profile
        self.create_subscription(
            Image, self.image_topic, self._on_image, qos_profile_sensor_data
        )
        self.get_logger().info("vision node ready (anonymous face count only)")

    def _on_image(self, msg: Image) -> None:
        self._counter += 1
        if self._counter % self.every_n != 0:
            return
        if cv2 is None or self._cascade is None or np is None:
            return
        try:
            if msg.encoding not in ("rgb8", "bgr8"):
                return
            buf = np.frombuffer(bytes(msg.data), dtype=np.uint8)
            if msg.step > msg.width * 3:
                # rows are padded -> slice out the first width*3 bytes per row
                buf = buf[: msg.height * msg.step].reshape((msg.height, msg.step))
                buf = buf[:, : msg.width * 3].reshape((msg.height, msg.width, 3))
            else:
                img = buf[: msg.height * msg.width * 3].reshape(
                    (msg.height, msg.width, 3)
                )
                buf = None
            if buf is not None:
                img = buf
            if msg.encoding == "rgb8":
                img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            faces = self._cascade.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=4, minSize=(self.min_face, self.min_face)
            )
            out = Int32()
            out.data = int(len(faces))
            self.face_pub.publish(out)
        except Exception as exc:  # noqa: BLE001
            self.get_logger().warn(f"vision frame failed: {exc}")


def main(args=None) -> None:
    rclpy.init(args=args)
    node = VisionNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
