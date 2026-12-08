# Video

Seeds, not rules. Each dimension below is a way of seeing the edit; each principle comes
with the levers that realize it. Lenses are styles built from the same dimensions - take
one, blend two, invert one, or leave them all when the work asks for something new. Every
choice should have a reason you could say out loud.

## Grammar

### story
What the viewer should feel and know, in what order.
- Promise -> proof -> peak -> resolve. Even 20 s has a shape: a hook that promises, shots
  that prove, one peak, a clear ending (the name, the call to act).
  Levers: order shots with video_edit move; mark the peak on a drop (video_beats drops);
  end on a video_card end or a held hero shot with the final text layer.
- One idea per shot. If a shot carries two ideas, split it; if two shots carry one, merge.
  Levers: blade by adding the same clip twice with different in/out; remove the weaker.
- Show, then say. The picture proves; the words name. Text never repeats what is seen.
  Levers: text layers that add the benefit ("ships in minutes"), not the label ("code").
- Specific beats generic. A real task done on screen beats a list of features.
- Show each key feature on its own: step inside its plate, let it act (type, run, render,
  answer), name it with one callout - then the next. A montage of everything at once shows
  nothing; a sequence of features, each with its moment, sells the product.
  Levers: board_film inside/frame per plate (one take per feature); a text or shape layer
  naming the feature; the blueprint's features list (one part or shot per feature).
  Levers: board_record while building a real thing; board_film inside a real plate.
- Contrast creates meaning: before/after, chaos/calm, many/one.
  Levers: two shots back to back with opposite looks (color, speed, framing); a split
  composition with shape layers or two overlay clips side by side.

### time-and-rhythm
How long each moment lives, and the pulse under the cut.
- Cut length follows information: a dense frame needs time, a simple one can flash.
  Levers: shot out/in; speed < 1 to stretch a detail, > 1 to compress a process.
- Rhythm is music: a steady pulse (every 2 or 4 beats) feels confident; acceleration
  builds; one long hold after fast cuts lands weight.
  Levers: beats = shot length in beats (needs op=music first); vary 2-4-8 beats.
- Cut on action or on the beat, rarely on nothing - but not on EVERY beat: a hero shot that
  holds across the beat, or a cut against it in a calm part, is what makes the beat cuts hit.
  Levers: video_beats beats/bars; shots whose in-point starts mid-motion; beats 4-8 on a hold.
- Accents, not wallpaper: an effect is a word in the sentence. Shake, flash, glitch or punch
  on the two to four biggest moments (the hook, the drop, the reveal, the end card) reads as
  energy; the same effect on every beat numbs the eye and reads as a template.
  Levers: effects on a few chosen shots only; most shots carry motion, not effects.
- Breath: give the viewer one still moment before the peak.
  Levers: a 2-bar hold with drift; a fade to black of 0.3-0.5 s; music that dips (gain).
- Time remapping tells the eye what matters: slow-motion = importance; time-lapse = scale.
  Levers: speed (0.1-8), reverse for a playful rewind, speed ramps by splitting one clip
  into shots of different speed.

### framing-and-composition
Where things sit in the frame.
- One focal point per frame; everything else supports or gets out of the way.
  Levers: motion to zoom on the subject (from/to x, y, zoom); blur effect on background
  layers; vignette in color.
- Rule of thirds for life, center for authority and symmetry.
  Levers: layer x/y at .33/.66 vs .5; motion centers (x, y) placed on thirds.
- Scale tells importance: wide = context, close = detail, extreme close = emotion.
  Levers: board_film zoom (0.3 wide ... 1.4 close), fill on one plate, inside for detail;
  zoom 1.0 -> 2.5 punch-ins on stills.
- Depth: foreground, subject, background make a flat screen feel like a place.
  Levers: an overlay layer slightly blurred in front; a gradient image-plate background
  behind a cut-out; shadow and glow effects on layers.
- Negative space is a choice: room for text, room for the eye to rest.
  Levers: frame the subject off-center and put the headline layer in the empty side.

### camera-and-motion
How the frame moves and what that means.
- Push in = importance, attention. Pull out = reveal, context. Pan = journey, connection.
  Levers: motion from/to zoom and x/y with ease inout; board_film zoom/region/frame moves
  with pace (0.03 slow and cinematic ... 0.4 snappy).
- Motion has weight: ease in and out like a real camera; linear only for mechanical feel.
  Levers: motion ease (linear, in, out, inout); keys with "back" for a springy overshoot.
- Move with purpose and match energy: slow in calm parts, fast in the build.
  Levers: pace per take; effects shake for presence, drift for a quiet float.
- Motivated movement: follow something (the pointer, the light, a new plate appearing).
  Levers: board_film pointer + click; xur moves IRIS's light; board_record catches plates
  arriving while you build.
