# Physical Intelligence — Engineering Design Library

A coherent reference for product intent, solution architecture, implementation detail and operating workflows.

| Design view | Audience | What it answers |
|---|---|---|
| [Solution overview](SOLUTION_OVERVIEW.md) | Executives, product owners, architects | What problem is solved and where does value come from? |
| [High-level design](HLD.md) | Enterprise, solution and security architects | What are the components, zones, interfaces and trust boundaries? |
| [Low-level design](LLD.md) | Engineering, QA and operations | How do contracts, persistence, identity, retries and state transitions work? |
| [Workflow catalogue](WORKFLOWS.md) | Product, delivery, operations and engineering | How does each journey execute from trigger to evidence? |
| [Visual design system](DESIGN_SYSTEM.md) | Front-end and documentation contributors | How should diagrams, console graphics, motion and status semantics look? |

## Architecture at a glance

![BARI Physical Intelligence platform architecture](assets/physical-intelligence-platform.svg)

The local operator console carries the same visual language into a lightweight animated reference flow. Motion is explanatory only, has a static fallback and respects the system reduced-motion preference; see the [visual design system](DESIGN_SYSTEM.md).

## Diagram conventions

- **Solid boundary:** implemented component or interface in this repository.
- **Dashed boundary:** optional integration or target deployment capability.
- **Read path:** query, inspection or reporting.
- **Command path:** a bounded workflow request; not a safety authorization.
- **Human review:** an accountable operator is required where the workflow calls for approval.
- **Simulation:** software evidence only; not physical acceptance.

The executable API contracts, migrations, schemas, tests and source code are authoritative. These documents explain their design; they do not supersede them. The [acceptance matrix](../ACCEPTANCE_MATRIX.md) separates software implementation, automated verification, runtime acceptance and production authorization.

## Suggested reading sequence

1. Solution overview for the value chain and domain model.
2. HLD for deployment zones, trust boundaries and integration architecture.
3. LLD for implementation and API contracts.
4. Workflows for operational journeys and failure handling.
5. Design system for consistent visual language.
