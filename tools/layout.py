"""Single source of truth for the nursing-home simulation layout.

Coordinates are in the ROS `map` frame (metres, x east, y north, z up).
Every generator (world, map, geometry checker) imports this module so the
Gazebo scene, the occupancy map and the waypoints can never drift apart.

Layout recap (from the 2026-12-27 / 2026-12-31 design):
  * outer box  : x in [-6.2, 6.2], y in [-5.4, 5.4]
  * corridor   : y in [-1.3, 1.3] (runs east-west across the whole building)
  * north side : bedroom  x in [-6.2, -0.4]  | rehab centre x in [-0.4, 6.2]
  * south side : living   x in [-6.2, -0.5]  | service area x in [-0.5, 6.2]
  * doors      : bedroom  x in [-3.8, -2.4]  | rehab        x in [ 1.9,  3.3]
  * openings   : living   x in [-4.6, -1.4]  | service area x in [ 0.4,  5.2]
"""

WALL_H = 2.4
WALL_T = 0.15
X_MIN, X_MAX = -6.2, 6.2
Y_MIN, Y_MAX = -5.4, 5.4
ROBOT_RADIUS = 0.22          # TurtleBot3 Waffle footprint radius (nav2 param)

# name, cx, cy, sx, sy   (axis-aligned; z from 0 to WALL_H)
WALLS = [
    ("wall_outer_north", 0.0, 5.4, 12.7, 0.15),
    ("wall_outer_south", 0.0, -5.4, 12.7, 0.15),
    ("wall_outer_west", -6.2, 0.0, 0.15, 11.1),
    ("wall_outer_east", 6.2, 0.0, 0.15, 11.1),
    # north corridor wall (y = 1.3): door [-3.8, -2.4], door [1.9, 3.3]
    ("wall_north_a", -5.0, 1.3, 2.4, 0.15),
    ("wall_north_b", -0.25, 1.3, 4.3, 0.15),
    ("wall_north_c", 4.75, 1.3, 2.9, 0.15),
    # south corridor wall (y = -1.3): opening [-4.6, -1.4], opening [0.4, 5.2]
    ("wall_south_a", -5.4, -1.3, 1.6, 0.15),
    ("wall_south_b", -0.5, -1.3, 1.8, 0.15),
    ("wall_south_c", 5.7, -1.3, 1.0, 0.15),
    # partitions between rooms on the same side
    ("wall_part_north", -0.4, 3.35, 0.15, 4.25),
    ("wall_part_south", -0.5, -3.35, 0.15, 4.25),
]

DOORS = [
    ("door_bedroom", -3.1, 1.3, 1.4),
    ("door_rehab", 2.6, 1.3, 1.4),
    ("opening_living", -3.0, -1.3, 3.2),
    ("opening_service", 2.8, -1.3, 4.8),
]

# name, cx, cy, sx, sy, color, z_top (top of the box); floor tile from z=0
FLOORS = [
    ("floor_corridor", 0.0, 0.0, 12.4, 2.6, (0.88, 0.88, 0.86)),
    ("floor_bedroom", -3.3, 3.35, 5.8, 4.1, (0.80, 0.72, 0.60)),
    ("floor_rehab", 2.9, 3.35, 6.6, 4.1, (0.68, 0.78, 0.84)),
    ("floor_living", -3.35, -3.35, 5.7, 4.1, (0.85, 0.77, 0.66)),
    ("floor_service", 2.85, -3.35, 6.7, 4.1, (0.78, 0.83, 0.76)),
]

# Static primitive furniture / fixtures.
# name, cx, cy, sx, sy, z0, sz, color, is_map_obstacle
BOXES = [
    # --- south-east service area -------------------------------------------
    ("med_counter", 1.8, -2.85, 0.70, 0.60, 0.0, 0.90, (0.72, 0.60, 0.46), True),
    ("service_desk", 5.84, -2.6, 0.45, 1.00, 0.0, 0.95, (0.55, 0.45, 0.38), True),
    ("charging_dock", 4.6, -4.62, 0.36, 0.26, 0.0, 0.35, (0.20, 0.62, 0.32), True),
    ("dock_post", 4.6, -4.74, 0.10, 0.06, 0.35, 0.65, (0.15, 0.45, 0.25), False),
    # --- south-west living area ---------------------------------------------
    ("tea_table", -4.8, -2.4, 0.90, 0.60, 0.0, 0.45, (0.60, 0.45, 0.30), True),
    # --- north-east rehab centre: parallel bars ------------------------------
    ("bar_rail_west", 0.30, 3.2, 0.06, 2.40, 0.90, 0.06, (0.75, 0.75, 0.78), False),
    ("bar_rail_east", 1.40, 3.2, 0.06, 2.40, 0.90, 0.06, (0.75, 0.75, 0.78), False),
    ("bar_post_1", 0.30, 2.0, 0.06, 0.06, 0.0, 0.96, (0.55, 0.55, 0.58), True),
    ("bar_post_2", 0.30, 4.4, 0.06, 0.06, 0.0, 0.96, (0.55, 0.55, 0.58), True),
    ("bar_post_3", 1.40, 2.0, 0.06, 0.06, 0.0, 0.96, (0.55, 0.55, 0.58), True),
    ("bar_post_4", 1.40, 4.4, 0.06, 0.06, 0.0, 0.96, (0.55, 0.55, 0.58), True),
]