- Parallax sells depth: layers moving at different speeds.
  Levers: keys x on a foreground layer moving faster than the background motion.

### light-and-color
The mood before anyone reads a word.
- A look unifies: one grade across shots makes many sources feel like one film.
  Levers: settings look (tech, energetic, cinematic, clean) or color.grade per shot
  (teal_orange, warm, cool, mono, vintage, punch, film, neon, soft).
- Color carries meaning: warm = human, cool = tech/calm, saturated = energy, mono = serious.
  Levers: color temperature, saturation, grade; hue effect on layers.
- Contrast directs the eye: the brightest point is looked at first.
  Levers: color brightness/contrast; vignette; a glow effect on the focal layer.
- One accent color, used for the one thing that matters (the button, the headline word).
  Levers: text style color/accent; shape layer stroke; image plate accents.
- Texture adds craft: a little grain, a soft glow, chromatic edges for tech energy.
  Levers: color grain, effects chroma, glow on layers, look film.

### type-and-text
Words as performers.
- Hierarchy: kicker (tiny label) -> headline (few words, big) -> sub (one line).
  Levers: text layer kicker / text / sub; style size, weight.
- Text moves with intent: it enters when the idea starts and leaves before the cut.
  Levers: layer enter/exit (rise, drop, slide, scale, blur, pop, wipe), length, on a shot.
- Kinetic type turns words into rhythm: word by word on the beat.
  Levers: video_text style kinetic or typewriter; several text layers at beat times.
- Legibility always: contrast panel, shadow, enough time (about 3 words per second).
  Levers: style bg + radius + pad; effects shadow; length >= words/3 s.
- Type is a brand: one family, consistent sizes and positions across the film.
  Levers: reuse the same style object; layer_duplicate for consistency.

### graphics-and-elements
Designed parts that make it feel made, not captured.
- Callouts point at what matters: arrows, circles, underlines that draw themselves.
  Levers: shape layers (arrow, circle, underline, rect) with enter wipe; keys to follow.
- Frames and panels organize: glass cards, outlined boxes, split screens.
  Levers: shape rect with fill at low opacity and radius; two overlay clips side by side.
- Custom motion graphics add a signature: counters, charts, particles, logo builds.
  Levers: video_graphic (any HTML/CSS/JS, transparent), video_text counter.
- Designed stills become shots: posters, title frames, UI mockups.
  Levers: image_edit + image_export, then add the render as a still shot with motion.
- Blend modes merge graphics into footage: light leaks (screen), shadows (multiply).
  Levers: layer blend screen/add/multiply/overlay; a gradient image-plate layer.

### transitions-and-continuity
How one shot hands over to the next.
- The cut is the default; a transition must mean something.
  Levers: transition cut; then reserve fades and slides for turns in the story.
- Match cuts connect: shape to shape, motion to motion, color to color.
  Levers: end one shot on a zoom the next shot continues; same color grade across.
- Transitions carry energy: slides and wipes push forward, fades rest, zoom-in dives in.
  Levers: transition kind (smoothleft, slideleft, wipeleft, circleopen, zoomin, fadeblack,
  dissolve, pixelize, hblur ...), dur 0.2-0.8.
- Sound bridges join: let a hit or a whoosh cross the cut.
  Levers: video_sound at the transition time; looks add cut sounds.

### sound-and-music
Half of the picture.
- Music sets pace and emotion; choose it before the cut, then cut to it.
  Levers: video_music mood/bpm or the user's track; video_beats promo_windows for where
  to start; op=music in= to start there.
- Hits sell moments: an impact on the reveal, a riser into the peak, whooshes on moves.
  Levers: video_sound (impact, riser, whoosh, swipe, tick, chime) + audio_add at.
- Silence is a sound: drop the music for a beat before the payoff.
  Levers: two music clips with a gap (audio_add with in/out), or a fade (fade_out/in).
- Voice leads when present; everything ducks under it.
  Levers: video_voice per shot (voice, voice_at); music duck.
- Loudness finishes it: around -14 LUFS online, no clipping.
  Levers: settings lufs; export checks it.

### platform-and-length
Where it will be watched decides its shape.
- A promo is 30-60 s; a social short 10-30 s; a trailer 45-120 s; a tutorial as long as it
  needs and no longer. The music never sets the length.
  Levers: video_review purpose; cut to the strongest beats first.
- Vertical for phones, square for feeds, landscape for screens.
  Levers: create size (vertical, square, landscape, 4k); board_film size.
- Sound-off viewing: captions or text carry the story without audio.
  Levers: subtitle_add; text layers for every key line.
- The first second is the thumbnail; the last frame is the memory.
  Levers: a strong first shot with motion and text; a designed end card.

