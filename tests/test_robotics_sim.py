import unittest

from bari_pi.robotics_sim import GridPoint, MissionStatus, plan_navigation


class RobotNavigationSimulationTests(unittest.TestCase):
    def test_plans_collision_free_route_around_obstacles(self):
        obstacles = {GridPoint(1, 0), GridPoint(1, 1), GridPoint(1, 2), GridPoint(1, 3)}
        plan = plan_navigation(
            robot_id="robot-lab-1",
            width=5,
            height=5,
            start=GridPoint(0, 0),
            goal=GridPoint(4, 0),
            obstacles=obstacles,
            battery_percent=80,
        )
        self.assertEqual(plan.status, MissionStatus.PLANNED_SIMULATED)
        self.assertNotIn(GridPoint(1, 0), plan.path)
        self.assertEqual(plan.path[0], GridPoint(0, 0))
        self.assertEqual(plan.path[-1], GridPoint(4, 0))
        self.assertEqual(plan.distance_cells, len(plan.path) - 1)

    def test_full_barrier_blocks_route(self):
        obstacles = {GridPoint(1, y) for y in range(5)}
        plan = plan_navigation(
            robot_id="robot-lab-1",
            width=5,
            height=5,
            start=GridPoint(0, 2),
            goal=GridPoint(4, 2),
            obstacles=obstacles,
        )
        self.assertEqual(plan.status, MissionStatus.BLOCKED)
        self.assertEqual(plan.path, ())

    def test_low_initial_battery_rejects_mission(self):
        plan = plan_navigation(
            robot_id="robot-lab-1",
            width=5,
            height=5,
            start=GridPoint(0, 0),
            goal=GridPoint(4, 4),
            battery_percent=10,
        )
        self.assertEqual(plan.status, MissionStatus.REJECTED)
        self.assertEqual(plan.path, ())

    def test_route_that_would_consume_reserve_is_rejected(self):
        plan = plan_navigation(
            robot_id="robot-lab-1",
            width=20,
            height=20,
            start=GridPoint(0, 0),
            goal=GridPoint(19, 19),
            battery_percent=25,
            reserve_percent=15,
            drain_per_cell_percent=0.4,
        )
        self.assertEqual(plan.status, MissionStatus.REJECTED)
        self.assertGreater(plan.distance_cells, 0)
        self.assertLess(plan.battery_remaining_estimate_percent, 15)

    def test_invalid_dimensions_and_coordinates_are_rejected(self):
        with self.assertRaises(ValueError):
            plan_navigation(
                robot_id="robot-lab-1",
                width=0,
                height=5,
                start=GridPoint(0, 0),
                goal=GridPoint(1, 1),
            )
        with self.assertRaises(ValueError):
            plan_navigation(
                robot_id="robot-lab-1",
                width=5,
                height=5,
                start=GridPoint(-1, 0),
                goal=GridPoint(1, 1),
            )

    def test_blocked_start_or_goal_is_not_routed(self):
        plan = plan_navigation(
            robot_id="robot-lab-1",
            width=5,
            height=5,
            start=GridPoint(0, 0),
            goal=GridPoint(4, 4),
            obstacles={GridPoint(0, 0)},
        )
        self.assertEqual(plan.status, MissionStatus.BLOCKED)


if __name__ == "__main__":
    unittest.main()
