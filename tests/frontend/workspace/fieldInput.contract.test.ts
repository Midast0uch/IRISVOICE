/**
 * CT-14 (workspace hub, REQ-19): input ownership, the click/drag split, zoom
 * hysteresis, shortcut ownership and the agent queue - the pure router and
 * camera that the field component asks for every gesture.
 */
import {
  AgentQueue, becameDrag, isClick, nextState, ownerAt, routeKey, routeWheel, type KeyIn,
} from "@/components/workspace/field/input";
import { fractionInView, frameRect, levelFor, zoomAt } from "@/components/workspace/field/camera";
import { placeNew, snap } from "@/components/workspace/field/layout";
import type { BoardObject } from "@/lib/workspace/boardApi";

const key = (k: Partial<KeyIn> & { key: string }): KeyIn => ({
  ctrl: false, shift: false, moduleBusy: false, moduleHandles: false, hasSelection: false, typing: false, ...k,
});

test("one owner per gesture (AC2) and Space pans from anywhere", () => {
  expect(ownerAt({ kind: "plate-body", plateId: "a" }, "BOARD", false)).toBe("field");     // not entered
  expect(ownerAt({ kind: "plate-body", plateId: "a", insideId: "a" }, "INSIDE", false)).toBe("module");
  expect(ownerAt({ kind: "plate-body", plateId: "b", insideId: "a" }, "INSIDE", false)).toBe("field");
  expect(ownerAt({ kind: "plate-header", plateId: "a" }, "BOARD", false)).toBe("plate-move");
  expect(ownerAt({ kind: "plate-header", plateId: "a" }, "BOARD", true)).toBe("field");
  expect(ownerAt({ kind: "keel" }, "BOARD", true)).toBe("keel");
});

test("click vs drag at 4 px / 400 ms (AC3)", () => {
  expect(isClick(3, 0, 100)).toBe(true);
  expect(isClick(5, 0, 100)).toBe(false);
  expect(isClick(0, 0, 450)).toBe(false);
  expect(becameDrag(0, 4, 10)).toBe(true);
});

test("wheel over a non-entered plate zooms the board; over an entered one it goes to the module (AC4/AC5)", () => {
  const w = { ctrlKey: false, shiftKey: false, scrollPans: false };
  expect(routeWheel({ kind: "plate-body", plateId: "a" }, "BOARD", w)).toBe("zoom");
  expect(routeWheel({ kind: "plate-body", plateId: "a", insideId: "a" }, "INSIDE", w)).toBe("module");
  expect(routeWheel({ kind: "plate-body", plateId: "a", insideId: "a" }, "INSIDE", { ...w, ctrlKey: true })).toBe("module-zoom");
  expect(routeWheel({ kind: "field" }, "BOARD", { ...w, shiftKey: true })).toBe("pan-x");
  expect(routeWheel({ kind: "field" }, "BOARD", { ...w, scrollPans: true })).toBe("pan");
  expect(routeWheel({ kind: "keel" }, "BOARD", w)).toBe("none");
});

test("a zoom step at the boundary does not flip the level back and forth (AC7)", () => {
  let lvl = levelFor(1.06, "mid");
  expect(lvl).toBe("near");
  lvl = levelFor(1.0, lvl);
  expect(lvl).toBe("near");                     // below 1.05 but above 0.95: stays
  lvl = levelFor(0.94, lvl);
  expect(lvl).toBe("mid");
  expect(levelFor(0.45, "far")).toBe("far");
  expect(levelFor(0.45, "mid")).toBe("mid");
});

test("pointer-anchored zoom keeps the world point under the pointer", () => {
  const c = { x: 100, y: 50, s: 0.8 };
  const z = zoomAt(c, 400, 300, 1.25);
  const before = [(400 - c.x) / c.s, (300 - c.y) / c.s];
  const after = [(400 - z.x) / z.s, (300 - z.y) / z.s];
  expect(after[0]).toBeCloseTo(before[0], 6);
  expect(after[1]).toBeCloseTo(before[1], 6);
});

test("step-inside frames only when less than 60 % is in view", () => {
  const view = frameRect({ x: 0, y: 0, w: 400, h: 300 }, 1200, 800);
  expect(fractionInView(view, { x: 0, y: 0, w: 400, h: 300 }, 1200, 800)).toBeCloseTo(1, 5);
});

test("shortcuts: the module first INSIDE, the board on the field (AC11)", () => {
  expect(routeKey("INSIDE", key({ key: "z", ctrl: true, moduleHandles: true }))).toBe("module");
  expect(routeKey("BOARD", key({ key: "z", ctrl: true }))).toBe("undo");
  expect(routeKey("BOARD", key({ key: "z", ctrl: true, shift: true }))).toBe("redo");
  expect(routeKey("INSIDE", key({ key: "Escape", moduleBusy: true }))).toBe("module");
  expect(routeKey("INSIDE", key({ key: "Escape" }))).toBe("step-out");
  expect(routeKey("BOARD", key({ key: "Delete", hasSelection: true }))).toBe("remove");
  expect(routeKey("BOARD", key({ key: "Delete" }))).toBe("none");
  expect(routeKey("BOARD", key({ key: "f", hasSelection: true }))).toBe("fold");
  expect(routeKey("BOARD", key({ key: "f", ctrl: true }))).toBe("find");
  expect(routeKey("BOARD", key({ key: "f", typing: true, hasSelection: true }))).toBe("none");
  expect(nextState("FILL", "step-out", "INSIDE")).toBe("INSIDE");
  expect(nextState("FILL", "step-out", "BOARD")).toBe("BOARD");
});

test("agent actions wait during a gesture; a camera move is dropped (AC10)", () => {
  const q = new AgentQueue();
  const ran: string[] = [];
  q.setHeld(true);
  expect(q.push({ kind: "camera", run: () => ran.push("cam") })).toBe("dropped");
  expect(q.push({ kind: "layout", run: () => ran.push("move") })).toBe("queued");
  expect(ran).toEqual([]);
  q.setHeld(false);
  expect(ran).toEqual(["move"]);
  expect(q.push({ kind: "camera", run: () => ran.push("cam2") })).toBe("ran");
});

const obj = (id: string, x: number, y: number, w = 360, h = 260): BoardObject => ({
  id, project_id: "p", kind: "code", module: null, title: id, links: [], source: { by: "user" }, head_version: 1,
  status: null, layout: { x, y, w, h, folded: false, parked: false, window: null, parent_frame: null },
  view_state: {}, created_at: 0, updated_at: 0, removed_at: null,
});

test("a new plate goes to a free spot of its region and never overlaps", () => {
  const a = placeNew([], "code");
  const b = placeNew([obj("a", a.x, a.y)], "code");
  const overlap = !(b.x >= a.x + a.w || b.x + b.w <= a.x || b.y >= a.y + a.h || b.y + b.h <= a.y);
  expect(overlap).toBe(false);
  expect(placeNew([], "video").x).toBeGreaterThanOrEqual(840);                    // Media region
});

test("snapping pulls an edge within 8 screen px onto a neighbour", () => {
  const s = snap({ x: 103, y: 500, w: 200, h: 100 }, [{ x: 100, y: 0, w: 200, h: 100 }], 1);
  expect(s.x).toBe(100);
  expect(s.v).toContain(100);
});
