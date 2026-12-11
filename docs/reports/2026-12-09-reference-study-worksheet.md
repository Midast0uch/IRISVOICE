# Reference study worksheet - IRIS board promo (2026-12-09)

What two professional promos do, measured with the same code as our films, and what our
board film does with it. The numbers come from `backend/workspace/media/lints.py` on:

- B22 `D:\IRIS\scratch\promo_runs\videos\B22.mp4` - 45 s, 1920x1080, 30 fps
- B23 `C:\Users\midas\Downloads\IRIS_One_Field_Every_Tool.mp4` - 30 s, 1920x1080, 30 fps
- ref-1 `D:\IRIS\scratch\ref\ref-1.mp4` - 92 s, 24 fps
- ref-2 `D:\IRIS\scratch\ref\ref-2.mp4` - 87 s, ~30 fps

## The numbers

| measure              | B22  | B23  | ref-1 | ref-2 |
|----------------------|------|------|-------|-------|
| shots measured       | 4    | 14   | 44    | 80    |
| hard cuts            | 2    | 8    | 19    | 47    |
| cuts per minute      | 2.7  | 16.0 | 12.4  | 32.5  |
| unique looks         | 1    | 1    | 22    | 20    |
| low-energy cut share | 1.00 | 1.00 | 0.26  | 0.42  |
| flat area %          | 68.8 | 64.9 | 32.3  | 59.0  |
| median luma          | 7.3  | 10.3 | 51.0  | 241.3 |
| tonal range          | 64.7 | 82.5 | 137.7 | 8.3   |
| plate type on screen | ~4   | 12.7 | 28-60 | 28-60 |

## What the references do that our film does not

1. **Light.** Their frames are not near-black: ref-1 sits at a mid grey, ref-2 is a bright
   field. Our board is dark by design, so the film reads as one dark texture. A promo needs
   a light source in the frame (a bright plate, a glowing element, a warm field) in every
   shot, not only at the end.
2. **A different picture per shot.** refs change grade, framing, subject and material 20+
   times. Ours is one look: the same dark board at different zooms. The cut lands on nearly
   the same frame (low-energy share 1.00).
3. **Cuts that change composition.** A cut between two frames of similar luma and layout
   is invisible. The refs cut between a wide and a macro, or a dark and a bright frame.
4. **Type that reads.** Plate type at 12 px is at the floor; refs show 28-60 px UI type.
5. **A designed end.** The last seconds hold a card or a logo on a clean field.

## Levers in our tools (general, not a recipe)

- `board_film` moves: `inside` / `fill` for the close shot (type 11 px and more), `zoom`
  0.22-1.6, `frame`, `region`, `thread`, `pointer {at, size}`, `keel`.
- `video_edit look` per item, or a designed frame between items: the cut changes the
  picture, not only the clip.
- Layers: a text layer inside 0.08..0.92 on both axes; a large type size (24 px and more
  at 1080).
- `image_edit` / `video_graphic` / `video_card`: a bright graphic frame is a look change.
- Light: a high-key background (`settings background`), a light look, or a bright plate
  in frame.

## The takeaway

B23 improved pacing (16 cuts/min, longest take 13 %) and legibility (12.7 px). The
remaining gap to the references is the SAME three things in both our films: one look,
a dark picture, and cuts that change nothing. Those are design choices the agent makes,
not missing tools: the tools to change look, light and composition exist.
