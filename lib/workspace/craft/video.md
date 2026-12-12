# Video

This is a glossary, not a rulebook. The terms are what editors, cinematographers, motion designers,
colorists, VFX artists, title designers and sound people say to each other - ingredients to draw
inspiration from. Combine lenses from different trades; any style can be invented, and you can save
your own motion, transition, effect, look, text, scene3d, sound and layout items to the library
(board_library op=list/get/save). 3D scenes, 2D images, text, the camera moves and angles inside clips,
and graphic elements all carry style, and several styles can work together in one piece.

## Glossary

### editing-and-cuts
How picture is joined, trimmed and ordered - the editor's vocabulary.
- **hard cut** - an instant change from one shot to the next. -> video_edit transition {kind:"cut"}
- **jump cut** - a cut inside one take that skips time. -> video_edit add the same clip twice, in/out
- **match cut** - a cut joined by shape, motion or idea. -> end on a zoom the next shot continues
- **cutting on action** - the cut hides inside a movement. -> in-point mid-motion on the next shot (in)
- **L-cut** - next picture arrives while old sound continues. -> audio_add at after the shot start
- **J-cut** - next sound arrives before its picture. -> audio_add at slightly before the next shot's start
- **cutaway** - a shot of something that supports the main action. -> video_edit overlay_add
- **cross-cutting** - alternating two lines of action. -> interleave shots with video_edit move
- **smash cut** - a violent cut from calm to loud. -> cut transition + video_sound impact
- **montage** - many short shots build one idea. -> video_edit items=[...] with short seconds
- **b-roll** - supporting footage over the main line. -> overlay_add; board_record of IRIS working

### transitions
How one shot hands over to the next - the cut, the dissolve, the designed move.
- **cut** - no transition. -> transition {kind:"cut"}
- **dissolve / cross-fade** - one image melts into another. -> kind dissolve or fade, dur 0.3-1.0
- **dip to black / white** - fade out then in through a color. -> kind fadeblack or fadewhite
- **wipe** - an edge sweeps the old shot away. -> wipeleft/right/up/down, diagtl/tr/bl/br
- **push / slide** - the new shot pushes the old out of frame. -> slideleft/right/up/down
- **smooth slide** - a slide with soft eased edges. -> smoothleft/right/up/down
- **iris** - a circle opens or closes on the new picture. -> circleopen, circleclose, circlecrop
- **barn door** - the frame opens from the centre line. -> vertopen, vertclose, horzopen, horzclose
- **cover / reveal** - new shot slides over, or the old slides off. -> coverleft/right, revealleft/right
- **zoom transition** - punch into the old shot and out of the new. -> zoomin
- **whip pan** - a fast blurred pan hides the cut. -> hblur; or a shot motion x sweep with ease in
- **pixelize / mosaic** - the picture breaks into blocks. -> pixelize
- **matte / shape transition** - a graphic shape reveals the next shot. -> library kind transition

### camera-moves
What a real camera does, and what it says. Realized inside a clip, on the board or in a 3D scene.
- **push-in / dolly in** - toward the subject; attention. -> motion {from:{zoom:1},to:{zoom:1.15}}
- **pull-out / dolly out** - move away; reveal, context, isolation. -> motion zoom 1.3 -> 1.0
- **pan** - rotate left or right on a fixed point. -> motion x 0.4 -> 0.6; board_film pan [dx, dy]
- **tilt** - rotate up or down. -> motion y 0.6 -> 0.4
- **truck / track** - sideways with the subject. -> motion x change at zoom > 1; scene camera keys
- **handheld** - small human shake, urgency, realism. -> effects ["shake"]
- **orbit / arc** - circle the subject. -> scene_edit op=camera orbit {turns, radius, height}
- **dolly zoom (vertigo)** - dolly and zoom opposed; the room warps. -> scene_edit camera keys position + fov
- **rack focus** - focus shifts between planes. -> layer effects blur on one layer, keys to swap
- **whip pan** - very fast pan with blur. -> video_edit transition hblur
- **crash zoom** - a sudden fast zoom in. -> motion zoom 1 -> 2 ease out, 0.3 s; or effects ["punch"]
- **establishing shot** - a wide opening that places the viewer. -> board_film fit or region, pace 0.03
- **ease** - acceleration of the move. -> motion ease linear / in / out / inout

