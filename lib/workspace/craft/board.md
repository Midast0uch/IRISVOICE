# Board

Seeds, not rules. The board is a workspace, a studio and a stage at once. Each dimension
below is a way to use it, with the levers that do it.

## Grammar

### studio
Plates feed plates: the board is a set of workshops, each making a part.
- Plan the end piece, then open a workshop plate per part.
  Levers: board_add a frame for the project; video_edit create / image_edit create /
  board_add kind=page for the parts; board_layout link each part to the final plate.
- Any plate can make a part for another: an image plate designs a background, a title
  frame, a UI mockup or a sticker that becomes a video layer or shot (image_export ->
  layer src); a page plate becomes footage when filmed (board_film inside/fill) or a
  picture (page_check); a video graphic (HTML/CSS/JS motion) becomes an animated element;
  the 3D plate (when present) renders objects, scenes and turntables; sound plates shape
  the mix.
  Levers: export from one plate, import into the next (media: names); keep the chain
  visible with links.
- A brand kit plate keeps every part consistent: colors, type, logo, motion rules.
  Levers: a note or image plate with the kit; reuse its values in every style object.

### stage
When the board itself will be seen - in a film, a picture, a demo.
- A real project reads as real: code that would run, a diff with a reason, tasks in
  different states, a page that renders, a picture, a comment with an answer.
  Levers: board_add (code, diff, task, page, image, document, note), board_task states,
  board_comment + board_reply.
- Every region has a role and an empty region films as empty field.
  Levers: board_read region_plates / empty_regions; fill build, make, media and run.
- Composition for the camera: groups with space between them, so each frames well.
  Levers: board_layout move / arrange / frame; board_view to check the picture.
- Life shows motion: plates arriving, IRIS's light moving, stepping inside a plate.
  Levers: board_record while you build; board_film with moves (region, frame, reveal,
  zoom, pan, inside, fill, pointer, click, xur, narrate, pace).

### workspace
When the board is for the user's ongoing work.
- Everything has a place: frames per topic, links from sources to outputs, done work
  parked.
  Levers: board_layout frame / link / arrange / park; board_task for the plan.
- Safety before big changes.
  Levers: board_snapshot save; undo groups by turn.
- The user's context comes first: what they selected or are inside.
  Levers: board_read user_context.

## Toolbox
board_read / find / open / add / update / remove / layout / task / comments / reply /
comment / snapshot / verdict; board_view (pictures), board_film (films), board_record
(record while working); every plate's own tools.

## Lenses

### demo-stage
Feels like: a lively, believable project.
Pushes: stage (real content in every region), life (motion).
Levers: build a small real project in one theme (a shop, an app, a game); fill every
region; show a plan mid-flight; one comment thread answered; then film region by region,
step inside the best plates, or record yourself building it.
Branch off: before/after boards, a "made in one hour" time-lapse (board_record).

### compositor
Feels like: a studio where every plate builds a part of one great result.
Pushes: studio (many workshops, one assembly).
Levers: plan the end piece; open a workshop per part (image plate backgrounds and title
frames, page plate UI, video graphic motion, board footage, sound); link parts to the final
plate; assemble.
Branch off: a brand kit plate every other plate reuses.

### tidy-workspace
Feels like: everything has a place.
Pushes: workspace (frames, links, parking, snapshots).
Levers: frames per topic; arrange grids; park what is done; link sources to outputs;
snapshot before big changes.
Branch off: a handover board for another person.

## Critique
board_read: any empty region you will show? board_view: would a stranger understand the
project in five seconds? Are the parts of the result linked so the chain can be reused?
