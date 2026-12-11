import { normalizeScreenBox, screenBoxVisible } from '@/components/workspace/field/camera'

describe('stage target coordinates (B25 spatial tracking)', () => {
  const root = { left: 100, top: 50, right: 1100, bottom: 550 }

  test('a plate rect becomes exact 0..1 stage coordinates', () => {
    const box = normalizeScreenBox({ left: 350, top: 175, right: 600, bottom: 300 }, root)
    expect(box).toEqual([0.25, 0.25, 0.5, 0.5])
  })

  test('an edge-clipped plate keeps its real out-of-frame coordinates', () => {
    const box = normalizeScreenBox({ left: 50, top: 25, right: 200, bottom: 100 }, root)
    expect(box[0]).toBeLessThan(0)
    expect(box[1]).toBeLessThan(0)
    expect(screenBoxVisible({ left: 50, top: 25, right: 200, bottom: 100 }, root)).toBe(true)
  })

  test('a plate with less than 8 px visible is not a tracking target', () => {
    expect(screenBoxVisible({ left: 0, top: 0, right: 104, bottom: 100 }, root)).toBe(false)
    expect(screenBoxVisible({ left: 0, top: 0, right: 0, bottom: 100 }, root)).toBe(false)
  })
})