### shot-size-and-angle
How much of the subject is in frame and from where we look.
- **extreme wide / establishing** - the world, the subject tiny. -> board_film zoom 0.22-0.3, fit
- **wide / long shot** - the full subject in its space. -> board_film zoom 0.4, region
- **medium shot** - the subject from the waist, or a plate whole. -> board_film frame [obj:..]
- **close-up** - the face or the key detail. -> board_film fill obj; zoom 1.2
- **extreme close-up / macro** - a tiny detail or texture. -> motion zoom 2-3 on a still; board_film inside
- **over-the-shoulder** - the view past one subject to another. -> scene_edit camera position behind an object
- **POV** - the viewer sees through the character's eyes. -> scene_edit camera at a character's head
- **eye level** - neutral, honest. -> scene camera at subject height
- **low angle / hero angle** - looking up; power, scale. -> scene camera below target
- **high angle** - looking down; smallness, overview. -> scene camera above target
- **dutch angle** - a tilted horizon; unease. -> layer rotation keys 4-8 degrees; scene camera roll via keys

### filming-the-board
The product's own board as the subject: the plates ARE the picture, so frame their content, not the space around it.
- **the board is the set** - the field is the picture; the controls are not. -> board_film chrome false and keel false on a clean stage
- **establishing shot** - one wide beat places the viewer in the space. -> board_film fit or region, then move in
- **step inside** - the close shot: the plate's real content, readable. -> board_film inside obj:.., zoom 1.0-1.6
- **fill the frame** - the subject edge to edge; no empty field around it. -> board_film fill obj:..
- **thread the work** - follow one line of work across plates. -> board_film thread thread:..
- **the cursor is an actor** - it shows where attention goes; give it weight. -> board_film pointer {at:[x,y], size:2-3}, click
- **type on screen** - plate type must read: 10 px or more on screen. The take reports ui_px. -> film close (inside / fill); a wide field only establishes
- **live page** - a page plate runs when the camera is close to it or it is selected. -> board_film frame or inside a page plate at zoom >= 1.05

### tracking-and-parallax
Making flat layers feel locked to a space. Sticking things to motion.
- **parallax** - near layers move more than far ones. -> layer keys x with different amounts per layer
- **2.5D** - flat images placed at depths and moved by a camera. -> scene_edit image panels, camera keys
- **match-move / camera solve** - recreate a real camera move. -> video_graphic M.timeline of the same push
- **point track** - a point follows a feature. -> layer keys x/y by hand against the shot's motion
- **planar track** - a flat surface is tracked and replaced. -> layer shape/image with keys x,y,scale,rotation
- **screen replacement** - new content on a screen. -> layer image with keys matching the move
- **depth of field** - sharp plane, blurred planes. -> layer effects blur on the back layers
- **layer depth stack** - foreground, middle, background. -> layer_add z-order with layer_move

### lens-and-optics
What glass does to the picture.
- **focal length** - wide distorts and exaggerates depth, long compresses it. -> scene_edit camera fov
- **wide-angle** - stretched edges, big space. -> scene fov 70-90; board_film zoom 0.3
- **telephoto / compression** - flattened planes, close backgrounds. -> scene fov 15-30
- **anamorphic** - horizontal flares, oval bokeh, wide ratio. -> image layer blend screen (kind effect)
- **bokeh** - out-of-focus highlights as soft discs. -> video_graphic blurred circles; layer blur + blend add
- **depth of field** - how thin the sharp zone is. -> layer effects blur on the non-focus layers
- **lens flare** - light scatter inside the lens. -> image layer, blend screen/add; video_graphic radial glow
- **vignette** - darker corners. -> color vignette 0-1
- **chromatic aberration** - colour fringes at edges. -> effects ["chroma"]; layer effects chroma
- **film grain** - texture of emulsion. -> color grain; look cinematic
- **letterbox** - bars for a wide ratio. -> two layers shape rect black top and bottom