### finish-and-polish
What separates made from crafted.
- Consistency: the same margins, type, colors and motion language everywhere.
- Details: a soft vignette, grain, a slight glow, matched shadows, aligned elements.
- Review with fresh eyes: watch the contact sheet; fix the weakest shot first.
  Levers: video_export draft, video_review (with vision), video_inspect frames; push, then
  review again.

## Toolbox
Footage: board_film, board_record, board_view, video_import. Shots: video_edit add/update
(motion, speed, reverse, color, effects, beats, transition). Layers: layer_add (text,
image, shape, html; keys, enter/exit, effects, blend). Parts from other plates:
image_edit/image_export, video_graphic, video_text, video_card, the 3D plate when present.
Sound: video_music, video_sound, video_voice, video_beats, audio_add. Whole film: settings
(look, size, lufs, fade, background). Check: video_export, video_review, video_inspect.

## Lenses

### product-minimal
Feels like: a premium product film (Apple-like). Calm, precise, expensive.
Pushes: framing (one object, lots of space), camera (slow, weighted moves), light (deep
blacks or pure white), type (few words, perfect spacing), sound (restraint).
Levers: dark or white field (image-plate gradient backgrounds); macro detail (zoom 1.6-2.5
on stills, fill/inside on the board); slow push 1.0 -> 1.08 inout over 3-4 s; one centered
headline per shot, blur enter; cuts or fadeblack only; cinematic or clean look; calm
music, one impact on the reveal.
Branch off: hero-object turntable (3D plate), silent open then music drop, "one feature,
one shot" series.

### launch-friendly
Feels like: a friendly tech launch (Google-like). Bright, human, optimistic.
Pushes: color (bright accents), graphics (rounded playful shapes), rhythm (lively but
clear), story (people and use).
Levers: light backgrounds, colorful accent shapes popping in (enter pop); slides for
transitions; 2-3 s shots; clean look; bright music; hands or people when available.
Branch off: "a day with" story, before/after, sticker-style callouts.

### explainer
Feels like: clear teaching. Each step obvious.
Pushes: story (one step per shot), graphics (callouts that point), type (numbered kickers),
time (holds long enough to follow).
Levers: board_film with pointer + click; arrow and underline shapes with wipe; kickers
"1 / 3"; subtitles; calm music low; voice-over if available.
Branch off: tutorial (every click visible), FAQ cuts, side-by-side comparison.

### podcast
Feels like: a conversation you sit in.
Pushes: time (long shots), type (names, quotes), sound (voice first).
Levers: long holds with gentle zoom changes instead of cuts; lower thirds with names;
subtitles for every line; quote cards (big text layers); audio plate waveform shots; no
music under speech.
Branch off: audiogram (one still, animated waveform graphic, captions), highlight clips.

### vlog
Feels like: personal, alive, a little messy on purpose.
Pushes: camera (handheld), rhythm (jump cuts), graphics (casual stickers).
Levers: shake and drift effects; jump cuts (same clip, small gaps); speed ramps; casual
lowercase text, rotated shape stickers; music with a beat.
Branch off: day-in-the-life, behind the scenes (board_record of IRIS working).

### music-video
Feels like: the picture dances to the track.
Pushes: rhythm (everything on the grid), light (color shifts by section), graphics (type as
rhythm).
Levers: video_beats first; beats lengths; punch, flash, glitch on beats; grade changes
between sections; kinetic words on beats; motion speed matched to energy.
Branch off: lyric video, visualizer (video_graphic driven by beat times).

### gaming-hype
Feels like: adrenaline.
Pushes: rhythm (fast), effects (glitch, chroma, punch), graphics (HUD), sound (impacts).
Levers: energetic look; 0.5-1 s cuts; HUD html layers (mono type, corner brackets, live
counters); risers and impacts; countdown text.
Branch off: highlight reel, patch-notes trailer.

### cinematic-trailer
Feels like: a story is coming.
Pushes: story (mystery then reveal), time (slow motion, held breaths), light (film look),
sound (risers and silence).
Levers: cinematic look; letterbox bars (shape layers); speed < 1; fadeblack between
chapters; riser into impact; spaced title cards; the final title on the last hit, then
silence.
Branch off: teaser, three-chapter anthology.

### social-short
Feels like: made for a phone, thumb-stopping.
Pushes: platform (vertical, sound off), story (hook in 1 s), type (big, captioned).
Levers: size vertical; a bold first frame with text; subtitles on everything; centered
subjects; fast pace; 15-30 s.
Branch off: loop (end matches start), trend formats.

## Critique
Run video_review, look at its contact sheet, and ask: Does the first second hook? Does
every shot earn its time? Does each key feature get its own moment on screen? Is every
effect an accent with a reason - or is the same effect on every beat? Is any frame empty or confusing? Can every word be read? Do the
cuts land with the music? Is there one clear peak? Does it look made from several
workshops (footage, designed parts, graphics, sound) - or captured in one pass? What is
the weakest shot - push it, then review again.
