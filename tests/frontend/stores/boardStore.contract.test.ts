/**
 * CT-1 (workspace hub), frontend side: the board mirror accepts the exact
 * `board:*` event shapes backend/workspace/board_service.py emits
 * (backend/tests/contract/test_board_events_contract.py pins the other side).
 */
import { useBoardStore } from "@/stores/boardStore";
import type { BoardObject, BoardSnapshot } from "@/lib/workspace/boardApi";

const obj = (id: string, extra: Partial<BoardObject> = {}): BoardObject => ({
  id, project_id: "p1", kind: "note", module: null, title: id, links: [],
  source: { by: "user" }, head_version: 1, status: null,
  layout: { x: 0, y: 0, w: 320, h: 220, folded: false, parked: false, window: null, parent_frame: null },
  view_state: {}, created_at: 1, updated_at: 1, removed_at: null, ...extra,
});

const snap = (): BoardSnapshot => ({
  project_id: "p1", rev: 3, objects: [obj("a")],
  heads: { a: { object_id: "a", n: 1, parent: null, by: "user", body: "hi", meta: {}, branch_of: null, created_at: 1 } },
  comments: [], snapshots: [], views: [], can_undo: true, can_redo: false, blob_bytes: 0,
  save_state: { project_id: "p1", rev: 3, saved_rev: 2, state: "saving", error: null, load_error: null, read_only: false },
});

beforeEach(() => useBoardStore.setState({ boards: {}, activeProjectId: null, projects: [] }));

test("events for a project not loaded here are ignored", () => {
  expect(useBoardStore.getState().applyEvent({ type: "board:object_upserted", project_id: "p9", object: obj("x"), rev: 1 })).toBe(false);
});

test("upsert, layout, remove and comments apply in place", () => {
  const s = useBoardStore.getState();
  s.loadSnapshot(snap());
  s.applyEvent({ type: "board:object_upserted", project_id: "p1", object: obj("b"), version: 1, rev: 4 });
  s.applyEvent({ type: "board:layout", project_id: "p1", by: "agent", group: "t1",
    objects: [obj("a", { layout: { ...obj("a").layout, x: 40 } })], rev: 5 });
  s.applyEvent({ type: "board:object_removed", project_id: "p1", object_id: "b", rev: 6 });
  s.applyEvent({ type: "board:comment_added", project_id: "p1", rev: 7, thread: {
    id: "c:1", object_id: "a", version: 1, anchor: { type: "line", value: 18 }, state: "open",
    delivered: false, send_now: false, messages: [{ by: "user", text: "why?", at: 1, turn_id: null }] } });
  const b = useBoardStore.getState().boards.p1;
  expect(Object.keys(b.objects)).toEqual(["a"]);
  expect(b.objects.a.layout.x).toBe(40);
  expect(b.comments["c:1"].anchor).toEqual({ type: "line", value: 18 });
  expect(b.rev).toBe(7);
});

test("a new head version drops the cached body; a soft-removed object leaves the field", () => {
  const s = useBoardStore.getState();
  s.loadSnapshot(snap());
  s.applyEvent({ type: "board:object_upserted", project_id: "p1", object: obj("a", { head_version: 2 }), version: 2, rev: 4 });
  expect("a" in useBoardStore.getState().boards.p1.heads).toBe(false);
  s.applyEvent({ type: "board:object_upserted", project_id: "p1", object: obj("a", { removed_at: 9 }), rev: 5 });
  expect(useBoardStore.getState().boards.p1.objects.a).toBeUndefined();
});

test("saved only when the lane wrote the newest revision", () => {
  const s = useBoardStore.getState();
  s.loadSnapshot(snap());                                   // rev 3, saving
  s.applyEvent({ type: "board:saved", project_id: "p1", rev: 2 });
  expect(useBoardStore.getState().boards.p1.saveState?.state).toBe("saving");
  s.applyEvent({ type: "board:saved", project_id: "p1", rev: 3 });
  expect(useBoardStore.getState().boards.p1.saveState?.state).toBe("saved");
});