### composition
Where things sit in the frame.
- **rule of thirds** - subjects on the thirds lines. -> layer x/y .33/.66; motion centers
- **centre / symmetry** - authority, calm. -> layer x .5 y .5
- **leading lines** - lines guide the eye. -> shape line / arrow layers
- **negative space** - empty room around the subject. -> layer off-centre; headline in the empty side
- **framing within a frame** - a window or door round the subject. -> shape rect stroke layer over the shot
- **foreground / midground / background** - layered depth. -> overlay layer slightly blurred in front
- **focal point** - the one place the eye lands. -> glow on the focal layer; blur the rest
- **hierarchy** - the order of what is read. -> sizes, weights and color of layers
- **safe area** - the zone that survives cropping. -> keep text inside 0.08 .. 0.92 of the frame
- **aspect ratio** - the frame shape. -> video_edit create/settings size landscape/vertical/square/4k
- **split screen** - two or more pictures side by side. -> overlay_add x/y/w/h 0..1
- **picture-in-picture** - a small frame over a large one. -> overlay_add w .3 h .3

### motion-design
The twelve principles of animation and the words of the motion designer.
- **timing** - how many frames an action takes. -> layer enter dur; video_graphic M.timeline
- **ease in / ease out** - slow start, slow end. -> motion ease inout; key ease in/out
- **overshoot** - go past the target, then settle. -> key ease "back"; M.spring
- **anticipation** - a small move opposite to the main one. -> keys: a small negative step before the move
- **follow-through** - parts keep going after the body stops. -> M.spring; keys with a late settle
- **overlapping action** - parts move at different times. -> M.stagger on children
- **squash and stretch** - a body deforms to show weight. -> layer keys scale x/y in opposite directions
- **staging** - make the idea unmistakable. -> one focal layer; dim the rest
- **exaggeration** - push the move further for clarity. -> scale keys 0 -> 1.15 -> 1
- **stagger** - children start one after another. -> M.stagger; layers with enter at stepped times
- **spring** - physics-based settle. -> M.spring
- **motion path** - the route a layer takes. -> keys x/y; M.drawPath
- **loop** - motion that ends where it began. -> video_graphic render(t) with a periodic function
- **reveal** - an element appears with a motive. -> enter wipe, drop, pop, blur
- **mask reveal** - a shape uncovers a layer. -> enter wipe; video_graphic clip-path
- **morph** - one shape becomes another. -> video_graphic M.timeline with SVG path interpolation

### kinetic-type-and-titles
Words as performers; the title designer's craft.
- **kicker / eyebrow** - a tiny label above a headline. -> video_text kicker; layer_add text kicker
- **headline** - the big line. -> video_text style headline
- **subhead / deck** - a supporting line. -> video_text sub
- **kinetic typography** - words animate with meaning. -> video_text style kinetic; M.splitText
- **typewriter** - letters appear one by one. -> video_text style typewriter
- **word-by-word / line reveal** - one unit at a time. -> M.splitText + M.stagger
- **text on a path** - letters follow a curve. -> video_graphic SVG textPath + M.drawPath
- **counter / ticker** - a number counts up. -> video_text style counter; M.counter
- **lower third** - name or label in the bottom third. -> video_text style lower; position bottom-left
- **title card** - a full-frame title. -> video_card style title
- **end card / outro** - closing frame with the name and call to act. -> video_card style end
- **weight contrast** - light next to black. -> two text layers: weight 200 and 800
- **text mask / knockout** - video shows through letters. -> video_graphic background-clip text; layer blend
- **subtitle / caption** - words of speech for sound-off viewing. -> subtitle_add; video_text style subtitle
- **type pairing** - two families that work together. -> style font on kicker vs headline
- **legibility** - contrast, size, dwell time. -> style bg, radius, pad; shadow effect; length >= words / 3

