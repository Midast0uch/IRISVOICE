# Workspace hub — concept v2 brainstorm (2026-12-06)

Owner feedback on v1: "I like the plates, but something is off and missing visually." Must-haves:
plates that the user AND the agent can **fold**, **drag** and **detach into their own window**, with
both still able to use them and no state lost.

## What was off in v1 (looked at in the browser pane)

1. **No place.** Plates floated on an empty field; nothing grouped them, so the board read as scattered
   cards, not as a project.
2. **The spine floated.** The plan spine sat in the middle of the field with tiny labels; it competed with
   the plates instead of anchoring them.
3. **Too small at rest.** The default zoom (0.62) made every label unreadable; you had to zoom to read.
4. **Flat material.** Plates were dark rectangles with one hairline — no depth, no light, nothing of the
   wing's edge light that makes the chat feel alive.
5. **IRIS was hard to see.** The Xur was small and silent; you could not tell what it was doing.
6. **No way to orient.** No map, no regions, no "where am I" — a big board without a compass.

## v2 decisions, detail by detail

### Place: regions
- The field holds **regions** — soft luminous areas, each with a mono title at its top left: *Build*,
  *Make*, *Media*, *Run*. A region is light on the ink, not a box: a radial glow in the brand hue at
  4-6 % and a hairline only at its title. Plates live inside a region; the agent files new work into the
  matching region by kind.
- Regions give the semantic zoom its far view: at far zoom you see four lit regions with counts and
  status lights — the project at a glance.

### Anchor: the spine is docked
- The work spine moves out of the field into a **docked rail on the left** (the dashboard rail is also a
  spine). Beads are readable at any zoom because the rail does not scale.
- Each running or review bead throws a **trail into the field** to its plate; hovering a bead lights its
  plate; clicking a bead flies the camera there.

### Material: every plate is a small wing
- Each plate carries the **wing's edge light**: a hairline across its top with an **aperture** in the
  middle. The aperture holds the plate's **status light** (brand pulse = IRIS working, amber = needs you,
  crystal = done, red = failed).
- When IRIS works on a plate, a **slow light leaves the aperture** along the edge, the same motion as the
  chat wing. That one detail ties the board to the rest of IRIS.
- Depth comes from **light, not shadow**: a plate IRIS is working on casts a faint brand-hue glow onto the
  field beneath it. Plates are ink glass: a 2-step inner gradient and a 1 px inner highlight on top.
- Field atmosphere: a very low grain, a soft vignette, two-layer depth dust. All static under reduced
  motion.

### Readability
- Default zoom is **0.82** (readable). Titles are IBM Plex Sans 500 at 13 px world size; kind labels
  stay mono 10 px; IRIS's own words (notes, replies, narration) are Newsreader — the voice of IRIS.

### Plate controls (quiet until hover or focus)
- Header right: **⋮⋮ grip** (drag), **▾ fold**, **↗ own window**, **◉ more**. Hidden until the pointer
  is over the plate or the plate has focus; always available by keyboard.
- **Drag**: grab the header (or the grip). While dragging: the plate lifts (brighter edge light), soft
  **alignment guides** appear when its edges line up with neighbours, and it **snaps** to them; the region
  under the pointer brightens to show where it will land. Trails follow live.
- **Fold**: the plate collapses to a **capsule** — glyph, title, status light, and a count (e.g. "3
  open comments"). The capsule keeps its place and its links. Double-click the header also folds.
- **Own window**: the plate leaves the field and opens as its own OS window (Tauri `WebviewWindow`).
  On the field it leaves a **tether ghost**: a dashed outline with "in its own window · bring back" and a
  tether trail from the ghost toward the window. Closing the window or "bring back" docks it again in the
  same spot.
- **Resize**: a corner handle, bottom right, snapping to the same guides.
- **Keyboard**: F fold · W own window · Enter step in · Space ◉ menu · G grab, then arrows move,
  Enter drop, Esc cancel. Screen readers hear "plate moved to Build, row 2".

### No state lost (how detach really works)
- A plate's **state lives in the backend board** (objects, versions, comments, module state such as the
  playhead, the CAD selection, the scroll position), not in the DOM. The main window and every detached
  window are **views of the same object**, subscribed to the same `board:*` events.
- Module-local state that must survive the move (a video playhead, an open CAD sketch) is written to the
  object's `view_state` on change (debounced) and read by the new window on open, so a detach or a dock is
  a re-render, not a reset.
- IRIS edits a detached plate exactly as before — it addresses the object, not the window. The window
  shows IRIS's presence too (its own small Xur in the title bar while IRIS works there).
- Detached windows are remembered per board (position, size, monitor) and restored on the next start.

### IRIS on the board (agent parity)
- IRIS can **move**, **fold**, **unfold**, **resize**, **detach** and **dock** plates with `board_layout`
  (REQ-15) — the same actions as the user, through the same object state.
- You **see** it do so: the Xur flies to the plate, takes it (the plate's edge light turns brand), and
  glides it to its new place with a trail; a short **narration line** in Newsreader italics appears beside
  the Xur ("filing the trim into Media"), then fades. A toast offers **undo**.
- IRIS never moves a plate the user is holding, and never detaches a window without being asked or
  without a rule the user set ("open previews in their own window").

### Orientation
- A **constellation map** (minimap) bottom right: regions as soft blobs, plates as points, IRIS as a moving
  dot, the viewport as a hairline frame you can drag.
- The header says what IRIS is doing in one line ("IRIS · 2 plates · tax line, promo trim").

### Modules (near zoom, editors in place)
- CAD: feature tree with rollback bar, viewport, check panel, exports, and the professional tool row.
- Video: monitor, color scopes, inspector, multi-track timeline with keyframes and transitions, and the
  professional tool row.
- Both work the same in their own window.

### Accessibility and motion
- Every control is a real button with a label; focus is visible on ink; a list view of the board exists
  for screen readers (REQ-16 AC8). Reduced motion: no flowing trails, no traveling edge light, the Xur
  jumps instead of flying, no breathing glow.
