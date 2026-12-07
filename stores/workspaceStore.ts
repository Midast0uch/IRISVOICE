/**
 * The composer's open project folder and files (components/chat/composer/ProjectBar.tsx).
 *
 * Workspace hub D23 (2026-12-07): everything else this store held - Kanban
 * sections and cards, the archive, the Views lane, focus presets, agent task
 * cards, snapshots and the zundo history - belonged to the old hub and is
 * replaced by the board (backend/workspace/board_service.py, stores/boardStore.ts).
 * The tabs persist in localStorage on their own; before, they were saved only
 * while the old hub happened to be mounted.
 */
import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'

export type TabType = 'file' | 'folder' | 'conversation' | 'document' | 'terminal'

export interface WorkspaceTab {
  id: string
  type: TabType
  path: string
  label: string
  icon: string
  isVirtual?: boolean
}

interface WorkspaceStore {
  tabs: WorkspaceTab[]
  activeTabId: string | null
  addTab: (tab: WorkspaceTab) => void
  removeTab: (tabId: string) => void
  setActiveTab: (tabId: string | null) => void
}

export const MAX_TABS = 40

export const useWorkspaceStore = create<WorkspaceStore>()(
  persist(
    (set) => ({
      tabs: [],
      activeTabId: null,
      addTab: (tab) =>
        set((s) => ({
          tabs: s.tabs.some((t) => t.id === tab.id) ? s.tabs : [...s.tabs, tab].slice(-MAX_TABS),
          activeTabId: tab.id,
        })),
      removeTab: (tabId) =>
        set((s) => ({
          tabs: s.tabs.filter((t) => t.id !== tabId),
          activeTabId: s.activeTabId === tabId ? null : s.activeTabId,
        })),
      setActiveTab: (tabId) => set({ activeTabId: tabId }),
    }),
    {
      name: 'iris_workspace_tabs',
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({ tabs: s.tabs, activeTabId: s.activeTabId }),
    },
  ),
)