### graphic-elements
Shapes, lines and UI pieces that make it feel designed.
- **shape layer** - vector shape. -> layer_add type shape; shape rect|circle|line|arrow|underline
- **stroke / fill** - outline and inside color. -> layer shape fill, stroke, stroke_w
- **trim path / draw-on** - a line draws itself. -> enter wipe on a line/arrow; video_graphic M.drawPath
- **mask** - a shape hides part of a layer. -> enter wipe; video_graphic clip-path
- **matte / track matte** - one layer cuts another. -> video_graphic mask-image or clip-path
- **callout** - a pointer that names a thing. -> arrow/circle/underline layer + text layer on the same shot
- **highlight / spotlight** - dim all, light one. -> dark rect layer opacity .6 with a hole in video_graphic
- **UI highlight / cursor / click ripple** - show an action on screen. -> board_film pointer + click
- **glass card / panel** - frosted rounded rectangle. -> shape rect fill low opacity, radius; blur effect
- **badge / sticker** - a small mark with attitude. -> text layer style bg radius, rotation keys
- **chart / data viz** - bars, lines, rings that grow. -> video_graphic M.counter + M.timeline
- **HUD / corner brackets** - sci-fi interface frame. -> html layer; video_graphic mono type + lines
- **logo build / reveal** - a mark assembles. -> video_graphic M.timeline; scene_edit text/image panel
- **gradient field** - smooth color background. -> image_edit gradient plate; layer image fit
- **blend mode** - how a layer mixes with those below. -> layer blend screen|add|multiply|overlay
- **designed still** - a poster or UI frame used as a shot. -> image_edit + image_export; add with motion

### effects-and-vfx
Looks made after the shot: light, glitch, particles, lens, texture.
- **glow / bloom** - bright areas bleed light. -> layer effects glow; library kind effect
- **chromatic aberration** - RGB split at edges. -> effects ["chroma"]; layer effects chroma
- **RGB split / glitch** - channels offset on hits. -> effects ["glitch"]; layer effects glitch
- **datamosh** - compression artefacts smear motion. -> library kind effect; video_graphic canvas smear
- **motion blur** - smear along the move. -> color blur; transition hblur
- **film grain / noise** - texture. -> color grain; grade film
- **light leak** - orange wash at an edge. -> image layer blend screen/add
- **flash / strobe** - a white hit. -> effects ["flash"]
- **punch / hit** - a quick zoom on a beat. -> effects ["punch"]
- **shake / shudder** - camera tremble. -> effects ["shake"]
- **drift / float** - slow camera sway. -> effects ["drift"]
- **displacement / ripple** - warp by a map. -> video_graphic SVG feDisplacementMap; library kind effect
- **particles** - many small moving elements. -> video_graphic canvas render(t); scene_edit small spheres
- **lens flare** - streak and ghost of light. -> image layer blend screen/add
- **scanlines / CRT** - old-screen lines. -> video_graphic repeating-gradient overlay, blend multiply
- **VHS / analog** - tape wobble and color bleed. -> grade vintage + glitch + grain; library kind look
- **shadow / drop shadow** - lift an element. -> layer effects shadow
- **compositing** - assembling many layers into one picture. -> layer_add stack with blends

