# Visual design system

## 1. Product identity

The visual system communicates **precision, connected infrastructure and accountable intelligence**. It should feel like an engineering operations product: confident, calm, data-led and legible under prolonged use.

### Brand keywords

- **Physical:** spatial systems, real assets, clear geometry.
- **Intelligent:** signal paths, evidence, evaluation and state.
- **Governed:** traceable identity, clear status and human authority.
- **Operational:** useful density, predictable navigation and visible boundaries.

## 2. Color tokens

| Token | Value | Use |
|---|---|---|
| Deep navy | #0B1220 | Main console background |
| Navy panel | #121E30 | Cards and major surfaces |
| Raised panel | #17263B | Nested cards and metric surfaces |
| Cyan | #63D5E6 | Primary flow, focus and active data |
| Blue | #7AA7FF | Navigation and information |
| Violet | #B8A0FF | Intelligence and evaluation |
| Green | #55C69B | Valid / completed / connected state |
| Amber | #E6B25E | Review / warning / pending state |
| Red | #EC7C83 | Failure / critical state |
| Muted text | #9AABC0 | Secondary labels and helper copy |

Color is not the only status signal. Pair color with text, shape, icon or explicit state label.

## 3. Typography and layout

- Use the system font stack for the bundled console; do not fetch fonts from a CDN.
- Use short editorial headings, sentence-case labels and tabular numerals for metrics.
- Use a 4-point spacing rhythm; keep panels aligned to a consistent grid.
- Prioritize readable contrast, visible keyboard focus and predictable hover/focus states.
- Keep operational pages information-dense, but group data into clear cards and workflows rather than long unbroken tables.

## 4. Domain color semantics

| Domain / concern | Accent | Meaning |
|---|---|---|
| Robotics and spatial | Cyan | Pose, path, frame and robot simulation |
| Telecom infrastructure | Blue | Network assets, site telemetry and equipment |
| Facilities / data center | Green | Rooms, racks, power and environmental state |
| Intelligence / evaluation | Violet | Rules, anomaly screening and inspection findings |
| Governance / evidence | Neutral navy + status color | Credentials, provenance, review and lifecycle |

Domain color is a navigation aid, not a risk score.

## 5. Diagram grammar

- Draw **source systems** as rounded rectangles.
- Draw **services and processing stages** as rectangular cards.
- Draw **databases / event histories** as cylinders or clearly labeled persistence blocks.
- Draw **trust and deployment zones** as subgraphs or shaded containers.
- Label arrows with the event, API operation or data contract.
- Use solid lines for implemented synchronous/data paths and dashed lines for optional, target or human-reviewed paths.
- Never draw a command/control path where only telemetry is implemented.
- Mark simulation-only, read-only and external-acceptance boundaries in the diagram itself.

## 6. Motion and animation

Motion should explain flow, not compete with operational data.

| Pattern | Duration | Behavior |
|---|---:|---|
| Signal-path dash | 3–6 seconds | Slow directional movement along a static path |
| Node pulse | 2.5–4 seconds | Gentle scale/opacity shift to indicate activity |
| Status transition | 160–240 ms | Short fade or color transition when state changes |
| Loading indicator | 1.0–1.6 seconds | Small, non-blocking progress cue |

### Mandatory motion rules

- Honor the reduced-motion system preference; stop non-essential animation.
- Do not animate critical/failed states in a way that resembles an emergency signal.
- Never use motion as the only indication of a state or alert.
- Avoid flashing, strobing, fast zoom and perpetual high-contrast movement.
- Keep diagrams understandable as static screenshots.

## 7. Console component grammar

- **Header:** product mark, product name, connection state and read-only indicator.
- **Hero flow:** a single animated reference path from edge signals to operator evidence.
- **Summary cards:** one number, one label and one explanation.
- **Inventory:** canonical identity and lifecycle, with keyboard-accessible selection.
- **Twin cards:** metric value, unit, source time, freshness and deterministic risk explanation.
- **Spatial viewer:** declared frame, pose source, timestamp, quality annotation and placement status.
- **Evidence inspector:** pose history, same-frame trail, anomaly candidates and lifecycle events.
- **Warnings:** concise explanation plus clear boundary; never imply a safety certification.

## 8. Accessibility and resilience

- Use semantic headings and landmarks.
- Provide a text alternative for meaningful SVG/canvas visualizations.
- Retain keyboard access to every interactive control.
- Ensure text and state labels remain legible at 200% zoom and narrow viewport widths.
- Respect reduced motion and do not rely on hover alone.
- The console remains useful without animation; the API and data tables remain the source of truth.

## 9. Documentation and asset rules

- Prefer Mermaid for editable architecture and sequence diagrams.
- Use repository-local SVG assets for polished overview graphics; no remote image or font dependency.
- Keep diagram source adjacent to the document that explains it.
- Keep generated visuals subordinate to accurate architecture and accepted capabilities.
- Update README, HLD/LLD, workflows and acceptance evidence when a material interface or deployment boundary changes.
