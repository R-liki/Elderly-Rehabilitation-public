#!/usr/bin/env python3
"""Optional head-camera vision node.

Privacy boundary (from the project design):
  * only publishes an anonymous face *count* (no identity, no embedding, no
    image is stored or re-published);
  * the Haar cascade runs locally on the head camera image;
  * identity always comes from the wrist band device id, never from the face.

Optional medicine-box verification (``medbox_roi`` parameter): when the robot
stands at the medicine counter, a normalised image strip covering the four
colour slots (left-to-right) can be classified with ``core/vision`` and
published on ``/nursing/vision/medbox`` so the caregiver dashboard can show
whether the box in the requested slot has the expected colour.  The ROI must
be calibrated for the camera mounting; it is disabled by default.

The node is optional for the core demo — the health / medication / patrol
loop works without it.
"""
from __future__ import annotations

import json

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import Int32, String

from nursing_care.core.vision import (
    SLOT_COLORS,
    majority_color_with_confidence,
    rgb_to_hsv_h180,
)
from nursing_care.topics import TOPIC_VISION_FACE_COUNT, TOPIC_VISION_MEDBOX

try:
    import cv2
    import numpy as np
except Exception:  # pragma: no cover - handled at runtime
    cv2 = None
    np = None


def _parse_roi(text: str):
    """Parse "x0,y0,x1,y1" normalised strip coords; None when unset/invalid."""
    if not text:
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in text.split(","))
    except ValueError:
        return None
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        return None
    return (x0, y0, x1, y1)


class VisionNode(Node):
    def __init__(self) -> None:
        super().__init__("vision")
        self.declare_parameter("process_every_n", 5)
        self.declare_parameter("min_face_size_px", 24)
        self.declare_parameter("image_topic", "/camera/image_raw")
        # normalised strip "x0,y0,x1,y1" covering the 4 medicine-box slots
        # left-to-right; empty disables medbox verification
        self.declare_parameter("medbox_roi", "")
        self.every_n = max(1, int(self.get_parameter("process_every_n").value))
        self.min_face = int(self.get_parameter("min_face_size_px").value)
        self.image_topic = str(self.get_parameter("image_topic").value)
        self.medbox_roi = _parse_roi(str(self.get_parameter("medbox_roi").value))

        self.face_pub = self.create_publisher(Int32, TOPIC_VISION_FACE_COUNT, 10)
        self.medbox_pub = self.create_publisher(String, TOPIC_VISION_MEDBOX, 10)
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
        self.get_logger().info(
            "vision node ready (anonymous face count only"
            + (", medbox verification on" if self.medbox_roi else "")
            + ")"
        )

    def _now(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_image(self, msg: Image) -> None:
        self._counter += 1
        if self._counter % self.every_n != 0:
            return
        if cv2 is None or self._cascade is None or np is None:
            return
        try:
            if msg.encoding not in ("rgb8", "bgr8"):
                return
            row_bytes = msg.width * 3
            step = int(msg.step) if msg.step else row_bytes
            buf = np.frombuffer(bytes(msg.data), dtype=np.uint8)
            if step > row_bytes:
                # rows are padded -> keep only the first width*3 bytes per row
                buf = buf[: msg.height * step].reshape((msg.height, step))
                img = buf[:, :row_bytes].reshape((msg.height, msg.width, 3))
            else:
                img = buf[: msg.height * row_bytes].reshape(
                    (msg.height, msg.width, 3)
                )
            if msg.encoding == "rgb8":
                img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            faces = self._cascade.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=4, minSize=(self.min_face, self.min_face)
            )
            out = Int32()
            out.data = int(len(faces))
            self.face_pub.publish(out)
            if self.medbox_roi is not None:
                self._publish_medbox(img)
        except Exception as exc:  # noqa: BLE001
            self.get_logger().warn(f"vision frame failed: {exc}")

    def _publish_medbox(self, img) -> None:
        """Classify the 4 medicine-box slots in the configured strip ROI."""
        x0, y0, x1, y1 = self.medbox_roi
        h, w = img.shape[:2]
        strip = img[int(y0 * h): int(y1 * h), int(x0 * w): int(x1 * w)]
        if strip.size == 0:
            return
        sh, sw = strip.shape[:2]
        slots = []
        for i in range(len(SLOT_COLORS)):
            col = strip[:, int(i * sw / 4): int((i + 1) * sw / 4)]
            pixels = []
            # stride-sample the ROI (BGR -> RGB -> HSV)
            for row in col[::4]:
                for b, g, r in row[::4]:
                    pixels.append(rgb_to_hsv_h180(int(r), int(g), int(b)))
            color, confidence = majority_color_with_confidence(pixels)
            slots.append(
                {"index": i, "color": color, "confidence": round(confidence, 3)}
            )
        msg = String()
        msg.data = json.dumps(
            {"slots": slots, "ts": self._now()}, ensure_ascii=False
        )
        self.medbox_pub.publish(msg)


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