### color-and-grade
The colorist's words: balance, contrast, look.
- **grade** - the final color treatment. -> color grade teal_orange|warm|cool|mono|vintage|punch|film|neon
- **look** - one grade plus effects for the whole film. -> settings look tech|energetic|cinematic|clean
- **LUT** - a color lookup table. -> grade presets; library kind look
- **teal and orange** - cool shadows, warm skin and highlights. -> grade teal_orange
- **bleach bypass** - desaturated, high contrast, gritty. -> color saturation .6 contrast 1.2; grade film
- **split-tone** - one hue in shadows, another in highlights. -> grade teal_orange; library kind look
- **monochrome / duotone** - one or two hues. -> grade mono; a tinted layer blend multiply
- **contrast curve / S-curve** - dark darker, bright brighter. -> color contrast 1.1, gamma
- **lift / gamma / gain** - shadows, mids, highlights. -> color brightness, gamma, contrast
- **saturation / vibrance** - strength of color. -> color saturation 0..2
- **color temperature** - warm or cool white balance. -> color temperature (warm ~5200, cool ~8200)
- **fade / matte look** - milky blacks. -> color contrast .92 brightness .03; grade soft
- **color palette / harmony** - complementary, analogous, triadic. -> text accent, shape fill, scene color
- **accent color** - one hue for the one thing that matters. -> text style color; shape stroke
- **neon** - saturated glows on dark. -> grade neon; layer glow
- **vintage / film stock** - warm, grainy, soft. -> grade vintage, film; color grain

### light
How light shapes mood. Realized in 3D scenes, images and grade.
- **key / fill / rim (three-point)** - main, softener, edge. -> scene_edit lights directional + point
- **high key** - bright, low contrast, optimistic. -> bright background; grade soft; brightness up
- **low key** - dark, high contrast, mystery. -> dark field; contrast up; vignette
- **chiaroscuro** - strong light against deep dark. -> scene spot with shadow on dark ground
- **rim / back light** - an edge glow separating subject. -> scene point light behind the object
- **practical** - a light source visible in frame. -> scene emissive material, emissive_intensity
- **volumetric / god rays** - visible beams. -> video_graphic gradients; layer blend screen
- **soft light vs hard light** - diffuse or sharp shadows. -> scene light shadow on/off; ambient
- **silhouette** - subject as a dark shape against light. -> scene object flat black; bright background
- **specular / sheen** - highlight shine. -> scene material metalness, roughness
- **shadow** - cast and contact shadows. -> scene ground {shadow}; layer effects shadow
- **IRIS light (xur)** - the board's moving light. -> board_film xur obj:..

### time
Time as material: speed, stillness, loops.
- **slow motion** - time stretched for weight. -> video_edit speed 0.1-0.5
- **fast motion / time-lapse** - time compressed to show a process. -> speed 2-8
- **speed ramp** - speed changes inside a move. -> split the clip into shots of different speed
- **freeze frame** - one frame held. -> add the same clip with a tiny in/out and seconds
- **reverse / rewind** - play backwards. -> reverse true
- **hyperlapse** - a moving time-lapse. -> speed 6-8 with motion from/to
- **bullet time** - a frozen moment with a moving camera. -> scene_edit orbit around a frozen object
- **loop / seamless loop** - end meets start. -> video_graphic periodic render(t)
- **hold** - a still pause before or after action. -> wait move in board_film; fade
- **breath** - a quiet gap before a peak. -> fadeblack 0.3-0.5 s; music dip
- **time jump / ellipsis** - skip over time. -> jump cut; kicker text "2 hours later"

### story-and-hooks
Shape of the whole piece, the editor and writer's words.
- **hook** - what makes a viewer stay. -> a strong first shot with motion and text
- **cold open** - start mid-action, before titles. -> first shot is the payoff; title later
- **teaser** - a hint of what is coming. -> short shots, a riser, a final title
- **problem - solution** - a pain then the answer. -> two looks: chaos then clean; before/after
- **before / after** - contrast of states. -> adjacent shots with opposite grade and speed
- **reveal** - the hidden thing shown. -> push + impact + enter pop or wipe
- **payoff** - the promise paid. -> the peak shot with its sound and title
- **setup / punchline** - build then release. -> riser then impact; silence before
- **three-act structure** - setup, confrontation, resolution. -> sections by chapter cards
- **montage (sequence / parallel)** - compressed progress. -> items=[...] short shots
- **feature walkthrough** - each feature in its own beat. -> board_film inside per plate + one callout
- **show, don't tell** - the picture proves. -> board_record of a real task; text adds the benefit
- **specificity** - a real example beats a list. -> a real task on screen
- **chapter / act cards** - mark the turns. -> video_card style feature
- **call to action** - the last ask. -> video_card style end
- **explainer arc** - problem, idea, steps, recap. -> numbered kickers per shot

