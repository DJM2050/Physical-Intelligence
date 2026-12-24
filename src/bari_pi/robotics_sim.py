"""Deterministic grid-world robot navigation planner.

This is a path-planning simulation, not a motion controller. It never connects
to ROS 2, Gazebo, robot hardware or an actuator.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import heapq
import math


class MissionStatus(StrEnum):
    PLANNED_SIMULATED = "planned_simulated"
    BLOCKED = "blocked"
    REJECTED = "rejected"


@dataclass(frozen=True, order=True)
class GridPoint:
    x: int
    y: int


@dataclass(frozen=True)
class MissionPlan:
    status: MissionStatus
    path: tuple[GridPoint, ...]
    distance_cells: int
    battery_start_percent: float
    battery_remaining_estimate_percent: float
    reason: str


def _inside(point: GridPoint, width: int, height: int) -> bool:
    return 0 <= point.x < width and 0 <= point.y < height


def _find_path(
    width: int,
    height: int,
    start: GridPoint,
    goal: GridPoint,
    obstacles: set[GridPoint],
) -> tuple[GridPoint, ...]:
    frontier: list[tuple[int, int, int, int, GridPoint]] = []
    heapq.heappush(frontier, (abs(goal.x - start.x) + abs(goal.y - start.y), 0, start.x, start.y, start))
    came_from: dict[GridPoint, GridPoint | None] = {start: None}
    cost_so_far: dict[GridPoint, int] = {start: 0}
    directions = ((0, -1), (1, 0), (0, 1), (-1, 0))

    while frontier:
        _, cost, _, _, current = heapq.heappop(frontier)
        if current == goal:
            path = []
            cursor: GridPoint | None = goal
            while cursor is not None:
                path.append(cursor)
                cursor = came_from[cursor]
            return tuple(reversed(path))
        if cost != cost_so_far[current]:
            continue

        for dx, dy in directions:
            neighbor = GridPoint(current.x + dx, current.y + dy)
            if not _inside(neighbor, width, height) or neighbor in obstacles:
                continue
            new_cost = cost + 1
            if new_cost >= cost_so_far.get(neighbor, math.inf):
                continue
            cost_so_far[neighbor] = new_cost
            came_from[neighbor] = current
            priority = new_cost + abs(goal.x - neighbor.x) + abs(goal.y - neighbor.y)
            heapq.heappush(frontier, (priority, new_cost, neighbor.x, neighbor.y, neighbor))

    return ()


def plan_navigation(
    *,
    robot_id: str,
    width: int,
    height: int,
    start: GridPoint,
    goal: GridPoint,
    obstacles: set[GridPoint] | None = None,
    battery_percent: float = 100.0,
    reserve_percent: float = 15.0,
    drain_per_cell_percent: float = 0.4,
) -> MissionPlan:
    """Plan a shortest four-neighbour route with a conservative battery reserve."""
    if not robot_id.strip():
        raise ValueError("robot_id is required")
    if not 1 <= width <= 200 or not 1 <= height <= 200:
        raise ValueError("grid dimensions must be between 1 and 200")
    if not _inside(start, width, height) or not _inside(goal, width, height):
        raise ValueError("start and goal must be inside the grid")
    for value, name in (
        (battery_percent, "battery_percent"),
        (reserve_percent, "reserve_percent"),
        (drain_per_cell_percent, "drain_per_cell_percent"),
    ):
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite")
    if not 0 <= battery_percent <= 100:
        raise ValueError("battery_percent must be between 0 and 100")
    if not 0 <= reserve_percent <= 100:
        raise ValueError("reserve_percent must be between 0 and 100")
    if drain_per_cell_percent < 0:
        raise ValueError("drain_per_cell_percent cannot be negative")

    blocked = obstacles or set()
    if any(not _inside(point, width, height) for point in blocked):
        raise ValueError("all obstacles must be inside the grid")
    if start in blocked or goal in blocked:
        return MissionPlan(
            MissionStatus.BLOCKED, (), 0, battery_percent, battery_percent,
            "start or goal is occupied by an obstacle",
        )
    if battery_percent < reserve_percent:
        return MissionPlan(
            MissionStatus.REJECTED, (), 0, battery_percent, battery_percent,
            "battery is below the configured reserve",
        )

    path = _find_path(width, height, start, goal, blocked)
    if not path:
        return MissionPlan(
            MissionStatus.BLOCKED, (), 0, battery_percent, battery_percent,
            "no collision-free route exists in the simulated grid",
        )

    distance = len(path) - 1
    remaining = max(0.0, battery_percent - distance * drain_per_cell_percent)
    if remaining < reserve_percent:
        return MissionPlan(
            MissionStatus.REJECTED, (), distance, battery_percent, remaining,
            "planned route would breach the configured battery reserve",
        )

    return MissionPlan(
        MissionStatus.PLANNED_SIMULATED,
        path,
        distance,
        battery_percent,
        remaining,
        "route planned in grid simulation; no robot command was issued",
    )
