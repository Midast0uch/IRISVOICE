# Board

Terms are ingredients, not rules. The board is a living whiteboard: a workspace, a studio and a
stage that a camera films. These are the words of an information designer, curator, exhibition
designer and storyboard artist; draw inspiration, or ignore them. Lenses combine. Every plate
carries style: 3D renders (scene_render stills), 2D images, text, pages and elements can mix.
Save reusable items to the library (board_library op=save).

## Glossary

### spatial-arrangement
How plates sit on the canvas; the exhibition designer's floor plan.
- **proximity** - near plates read as related. -> board_layout move / arrange
- **grid arrangement** - tidy rows and columns. -> board_layout arrange (columns)
- **cluster** - a tight group on one topic. -> board_layout move into one area
- **constellation** - scattered plates joined by links. -> board_layout link (to)
- **axis** - a line plates follow, left to right. -> board_layout move with equal y
- **flow** - the order the eye follows. -> link plates in sequence
- **alignment** - shared edges. -> same x or y in board_layout move
- **breathing room** - space between groups. -> gaps larger inside than between groups
- **density** - how packed an area is. -> fewer plates per frame
- **focal plate** - the hero of a group. -> board_layout resize larger (w, h)
- **hierarchy of size** - big = important. -> board_layout resize
- **center of gravity** - where the weight sits. -> place the hero near the middle
- **negative space** - empty field that frames content. -> leave gaps; do not fill every area
- **parking** - set aside finished work. -> board_layout park / unpark
- **fold** - shrink a plate to its title. -> board_layout fold / unfold
- **window** - a plate in its own window. -> board_layout window / dock

### zones-and-regions
The four territories of the board; a curator's wings.
- **build region** - code, docs, tasks. -> board_add kind code, diff, task, document, note
- **make region** - diagrams, images, 3D. -> board_add kind image, diagram, scene; image_edit
- **media region** - video and audio. -> video_edit / video_graphic plates; sound plates
- **run region** - pages, terminals. -> board_add kind page; page_edit
- **wing** - a themed area of the board. -> a frame plate holding related plates
- **frame** - a container plate for a topic. -> board_layout frame / unframe
- **empty region** - a region with no plates; films as empty field. -> board_read empty_regions
- **region map** - the whole board by region. -> board_read region_plates
- **landing** - where a plate arrives by kind. -> board_add places it in its region
- **minimap** - the board in small. -> element minimap (board_read elements=true)
- **legend** - key to what zones mean. -> a note plate or frame title
- **wayfinding** - signs that guide the viewer. -> frame titles, narrate lines, xur light
- **threshold** - the edge between zones. -> region moves; pan between regions

### plates-as-exhibits
Each plate is an object on display; a curator's vocabulary.
- **plate** - one object on the board. -> board_add kind
- **hero exhibit** - the plate to show off. -> make it larger; reveal / fill it on film
- **label** - the title that explains. -> board_add title; frame title
- **caption** - a line of context. -> note plate or comment
- **provenance** - who made it and from what. -> links (to) from sources; made-by
- **version** - a saved state in time. -> board_snapshot save; history
- **diff plate** - before and after as change. -> board_add kind diff
- **task bead** - a plan step with status. -> board_task add / move (backlog, in_progress, review, learned)
- **comment thread** - discussion on a plate. -> board_comment + board_reply; move thread
- **page plate** - live web page. -> board_add kind page; filmed by inside / fill
- **image plate** - layered design. -> image_edit; export with image_export
- **3D plate** - scene with objects. -> scene plate; scene_render for clip or still
- **video plate** - clip or edit. -> video_edit; video_graphic for motion
- **sound plate** - audio layer. -> sound plates; library kind sound
- **mixed exhibit** - plates that share one style. -> same palette in each; library kind look
- **chain** - parts feeding one result. -> board_layout link source -> output
- **dock / keel** - the side shelf of plan and waiting items. -> keel move: show / fold
- **state of life** - plates in different states look real. -> tasks in various statuses