### pacing-words
Words editors use for tempo. They name a feel; they do not set one.
- **tempo** - speed of events. -> shot beats; music bpm
- **cadence** - repeating pattern of lengths. -> beats per shot 2-2-4
- **staccato** - short, clipped. -> 0.3-0.8 s shots
- **legato** - long, flowing. -> long dissolves, slow motion
- **acceleration / deceleration** - tempo rising or falling. -> shot lengths shrinking or growing
- **breath / beat of silence** - a gap that gives weight. -> a hold; music gap
- **swing / syncopation** - off-grid timing. -> cut between the beats
- **tension / release** - the tightening and let-go. -> riser then impact; fast then hold
- **steady pulse** - regular cuts. -> beats 4 every shot
- **dwell time** - how long a frame stays. -> seconds >= content / reading time

### 3d-in-video
Using the 3D scene plate (scene_edit / scene_render) as a shot or a layer.
- **hero object** - one object that carries the film. -> scene_edit add one model or shape, metal material
- **turntable** - the object rotates on a stand. -> scene_edit spin {axis, turns}; or camera orbit
- **product shot** - clean, lit, glossy. -> scene ground {shadow}; three lights; material roughness .2
- **orbit** - camera circles the subject. -> scene_edit op=camera orbit
- **dolly zoom** - the vertigo effect. -> scene_edit camera keys position + fov
- **exploded view** - parts separate to show structure. -> scene objects keys position outward
- **environment / set** - the world around. -> scene ground, fog {color, near, far}, background
- **material / PBR** - metal, rough, emissive, texture. -> material {metalness, roughness, emissive}, texture
- **text in 3D** - extruded or floating words. -> scene object shape text
- **image panel in 3D** - a flat picture in space. -> scene object shape image
- **model import** - glb, fbx, obj and more. -> scene_edit model {src, fit, clip}
- **character / creature** - a rigged figure with clips. -> scene_edit character/creature {clip, expression}
- **rig / IK** - bones that follow a target. -> scene_edit rigs {ik}
- **transparent render** - 3D over footage. -> scene_render transparent true; layer_add type clip

### platform-and-formats
Where it will be watched decides its shape.
- **landscape 16:9** - screens, trailers, YouTube. -> size landscape
- **vertical 9:16** - phones, reels, shorts. -> size vertical
- **square 1:1** - feeds. -> size square
- **4k / UHD** - big screens. -> size 4k
- **sound-off viewing** - captions carry the story. -> subtitle_add; text layers
- **demonstration** - Ask what the viewer should know how to do. Follow an action from
  its starting state through the control to the visible result. An example can distract
  from the feature. Mute the cut and name what changed before reading the caption.
  Check video_review action_frames for collisions, missing steps and late labels.
  Follow the changed object into the next shot. Repair the source or timing and check again.
- **hook window (first 1-2 s)** - thumbnail moment. -> a bold first frame with text
- **loop format** - end matches start. -> same first and last frame
- **duration norms** - social 10-30 s, promo 30-60 s, trailer 45-120 s. -> video_review purpose
- **frame rate** - 24 cinematic, 30 video, 60 smooth. -> video_edit create fps / settings fps

### finishing
What separates made from crafted.
- **safe area / title safe** - text away from the edge. -> layer x/y between 0.08 and 0.92
- **loudness (LUFS)** - integrated level; about -14 online. -> settings lufs
- **true peak / clipping** - never over 0 dB. -> audio_add gain_db; video_export checks
- **legibility** - contrast and time to read. -> style bg + shadow; length
- **consistency** - margins, type, colors, motion language. -> reuse the same style objects
- **fade in / out** - soft start and end. -> settings fade {in, out}
- **QC / contact sheet** - review frames. -> video_review (vision true); video_inspect
- **export / deliver** - H.264 MP4 plus audio. -> video_export
- **polish details** - vignette, grain, glow, aligned elements. -> color vignette/grain; layer effects

