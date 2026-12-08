'use client'

/**
 * BoardSync (workspace hub T2.5, REQ-1 AC3): mounted once at the app root, so the
 * board mirror hears every `board:*` event whether or not the hub is open.
 * After a burst of events it refreshes the save state and undo flags once
 * (debounced), which is also what the Keel header shows (REQ-21 AC2).
 */
import { useEffect } from 'react'
import { useBoardStore, type BoardEvent } from '@/stores/boardStore'
import { boardApi, flushBoardQueue, queuedCount } from '@/lib/workspace/boardApi'

const META_DEBOUNCE_MS = 300

/**
 * `board:project_changed` (design.md CONTRACT LOCK): a folder was connected, the
 * default changed, or a turn moved to another project - in this window or another.
 * The project list is refetched so the switcher never shows a stale set. The view
 * itself does not jump to the agent's project (REQ-21: the board never surprises);
 * a window with no project yet takes the default.
 */
export async function refreshProjects(): Promise<void> {
  try {
    const r = await boardApi.projects()
    useBoardStore.getState().setProjects(r.projects, r.default)
  } catch (err) {
    console.warn('[BoardSync] project list refresh failed', err)
  }
}

export function BoardSync(): null {
  useEffect(() => {
    if (typeof window === 'undefined') return
    const timers = new Map<string, ReturnType<typeof setTimeout>>()

    const refreshMeta = (projectId: string) => {
      const t = timers.get(projectId)
      if (t) clearTimeout(t)
      timers.set(projectId, setTimeout(async () => {
        timers.delete(projectId)
        try {
          const st = await boardApi.saveState(projectId)
          useBoardStore.getState().setMeta(projectId, {
            saveState: st, canUndo: !!st.can_undo, canRedo: !!st.can_redo,
          })
        } catch (err) {
          console.warn('[BoardSync] save state refresh failed project=%s', projectId, err)
        }
      }, META_DEBOUNCE_MS))
    }

    const onEvent = (e: Event) => {
      const ev = (e as CustomEvent<BoardEvent>).detail
      if (ev?.type === 'board:project_changed') { void refreshProjects(); return }
      try {
        if (useBoardStore.getState().applyEvent(ev) && ev.project_id && ev.type !== 'board:saved') {
          refreshMeta(ev.project_id)
        }
      } catch (err) {
        console.warn('[BoardSync] event failed type=%s', ev?.type, err)
      }
    }
    window.addEventListener('iris:board_event', onEvent as EventListener)
    // REQ-21 AC1: send changes that waited while IRIS was not reachable
    const flush = () => { if (queuedCount()) void flushBoardQueue() }
    const tick = setInterval(flush, 5000)
    window.addEventListener('online', flush)
    flush()
    return () => {
      window.removeEventListener('iris:board_event', onEvent as EventListener)
      window.removeEventListener('online', flush)
      clearInterval(tick)
      timers.forEach((t) => clearTimeout(t))
    }
  }, [])
  return null
}

export default BoardSync