### information-design
The information designer's tools for making content readable.
- **chunking** - split content into groups. -> frames per theme
- **progressive disclosure** - show detail on demand. -> fold plates; inside to open
- **annotation** - notes pointing at details. -> comments, narrate text
- **legend / key** - explains the code. -> note plate
- **color coding** - hue means category. -> one color per region or status
- **iconography** - symbols for kinds. -> plate kinds show their own icons
- **small multiples** - many similar panels compared. -> board_layout arrange of same-size plates
- **before / after** - two states side by side. -> two plates, same size, linked
- **timeline** - things in time order. -> board_layout move along x; snapshots
- **map** - items placed by meaning. -> regions as map
- **data-ink** - show only what carries meaning. -> remove decoration plates
- **storyline** - the order a viewer takes. -> link chain + film moves
- **hierarchy** - parent, child, sibling. -> frames and links
- **overview first** - show the whole, then zoom. -> fit, then region, then reveal

### camera-choreography
The storyboard artist's and cinematographer's words, as board_film stage moves.
- **establishing shot** - the whole scene first. -> fit (frame the whole board)
- **wide shot** - far view. -> zoom 0.22-0.4 (below 0.42 plates become labels)
- **medium shot** - a group in view. -> frame [obj:...] or region (build | make | media | run)
- **close-up** - one plate. -> reveal obj:..., zoom 1.0-1.6
- **push in** - move closer. -> zoom to a larger scale
- **pull out** - move away. -> out, or zoom to a smaller scale
- **fly-to** - travel to a region. -> region arg build | make | media | run
- **pan** - slide sideways. -> pan [dx, dy] (0.3 = a third of the screen)
- **reveal** - bring a plate into view and select it. -> reveal obj:...
- **step inside** - enter a live plate. -> inside obj:...
- **fill** - one plate takes the screen. -> fill obj:...
- **step out** - leave a plate. -> out
- **follow focus** - highlight a plate. -> select [obj:...], xur obj:...
- **rack to thread** - open a comment. -> thread thread:...
- **hold** - stay still. -> wait (seconds)
- **pace** - camera speed. -> pace 0.02 slow and cinematic .. 0.16 normal .. 0.4 snappy
- **ease** - soft start and stop. -> low pace values
- **cut** - an instant change. -> high pace; move at the same time
- **start framing** - the first shot. -> board_film start (fit | none | a move)
- **chrome** - the hub header. -> board_film chrome true / false
- **frame shape** - landscape, vertical, square. -> board_film size
- **live shoot** - film while you build. -> board_record start / stop
- **still** - one picture. -> board_view moves, shots

### narration-and-overlays
Words and marks laid on the picture; the voice of the film.
- **narration line** - one line of IRIS speaking. -> narrate text
- **lower third** - short caption at the bottom. -> narrate text
- **callout** - mark on a detail. -> select, xur, pointer
- **demo cursor** - a visible pointer. -> pointer obj:... or [x, y] 0..1
- **click ripple** - shows a press. -> click
- **hide cursor** - remove pointer. -> hidePointer
- **xur light** - IRIS's light moving to a plate. -> xur obj:...
- **title card** - an opening or closing frame. -> video_graphic text; image_edit still
- **kinetic caption** - words that move. -> video_graphic (M.splitText / M.stagger)
- **chapter** - a named segment. -> narrate at a region move
- **voiceover** - spoken narration. -> video_edit with speech; sound plate
- **Keel overlay** - the plan shelf in view. -> keel true / false
- **clean frame** - no overlay. -> clear; keel false; chrome false

### staging-a-demo
Making the board believable before it is filmed; a set designer's craft.
- **set dressing** - the content that makes it real. -> code, diff, task, page, image, document, note
- **hero scenario** - one story the board tells. -> one theme: a shop, an app, a game
- **plausible detail** - code that would run, a diff with a reason. -> board_add kind code / diff
- **work in progress** - a plan mid-flight. -> board_task in several statuses
- **conversation** - a question and an answer. -> board_comment + board_reply
- **lived-in look** - versions, links, notes. -> several saved versions, links between plates
- **every region has a role** - none left empty. -> board_read empty_regions then fill
- **composition for camera** - groups with space between them. -> board_layout arrange / frame
- **dress rehearsal** - check by picture. -> board_view
- **verdict** - an accepted or rejected result. -> board_verdict
- **safety take** - snapshot before change. -> board_snapshot save