## Toolbox
Footage: board_film, board_record, board_view, video_import. Shots: video_edit add/update (motion,
speed, reverse, color, effects, beats, transition). Layers: layer_add (text, image, shape, html; keys,
enter/exit, effects, blend). Parts from other plates: image_edit/image_export, video_graphic,
video_text, video_card, scene_edit + scene_render (the 3D plate). Sound: video_music, video_sound,
video_voice, video_beats, audio_add (with fx). Whole film: settings (look, size, lufs, fade, background).
Vector: write inline SVG in an html layer or video_graphic - logomarks, icons, callouts and traced
paths. SVG keeps exact viewBox coordinates; M.drawPath animates strokes without raster blur. For a
trace on the real board, use board_film's tracks (the plate's measured screen box over time), not a guessed box.
Check: video_export, video_review, video_inspect. Your own parts: board_library list/get/save.

## Lenses

### product-minimal
Feels like: a premium product film. Calm, precise, expensive.
Glossary terms: negative space, centre symmetry, slow push, macro / extreme close-up, low key or high
key, product shot, hero object, turntable, soft focus, crushed blacks, dip to black, headline with
blur reveal, restraint in sound, long dwell time.
Realized with: dark or white image-plate field, motion zoom 1.0 -> 1.08 inout, one centered text layer,
cinematic or clean look, one impact on the reveal.

### launch-friendly
Feels like: a friendly tech launch. Bright, human, optimistic.
Glossary terms: high key, saturation, accent color, sticker / badge, pop reveal, slide and push
transitions, overshoot, stagger, rounded shapes, day-in-the-life, callback.
Realized with: light backgrounds, enter pop, slideleft, clean look, bright music mood.

### explainer
Feels like: clear teaching. Each step obvious.
Glossary terms: feature walkthrough, callout, highlight, UI highlight, draw-on, numbered kicker,
dwell time, cursor, click ripple, explainer arc, lower third, subtitle.
Realized with: board_film pointer + click, arrow/underline shapes with wipe, subtitle_add.

### podcast
Feels like: a conversation you sit in.
Glossary terms: dwell time, legato, lower third, quote card, audiogram, reaction shot, slow push,
subtitle, waveform.
Realized with: long holds, name lower thirds, caption layers, no music under speech.

### vlog
Feels like: personal, alive, a little messy on purpose.
Glossary terms: handheld, jump cut, speed ramp, b-roll, casual type, sticker, found-footage warmth,
vintage, day-in-the-life.
Realized with: effects shake and drift, same clip with small gaps, lowercase text.

### music-video
Feels like: the picture dances to the track.
Glossary terms: syncopation, strobe, color script, kinetic typography, glitch, RGB split, light leak,
datamosh, visualizer, lyric video, bullet time, stinger.
Realized with: video_beats, effects on chosen shots, grade changes by section, video_graphic visualizers.

### gaming-hype
Feels like: adrenaline.
Glossary terms: staccato, crash zoom, glitch, chromatic aberration, HUD, corner brackets, countdown,
neon, speed lines, screen shake on impact, riser, stinger.
Realized with: energetic look, html HUD layers, risers and impacts.

### cinematic-trailer
Feels like: a story is coming.
Glossary terms: cold open, teaser, slow motion, slow push, anamorphic, letterbox, bleach bypass,
chiaroscuro, chapter cards, smash cut, dip to black, riser, silence, title card, tag.
Realized with: cinematic look, speed < 1, fadeblack, letterbox shape layers, spaced title cards.

### social-short
Feels like: made for a phone, thumb-stopping.
Glossary terms: hook window, vertical, sound-off viewing, caption, big type, centre, loop format,
crash zoom, density.
Realized with: size vertical, subtitle_add on everything, a bold first frame.

### documentary-observational
Feels like: truth caught on the real thing.
Glossary terms: b-roll, cutaway, handheld, available light, lower third, long take, reaction shot,
natural grade, room tone, voice-over.
Realized with: board_record of real work, board_film one-take, video_voice, a restrained look.

