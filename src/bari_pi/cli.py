"""Command-line simulation entry point."""
from .core import ActionClass, PolicyEngine, SimulationExecutor
from .digital_twin import DigitalTwinProjector
from .robotics_sim import GridPoint, plan_navigation
from .simulator import demo_observations


def main() -> None:
    policy = PolicyEngine()
    executor = SimulationExecutor()
    projector = DigitalTwinProjector()
    print("BARI PI — Cross-domain telemetry")
    for observation in demo_observations():
        observation.validate()
        state = projector.project(observation)
        decision = policy.decide(
            action="record_observation",
            target_id=observation.source_id,
            action_class=ActionClass.OBSERVE,
        )
        result = executor.execute(decision)
        print(
            f"{observation.domain.value}: {observation.metric}={observation.value} "
            f"{observation.unit} | twin={state.risk_level.value} | {result['execution']}"
        )

    print("\nBARI PI — Autonomous robot navigation simulation")
    mission = plan_navigation(
        robot_id="robot-cli-01",
        width=8,
        height=6,
        start=GridPoint(0, 0),
        goal=GridPoint(7, 0),
        obstacles={GridPoint(3, y) for y in range(5)},
        battery_percent=84.0,
        reserve_percent=15.0,
        drain_per_cell_percent=0.4,
    )
    print(
        f"robot={ 'robot-cli-01' } | status={mission.status.value} "
        f"| distance={mission.distance_cells} cells "
        f"| estimated battery remaining={mission.battery_remaining_estimate_percent:.1f}%"
    )
    print(mission.reason)


if __name__ == "__main__":
    main()
