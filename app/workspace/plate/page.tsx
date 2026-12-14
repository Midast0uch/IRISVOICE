'use client'

/**
 * A plate in its own window (REQ-17 AC4/AC5/AC9). A second VIEW of the same board
 * object: it reads the board from the backend, hears the same board:* events
 * (BoardSync in the root layout), and reads view_state, so moving a plate to a
 * window is a re-render, not a reset. Closing the window docks the plate back.
 */
import React, { Suspense, useEffect, useMemo } from 'react'
import { useSearchParams } from 'next/navigation'
import { boardApi } from '@/lib/workspace/boardApi'
import { useBoardStore } from '@/stores/boardStore'
import { FIELD_CSS } from '@/components/workspace/field/fieldCss'
import { Plate } from '@/components/workspace/field/Plate'
import { brandVars } from '@/components/chat/header/brandVars'
import { brandPalette } from '@/lib/brandPalette'

function PlateWindow() {
  const q = useSearchParams()
  const projectId = q.get('project') || 'personal'
  const objectId = q.get('object') || ''
  const board = useBoardStore((s) => s.boards[projectId])
  const o = board?.objects[objectId]
  const threads = useMemo(() => (board ? Object.values(board.comments).filter((t) => t.object_id === objectId) : []), [board, objectId])

  useEffect(() => {
    boardApi.read(projectId).then((snap) => useBoardStore.getState().loadSnapshot(snap)).catch(() => { /* shown below */ })
  }, [projectId])
  useEffect(() => { if (o) document.title = o.title }, [o])

  return (
    <div className="iris-field-root" style={{ height: '100vh', borderRadius: 0, ...brandVars(brandPalette()) }}>
      <style>{FIELD_CSS + '.iris-window > .ifr-plate{width:100%!important;height:100%!important}'}</style>
      {!o ? (
        <div className="ifr-kempty" style={{ padding: 20 }}>{board ? 'This object is not on the board any more.' : 'Loading…'}</div>
      ) : (
        <div className="iris-window" style={{ position: 'relative', flex: 1 }}>
          <Plate projectId={projectId} o={{ ...o, layout: { ...o.layout, x: 0, y: 0, w: window.innerWidth, h: window.innerHeight, folded: false, window: null } }}
            level="near" selected inside dragging={false} held={false} dim={false} unseen={false} working={o.status === 'in_progress'}
            threads={threads} glide={false} controls={['dock']} onOpenThread={() => { /* threads open in the main hub's Lens */ }}
            onAction={(_, a) => { if (a === 'dock') window.close() }} />
        </div>
      )}
    </div>
  )
}

export default function PlateWindowPage() {
  return <Suspense fallback={null}><PlateWindow /></Suspense>
}
