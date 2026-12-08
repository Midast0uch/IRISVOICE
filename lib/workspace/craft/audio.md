# Audio

Seeds, not rules. Sound is felt before it is noticed: each dimension below is something a
listener feels, with the levers that shape it. Follow your ear past the lenses whenever a
choice serves the feeling you want.

## Grammar

### intent
What the listener should feel, moment by moment.
- Sound tells the body what to feel before the eyes decide: tension, calm, joy, weight.
  Levers: choose the music mood first (video_music ambient, pulse, cinematic, bright) or
  the user's track; pick the section of the track that carries that feeling
  (video_beats sections: quiet / build / full).
- Every piece has an emotional curve: where it rises, where it rests, where it peaks.
  Levers: start the bed at a promo window (music in=); place the peak shot on a drop.
- Less is more: one strong sound beats three competing ones.
  Levers: remove an audio clip (audio_remove) before adding another.

### voice
The human in the mix.
- Intelligibility comes first: every word must be understood without effort.
  Levers: video_voice lines; music duck under voice; keep music low (gain_db -20 to -26)
  when voice plays.
- Pace and breath: short sentences, small gaps between lines, a pause before the key line.
  Levers: voice_at on each shot; shot length >= voice seconds + 0.5 s.
- Placement in time: the voice starts slightly after the picture changes (0.2-0.5 s).
  Levers: voice_at 0.35 default; shift it for emphasis.

### music
The pulse and the mood.
- Tempo sets energy: 70-90 bpm calm, 100-120 confident, 125-140 energetic.
  Levers: video_music bpm (pulse, bright); video_beats bpm for a user track.
- Structure guides the edit: cut on bars, change scenes on sections, peak on drops.
  Levers: video_beats bars, sections, drops, promo_windows; shots in beats.
- Endings matter: end on a resolve (the last bar, a hit, or a tail), never a cut-off.
  Levers: settings fade out; a final impact or chime on the end card; the bed's out point
  on a bar.

### sound-design
Hits, swells and textures that sell the picture.
- A hit marks a moment: the reveal, the logo, the change of scene.
  Levers: video_sound impact, chime, tick; audio_add at the exact frame.
- A riser builds expectation; the payoff must land right after it ends.
  Levers: video_sound riser (seconds) ending at the drop or the reveal.
- Movement has a sound: whooshes on camera moves and slides, swipes on fast cuts.
  Levers: video_sound whoosh, swipe at transition times; looks add cut sounds.
- Restraint: if every cut has a sound, none matters.
  Levers: hits on the 2-4 most important moments only.

### space
Where the sound seems to be.
- Dry = close and intimate; reverberant = big, distant, dreamy; one space per scene.
  Levers: not yet in the tools (the audio plate effect chain: reverb). Today: choose
  beds that carry space (cinematic, ambient) and keep voice dry.
- Width: wide stereo feels immersive, centered feels direct.
  Levers: not yet in the tools (stereo width). Voice and key hits stay centered.

### tone
The color of sound.
- Low end = weight and power; mids = presence; highs = air and detail.
  Levers: not yet in the tools (EQ). Today: choose moods by tone (cinematic = low weight,
  bright = air).
- Make room: music that fights a voice in the mids should step back.
  Levers: duck, lower gain_db; choose sparser beds under speech.

### dynamics
Loud and soft, and the space between.
- Contrast creates impact: a quiet moment before a hit makes it land.
  Levers: a gap in the bed (two music clips with a pause), fade_out before a hit.
- Steady loudness for voice, freedom for music.
  Levers: settings lufs -14 for online video; export checks loudness.
- Compression glues and tames peaks.
  Levers: not yet in the tools (compression); loudness normalization at export handles
  the whole mix today.

### pitch-and-time
Bending sound for effect.
- Pitch up = light, playful; pitch down = heavy, dramatic; a falling pitch = power down.
  Levers: not yet in the tools (pitch shift).
- Slowing a sound stretches tension; reversing it creates a pull into the next moment.
  Levers: not yet in the tools (audio speed/reverse on clips); a riser does the pull today.

### edges-and-transitions
How sounds start, stop and meet.
- Every sound needs an entrance and an exit: fades remove clicks and soften joins.
  Levers: audio_add fade_in, fade_out; settings fade for the whole film.
- Crossfades join beds smoothly; hard cuts in sound are a deliberate effect.
  Levers: two beds overlapping with fade_out/fade_in.
- Sound can lead picture: let the next scene's sound start a moment early (J-cut).
  Levers: audio_add at slightly before the next shot's start.

## Toolbox
Beds: video_music (mood, bpm, seconds), video_import of a user track, op=music (gain_db,
duck, in). Hits: video_sound (whoosh, riser, impact, tick, chime, swipe), audio_add (at,
in, out, gain_db, fade_in, fade_out). Voice: video_voice + shot voice/voice_at. Map:
video_beats (bpm, beats, bars, sections, drops, promo_windows). Mix: settings lufs, fade.
Effects on any sound (audio_add / audio_update fx, op=music fx): reverb 0..1, echo
{delay_ms, decay}, eq {low_db, mid_db, high_db}, highpass / lowpass Hz, compress (ratio),
pitch (semitones, length kept), telephone, chorus, reverse, width. Examples: a voice line
with compress 3 + a little reverb .2 sits forward; a reversed whoosh (reverse + reverb .6)
sucks into a reveal; a telephone voice reads as a call or a memory; lowpass on the bed
before the drop, removed at the drop, is the oldest trick that still works.

## Lenses

### voice-forward
Feels like: a person talking to you.
Pushes: voice (clarity, pace), dynamics (steady), restraint in sound design.
Levers: voice loud and dry; music -24 dB or none; fades on every clip; no hits under speech.
Branch off: interview, narration-led promo, audiogram.

### cinematic-bed
Feels like: weight and anticipation.
Pushes: intent (tension curve), sound design (riser -> impact), dynamics (silence before
the reveal).
Levers: cinematic mood; riser ending on the reveal; impact; fade to silence before the
last title.
Branch off: trailer, dramatic intro, product reveal.

### beat-driven
Feels like: energy you can dance to.
Pushes: music (tempo, structure), sound design (swipes on cuts).
Levers: pulse or the user's track at a drop window; cuts and hits on bars; swipes on
transitions; peak on the drop.
Branch off: music video, gaming hype, sports.

### calm-ambient
Feels like: focus and polish.
Pushes: intent (calm), edges (long fades), restraint.
Levers: ambient mood low; one chime on the key moment; 1-2 s fades.
Branch off: product-minimal, meditation, tutorial background.

## Critique
Listen through, eyes closed: Can every word be understood? Does anything click at a start
or stop? Do the hits match the picture? Is there one moment of real contrast? Does it end
on a resolve? Is the loudness near the target?