### reveal-sequencing
The order and rhythm in which the board shows itself; the storyboard.
- **beat** - one step of the story. -> a move at a time (at seconds)
- **setup / payoff** - show the problem, then the result. -> region build first, make or run later
- **build-up** - detail adds to detail. -> reveal plates one by one
- **big reveal** - the best plate last. -> fill obj:... near the end
- **rhythm** - the timing of moves. -> 1.5-3 s per camera move; wait between
- **contrast cut** - far then near. -> fit then inside
- **breathing shot** - a pause. -> wait 1-2 s
- **act structure** - opening, middle, close. -> fit; regions; inside; fit
- **callback** - return to an earlier plate. -> reveal the same plate again
- **time-lapse** - build seen fast. -> board_record start, work, stop
- **storyboard** - drawn plan of the shots. -> note plate listing [{at, do, arg}]
- **shot list** - the moves in order. -> board_film moves
- **motion library** - saved camera or motion styles. -> library kind motion
- **transition style** - how shots join. -> library kind transition
- **look** - a saved overall style. -> library kind look

### workspace-and-studio
Plates feed plates: the studio vocabulary for ongoing work.
- **workshop plate** - a plate that makes one part. -> image_edit, page, video_edit, scene
- **assembly** - parts joined into the final piece. -> link parts to the final plate
- **brand kit** - colors, type, logo, motion rules. -> note or image plate; library kind look
- **handover** - a board another person can read. -> frames, links, task beads, notes
- **tidy** - everything has its place. -> frames, arrange, park
- **user context** - what the user selected or is inside. -> board_read user_context
- **undo group** - edits by turn. -> versions
- **export chain** - one plate makes input for another. -> image_export -> layer src (media: names)
- **film as footage** - a page plate becomes video. -> board_film inside / fill
- **layout library** - saved arrangements. -> library kind layout
- **effect library** - saved effects. -> library kind effect

## Toolbox
board_read / find / open / add / update / remove / layout / task / comments / reply / comment /
snapshot / verdict; board_view (pictures), board_film (films: seconds, moves [{at, do, arg}],
start, pace, chrome, size), board_record (action start | stop); board_library (op list | get |
save; kinds motion, transition, effect, look, text, scene3d, sound, layout); every plate's own tools.

## Lenses

### demo-stage
Feels like: a lively, believable project.
Pushes: set dressing, hero scenario, work in progress, conversation, camera choreography.
Levers: build a small real project in one theme; fill every region; show a plan mid-flight; one
answered comment thread; then film region by region and step inside the best plates.
Branch off: before/after boards, a "made in one hour" time-lapse (board_record).

### compositor
Feels like: a studio where every plate builds a part of one great result.
Pushes: workshop plates, assembly, export chain, brand kit.
Levers: plan the end piece; open a workshop per part; link parts to the final plate; assemble.
Branch off: a brand kit plate every other plate reuses.

### tidy-workspace
Feels like: everything has a place.
Pushes: wings, frames, parking, provenance, snapshots.
Levers: frames per topic; arrange grids; park what is done; link sources to outputs.
Branch off: a handover board for another person.

### museum-tour
Feels like: a calm guided walk through an exhibition.
Pushes: establishing shot, wing, label, pace 0.04, narration line, breathing shot.
Levers: fit, then region by region, reveal one hero exhibit per wing, one narrate line each.
Branch off: a quiet portfolio walkthrough.

### heist-montage
Feels like: fast, rhythmic, a project coming together.
Pushes: cut, snappy pace 0.3, time-lapse, contrast cut, click ripple.
Levers: board_record while building; short moves of 1 s; pointer and click on key plates.
Branch off: a trailer for the board.

## Critique
board_read: any empty region you will show? board_view: would a stranger understand the project in
five seconds? Which exhibit is the hero, and does the camera give it time? Do the narration lines
add something the picture does not show? Are the parts of the result linked so the chain can be reused?

## Depth floor - the board lens

Before a board staging part enters the plan:

- **Intent**: what the field must prove at a glance (this is a real project; these tools work
  together; this is one workspace).
- **Timing**: the camera order and the seconds of each look - what the viewer reads first.
- **Parameter**: the region layout, gutters, each plate's size and address, the labels, the
  zoom levels, the pointer path.
- **Relationship**: links between plates, and which plate the story leads to next.
- **Check**: board_view at fit and at zoom, no empty region in frame, no plate overlapping or
  clipped, every plate's content readable at the zoom used.
- **Failure mode**: an empty or loading plate, placeholder text, a field that is a wall of
  plates with no hierarchy.
- **Dependency**: the staged content exists and every plate is filled before it is filmed.