# Medication boxes on top of the counter: (slot_x, slot_y, colour_name, rgb)
MEDBOX_Y = -2.72
MEDBOX_SIZE = 0.08
MEDBOXES = [
    (1.62, MEDBOX_Y, "red", (0.85, 0.12, 0.12)),
    (1.74, MEDBOX_Y, "blue", (0.12, 0.30, 0.85)),
    (1.86, MEDBOX_Y, "green", (0.12, 0.70, 0.20)),
    (1.98, MEDBOX_Y, "yellow", (0.92, 0.82, 0.10)),
]

# Official Gazebo Fuel models placed in the world.
# name (unique SDF entity name), model, x, y, yaw, footprint_sx, footprint_sy, note
MODEL_INCLUDES = [
    ("elder_li_bed", "TrolleyBedPatient", -4.3, 4.0, 0.0, 2.38, 1.02,
     "elder_li: lying on trolley bed, head to west"),
    ("elder_wang_wheelchair", "nursing_elder_wheelchair", -3.2, -3.2, 1.5708, 1.12, 0.64,
     "elder_wang: sitting in wheelchair, facing north"),
    ("bedside_table", "BedsideTable", -5.6, 4.95, 0.0, 0.50, 0.58, "bedroom bedside table"),
    ("cabinet_bedroom", "MetalCabinet", -5.90, 2.7, 1.5708, 0.80, 0.44, "bedroom cabinet"),
    ("cabinet_rehab", "MetalCabinet", 5.90, 2.3, 1.5708, 0.80, 0.44, "rehab cabinet"),
    ("rehab_table", "AdjTable", 4.8, 4.85, 0.0, 1.60, 0.81, "rehab work table"),
    ("instrument_cart", "InstrumentCart1", 3.5, 4.9, 0.0, 0.60, 0.52, "rehab instrument cart"),
    ("rehab_visitor", "FemaleVisitorSit", 4.8, 3.7, 3.1416, 0.38, 0.66, "rehab visitor seat"),
    ("living_visitor", "MaleVisitorSit", -4.3, -3.5, 1.5708, 0.46, 0.78, "living visitor seat"),
    ("cabinet_living", "MetalCabinet", -5.5, -5.08, 0.0, 0.80, 0.44, "living cabinet"),
    ("bp_cart", "BPCart", -1.2, -4.9, 0.0, 0.60, 0.68, "living blood-pressure cart"),
    ("cabinet_service", "MetalCabinet", 5.90, -4.3, 1.5708, 0.80, 0.44, "service cabinet"),
]

# Models that must be fetched from Gazebo Fuel (owner, model) by fetch_models.py
FUEL_MODELS = [
    ("OpenRobotics", "TrolleyBedPatient"),
    ("OpenRobotics", "PatientWheelChair"),
    ("OpenRobotics", "BedsideTable"),
    ("OpenRobotics", "MetalCabinet"),
    ("OpenRobotics", "AdjTable"),
    ("OpenRobotics", "InstrumentCart1"),
    ("OpenRobotics", "FemaleVisitorSit"),
    ("OpenRobotics", "MaleVisitorSit"),
    ("OpenRobotics", "BPCart"),
]


def _model_aabb(entry):
    """Axis-aligned bounding box of a (possibly 90-degree rotated) model pose."""
    _name, _model, x, y, yaw, sx, sy, _note = entry
    c, s = abs(__import__("math").cos(yaw)), abs(__import__("math").sin(yaw))
    # rotate (sx, sy) extents: AABB width = |sx*cos| + |sy*sin|, height = |sx*sin| + |sy*cos|
    ax = sx * c + sy * s
    ay = sx * s + sy * c
    return (x - ax / 2.0, y - ay / 2.0, x + ax / 2.0, y + ay / 2.0)


def obstacle_rects(include_walls=True, include_furniture=True, include_models=True):
    """Return list of axis-aligned obstacle rectangles (xmin, ymin, xmax, ymax, name)."""
    out = []
    if include_walls:
        for name, cx, cy, sx, sy in WALLS:
            out.append((cx - sx / 2, cy - sy / 2, cx + sx / 2, cy + sy / 2, name))
    if include_furniture:
        for name, cx, cy, sx, sy, _z0, _sz, _c, is_obs in BOXES:
            if is_obs:
                out.append((cx - sx / 2, cy - sy / 2, cx + sx / 2, cy + sy / 2, name))
    if include_models:
        for entry in MODEL_INCLUDES:
            xmin, ymin, xmax, ymax = _model_aabb(entry)
            out.append((xmin, ymin, xmax, ymax, entry[0]))  # entry[0] = unique name
    return out
