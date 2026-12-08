/**
 * CT-1 frontend side of `board:project_changed`
 * (backend/tests/contract/test_project_changed_event_contract.py pins the emitter):
 * the event refreshes the project list, keeps the project the user is looking at,
 * and gives a window with no project the default.
 */
jest.mock("@/lib/workspace/boardApi", () => ({
  boardApi: { projects: jest.fn() },
  flushBoardQueue: jest.fn(),
  queuedCount: jest.fn(() => 0),
}));

import { boardApi } from "@/lib/workspace/boardApi";
import { refreshProjects } from "@/components/workspace/BoardSync";
import { useBoardStore } from "@/stores/boardStore";

const list = (ids: string[]) => ids.map((id) => ({ id, name: id, online: true }));

beforeEach(() => useBoardStore.setState({ boards: {}, activeProjectId: null, projects: [] }));

test("a connected project reaches the switcher; the view does not jump", async () => {
  useBoardStore.setState({ activeProjectId: "personal", projects: list(["personal"]) as never });
  (boardApi.projects as jest.Mock).mockResolvedValue({ projects: list(["personal", "shop"]), default: "shop" });
  await refreshProjects();
  const s = useBoardStore.getState();
  expect(s.projects.map((p) => p.id)).toEqual(["personal", "shop"]);
  expect(s.activeProjectId).toBe("personal");
});

test("a window with no project takes the default", async () => {
  (boardApi.projects as jest.Mock).mockResolvedValue({ projects: list(["personal", "shop"]), default: "shop" });
  await refreshProjects();
  expect(useBoardStore.getState().activeProjectId).toBe("shop");
});

test("an unreachable backend keeps the last list", async () => {
  useBoardStore.setState({ projects: list(["personal"]) as never });
  (boardApi.projects as jest.Mock).mockRejectedValue(new Error("offline"));
  const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
  await refreshProjects();
  expect(useBoardStore.getState().projects.map((p) => p.id)).toEqual(["personal"]);
  warn.mockRestore();
});
