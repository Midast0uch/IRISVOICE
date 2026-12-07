'use client'

/**
 * The board stage (workspace hub D27): the real hub, full screen, for one project,
 * driven through `window.__irisStage` by the backend recorder
 * (backend/workspace/media/capture.py) for the agent's board view and its video
 * footage. Opened only by IRIS's own headless browser on 127.0.0.1.
 *
 * `?project=<id>`; `&clean=1` hides the first-run tips and guide so a recording
 * shows the product, not its onboarding.
 */
import React, { Suspense, useEffect, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import { WorkspaceHub } from '@/components/workspace/WorkspaceHub'
import { brandVars } from '@/components/chat/header/brandVars'
import { brandPalette } from '@/lib/brandPalette'

function Stage() {
  const q = useSearchParams()
  const project = q.get('project') || 'personal'
  const [ok, setOk] = useState(false)
  useEffect(() => {
    if (q.get('clean') === '1') {
      try {
        localStorage.setItem('iris.board.tipsUsed', '1')
        localStorage.setItem('iris.board.guide', 'done')
        localStorage.removeItem(`iris.board.cam.${project}`)
      } catch { /* a private profile: tips may show */ }
    }
    setOk(true)
  }, [q, project])
  if (!ok) return null
  return (
    <div style={{ position: 'fixed', inset: 0, display: 'flex', ...brandVars(brandPalette()) }}>
      <WorkspaceHub stageProject={project} />
    </div>
  )
}

export default function StagePage() {
  return <Suspense fallback={null}><Stage /></Suspense>
}