### retro-vhs
Feels like: an old tape found in a drawer.
Glossary terms: VHS, scanlines, CRT, grain, vintage grade, chromatic aberration, halation, lifted
blacks, tracking noise, timestamp overlay.
Realized with: grade vintage, effects glitch + chroma, html scanline layer, video_text label.

### kinetic-poster
Feels like: a designed poster that moves.
Glossary terms: weight contrast, type pairing, text mask, stagger, spring, grid, negative space,
accent color, outline type, loop.
Realized with: video_text kinetic, video_graphic M.splitText + M.stagger, image_edit poster still.

### 3d-product-spin
Feels like: a rendered hero object in a studio.
Glossary terms: turntable, orbit, product shot, three-point light, rim light, specular, bokeh,
exploded view, transparent render, hero object.
Realized with: scene_edit shapes/models, lights, camera orbit, scene_render, layer text on top.

## Critique

Check VFX at normal speed and on the frame of contact. Does light, occlusion or a
particle trail follow the subject through a change of scale? Compare with the effect
off. Keep it when it makes the cause or feeling clearer. For dynamic SFX use the audio
notebook's sync points. Listen for the accent at contact and room for the tail.

Watch the action without the explanation. If the claim disappears, show the operation and
its consequence. Inspect before, contact and settle. Check the final crop with all layers on.
Motion in the background can hide a static subject. A hold can be deliberate. For board
interactions use board_film targets and real rehearsal actions. Preserve editable graphics
with video_graphic and video_edit op=source. Replace only the affected use after revision.

Run video_review, look at its contact sheet, and ask: Does the first second hook? Does every shot earn
its time? Does each key feature get its own moment? Is each effect an accent with a reason, or the
same trick on every shot? Is any frame empty or confusing? Can every word be read? Do the cuts and
the music agree? When several shots share one idea, does something carry that idea across the cut -
a held element, a repeated motion, or the same entrance/exit treatment? Does each text or graphic
arrive and leave deliberately, by a transition, an effect, or a hard cut chosen as an accent? A new
caption per shot is valid when each shot is a new idea; continuity is a choice, not a fixed structure.
Should this idea be one continuous HTML layer or separate shot-bound elements? Did a transition move
the resolved cut away from the musical moment you meant?
Is there one clear peak? Do several workshops (footage, 3D, graphics, text, sound) show in the result,
or does it look captured in one pass? Which artist's eye is missing - editor, cinematographer, motion
designer, colorist, sound designer? What is the weakest shot - push it, then review again.

## Depth floor - the video lens

Before a part enters the plan, it answers these in its own words. The floor is not a fixed
number of shots or pages: it is that no field is left empty.

- **Editing**: the shot list with in/out; the shot-length ladder (which hold is long, what
  earns it, where the burst goes); cut or transition type and length; camera move
  start->end with easing; where the flat beats land and why; act boundaries and what each
  act answers.
- **Motion graphics**: what the type or shape does that picture cannot; entry/exit,
  stagger, easing that matches the stated taste; exact px, type size, tracking, hex; layer
  or overlay; the sync point of each label.
- **Sound in the cut**: each cue (music, SFX, voice) with in/out, dB, fades, duck
  true/false, the louder target, and the picture event it locks to. Which document wins
  when the cut and the plan disagree.
- **3D inside the film**: fov, orbit, radius, height, the on-screen slice, why this beat is
  3D, what depth says that flat cannot, render cost.
- **2D image**: source, crop, resolution against the frame, grade, zoom start->end, asset
  or re-photographed.
- **Live page**: which states, which targets, cursor path, capture method, never fake the
  data.
- **Board staging**: plate order, what each holds, which version the export is built from,
  labels, grade constants, the review gate before delivery.
- **Export cost**: why this export is worth its render seconds - a draft for a check, the
  final once - against the beat it serves. An export is a measurement, not a habit.
