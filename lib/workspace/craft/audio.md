# Audio

This is a glossary, not a rulebook. The terms are what sound designers, composers, mixers, foley artists,
voice directors and mastering engineers say to each other - ingredients to draw inspiration from. Combine
lenses from different trades; any style can be invented, and you can save your own sounds, looks and
effect chains to the library (board_library op=list/get/save, kind sound). Sound carries style in the same
way picture does, and several styles can work together in one piece.

## Glossary

### sound-design
Hits, swells, textures and movement sounds that sell the picture.
- **hit / impact** - a low thump that marks a moment. -> video_sound impact; audio_add at the frame
- **riser** - a rising sweep that builds expectation. -> video_sound riser (seconds) ending on the payoff
- **whoosh** - air movement for a camera move or slide. -> video_sound whoosh at the transition time
- **swipe** - a short fast whoosh for quick cuts. -> video_sound swipe
- **tick / click** - a tiny precise sound for UI and counters. -> video_sound tick
- **chime / ping** - a bright bell tone for a success moment. -> video_sound chime
- **sub drop** - a low boom that falls. -> video_sound impact + audio_add fx {pitch:-5, lowpass:300}
- **stinger** - a short branded musical or sound sting. -> video_sound chime + fx {reverb:.4}
- **reverse swell** - a reversed hit that pulls forward. -> audio_add fx {reverse:true, reverb:.6}
- **braam / cinematic hit** - a huge boom. -> impact + fx {pitch:-7, reverb:.5}
- **texture / drone** - a long sustained low bed. -> video_music mood cinematic
- **atmos / ambience** - the background of a place. -> video_music mood ambient, low gain_db
- **designed sound** - a sound built from layers. -> several audio_add at the same time with different fx
- **layering** - stack low, mid and high parts of one hit. -> impact + tick + chime at one at
- **sweetener** - a small extra layer that adds shine. -> chime at gain_db -20 over a hit
- **UI sound** - clicks, toggles, confirmations. -> video_sound tick, chime, swipe
- **sync point** - the frame a sound is locked to. -> audio_add at = the exact time of the action
- **dynamic SFX** - mark anticipation, contact and release against the visible action. Put
  a quiet swipe before contact, a short tick on it and a pitched decay after it. Use only
  the layers the action earns. Vary gain_db, pitch and space with distance and weight.
  Compare music alone and the mix at low volume. Can you hear what changed without a cue
  on every cut? -> video_sound, video_edit op=audio_add, video_inspect

### foley
Human-made sound for the picture: steps, cloth, touch, objects. IRIS builds foley from noise and tones.
- **footstep** - one step on a surface. -> video_sound tick with fx {lowpass:1200, pitch:-6}
- **cloth / movement** - fabric rustle on a body. -> video_sound swipe, low gain_db, fx {highpass:800}
- **prop sound** - an object handled. -> tick with eq; short fade_out
- **button / key click** - a keyboard or switch. -> video_sound tick; one per press at times
- **typing** - rapid soft clicks. -> several ticks in sounds=[...] at word times
- **door / thud** - a heavy low knock. -> impact short seconds, fx {lowpass:500}
- **sync foley** - sound placed frame-exact to an action. -> audio_add at the action's time
- **room tone** - the faint sound of a silent room. -> video_music ambient at gain_db -34
- **presence** - the feeling that sound sits in the space. -> reverb .15 on foley
- **Foley pit materials** - gravel, cloth, wood, glass as sources. -> library kind sound for custom items

### synthesis-and-texture
Building sound from nothing - the synthesist's vocabulary.
- **oscillator** - a source wave: sine, saw, square, triangle. -> no direct tool; library kind sound
- **sine / sub** - pure low tone. -> video_sound impact; lowpass
- **noise (white / pink)** - hiss across frequencies. -> video_sound whoosh, riser (pink noise based)
- **filter sweep** - a moving cutoff. -> audio_update fx lowpass in steps (400 then 8000)
- **envelope (ADSR)** - attack, decay, sustain, release shape. -> fade_in = attack, fade_out = release
- **LFO / tremolo** - slow wobble of a parameter. -> fx {chorus:true}; video_music's pad swell
- **detune / chorus** - slightly offset copies for width. -> fx {chorus:true}
- **pad** - a soft sustained chord. -> video_music ambient
- **pluck / arp** - short notes in a pattern. -> video_sound tick pitched with fx {pitch:n} on a grid
- **drone** - a held low note. -> video_music cinematic
- **granular / glitch** - tiny chopped grains. -> several short audio_add clips with in/out
- **bitcrush / lo-fi** - a gritty, thin sound. -> fx {telephone:true} or {lowpass:3000, highpass:300}
- **resampling** - make a sound, change it, use again. -> audio_add fx then reuse the media
- **pitch envelope** - pitch that falls or rises. -> a riser (rise); impact (fall)
- **harmonics / overtones** - the upper parts of a tone. -> video_sound chime (stacked partials)

### music-theory-for-editors
The words a composer says so the editor can place and shift music.
- **tempo / bpm** - beats per minute. -> video_music bpm 60-160; video_beats bpm
- **beat / downbeat** - the pulse and its first count. -> video_beats beats
- **bar / measure** - a group of beats, usually four. -> video_beats bars
- **time signature** - how beats group (4/4, 3/4, 6/8). -> video_beats shows bars; 4/4 is typical
- **key / scale** - the home note and its notes. -> video_music mood: bright major, cinematic minor feel
- **major / minor** - bright or dark colors of a chord. -> mood bright vs cinematic
- **chord progression** - the chord sequence. -> a user's track; video_beats sections
- **melody / motif** - the tune or a short idea that returns. -> a user track; chime as a motif
- **harmony** - notes sounding together. -> video_music pad
- **rhythm / groove** - pattern of accents. -> mood pulse
- **syncopation** - accents between the beats. -> a hit placed off the beat with audio_add at
- **swing** - a delayed second half of a beat. -> shift hits late by 0.03-0.06 s
- **stinger / tag** - a short musical ending. -> chime then fade_out
- **cadence / resolve** - the end of a phrase; the home chord. -> end bed on a bar line with fade
- **suspension / tension** - a chord that wants to move. -> riser; cinematic drone
- **transposition** - shift key. -> fx {pitch:n} semitones
- **loop point** - where a bed repeats. -> video_music seconds long enough; music in
- **leitmotif** - a theme tied to a subject. -> the same chime each time

### structure
The shape of a piece of music; where the picture should land.
- **intro** - the opening, often sparse. -> start the bed at a quiet section (video_beats sections quiet)
- **verse** - setup, steady. -> sections quiet / build
- **build / pre-chorus** - tension rises. -> riser; sections build
- **drop** - the big release after a build. -> video_beats drops; cut the peak shot on it
- **chorus / hook** - the memorable section. -> sections full
- **breakdown** - strip away to little. -> a gap or lowpass on the bed
- **bridge** - a contrasting middle section. -> a different bed or filtered bed
- **outro** - the closing section. -> fade_out; final chime
- **tag / coda** - a final short phrase. -> impact then silence
- **phrase / 8-bar** - a four- or eight-bar unit. -> beats = shot length in beats
- **section change** - a change of texture. -> change shot or grade at the section time
- **promo window** - where to start a track so a drop lands a third in. -> video_beats promo_windows; music in
- **start offset** - where in the track the clip begins. -> video_edit music in=<seconds>
- **sting / button ending** - a hard last hit. -> impact on the last frame
- **stems** - groups of a track: drums, bass, melody. -> a bed + sounds built separately

### mixing
The mixer's words for balance, space and clarity.
- **gain / level** - how loud. -> audio_add gain_db; music gain_db
- **fader automation** - level changes over time. -> fade_in, fade_out; split clips with different gain_db
- **ducking** - lower the music under voice. -> music duck true
- **sidechain** - one sound pushes another down. -> music duck true is the sidechain of voice on music
- **EQ** - boost or cut low, mid, high. -> fx eq {low_db, mid_db, high_db} -24..24
- **high-pass** - cut the lows. -> fx highpass Hz 20..8000
- **low-pass** - cut the highs; muffled, distant. -> fx lowpass Hz 200..20000
- **compression** - reduce dynamic range; even and punchy. -> fx compress ratio 1.5..20
- **reverb** - the space around a sound. -> fx reverb 0..1
- **echo / delay** - repeats. -> fx echo {delay_ms 20..2000, decay 0..0.9}
- **stereo width** - how wide the image is. -> fx width 0..3 (1 = as is)
- **panning** - left to right position. -> fx width; centre voice and key hits
- **chorus** - a doubled, wider sound. -> fx chorus true
- **masking** - one sound hides another in the same band. -> eq mid cut on the bed; lower gain_db
- **headroom** - space below clipping. -> gain_db -6 on loud hits
- **bus / group** - sounds mixed together. -> the whole mix: settings lufs
- **dry / wet** - without or with effect. -> fx reverb .1 dry; .6 wet
- **presence / air** - upper mid and high lift. -> eq high_db +3
- **muddy / boxy / harsh** - mix problems by band. -> eq low_db -4, mid_db -3, high_db -3
- **clean-up** - remove rumble and hiss. -> fx highpass 80 on voice

### transitions-in-sound
How sounds start, stop and bridge a cut.
- **J-cut** - next sound before the next picture. -> audio_add at before the next shot start
- **L-cut** - old sound after the picture changes. -> audio_add out after the shot end, fade_out
- **crossfade** - one sound melts to another. -> two clips overlapping with fade_out / fade_in
- **hard cut in sound** - a sudden silence or change. -> audio_remove tail; no fade
- **riser into hit** - build and landing. -> video_sound riser then impact at the same time
- **reverse swell** - a pull into the next scene. -> audio_add fx {reverse:true, reverb:.6}
- **whoosh on a move** - sound for a camera move. -> video_sound whoosh at the move time
- **stinger** - a short musical sting at a turn. -> video_sound chime
- **pre-lap / bleed** - the next music starts under the old. -> music in, a fade_in before the cut
- **sound bridge** - sound that crosses a cut. -> audio_add spanning the cut
- **lowpass before the drop** - muffle then open. -> fx lowpass on the bed, removed at the drop
- **drop-out / silence before payoff** - a sudden gap. -> a gap between two music clips
- **fade in / fade out** - soft start and end. -> audio_add fade_in, fade_out; settings fade
- **click removal** - hide pops at edges. -> fade_in and fade_out 0.02 s on every clip

### voice
The human in the mix; the voice director's vocabulary.
- **voice-over (VO)** - a spoken line on the picture. -> video_voice text; video_edit voice, voice_at
- **delivery** - how a line is said: warm, urgent, dry. -> write the line so the sense carries it
- **cadence** - the rise and fall of speech. -> short sentences; commas for breath
- **pace / read speed** - words per second. -> shot length >= voice seconds + 0.5 s
- **pause / beat** - a gap before the key line. -> voice_at later in the shot
- **scratch track** - a first rough VO to cut to. -> video_voice then adjust shots
- **intimate / close-mic** - dry, near, soft. -> fx compress 3, reverb 0 or .1
- **announcer / trailer voice** - big, low, authoritative. -> fx pitch -2, eq low_db +3, reverb .25
- **telephone / radio voice** - a band-limited call or memory. -> fx telephone true
- **de-ess / presence** - control harsh S sounds and add clarity. -> eq high_db -3; mid_db +2
- **intelligibility** - every word is understood. -> duck music; music gain_db -20 to -26
- **line read / take** - one version of a line. -> video_voice again with a changed phrase
- **breath** - audible inhale as life. -> a short gap between lines
- **proximity effect** - bass boost near a mic. -> eq low_db +2 for close intimacy
- **double / ADR** - re-recorded lines replacing the original. -> replace voice media on the shot
- **voice placement** - when the voice starts after a picture change. -> voice_at 0.2-0.5

### spatial
Where sound seems to be; the sound of rooms and distance.
- **dry** - close, no room. -> fx reverb 0
- **room / hall / cathedral** - a small, mid or huge space. -> fx reverb .15, .4, .8
- **early reflections** - first bounces that give a room size. -> fx echo {delay_ms:40, decay:.3}
- **distance** - far sounds are quieter, duller, wetter. -> lowpass 3000, reverb .5, gain_db lower
- **proximity** - close sounds are bright and dry. -> highpass low, reverb 0
- **stereo field** - left-right width. -> fx width 1.5-2 for wide beds
- **mono / centre** - focused in the middle. -> fx width 0 on a key hit
- **immersive / 3D audio** - sounds around the listener. -> fx width 2-3 on ambience
- **point of view sound** - hear what the subject hears. -> lowpass + reverb for muffled POV
- **perspective cut** - the sound jumps to a new place with the picture. -> change fx between clips
- **diegetic / non-diegetic** - sound in the story world, or only for us. -> reverb on diegetic, dry on score
- **underwater / muffled** - heavy lowpass. -> fx lowpass 500-900, reverb .4

### mastering-and-loudness
Finishing the whole mix for delivery.
- **LUFS** - integrated loudness; about -14 online, -16 podcasts. -> settings lufs
- **true peak** - the highest instant; keep under -1 dBTP. -> export checks it
- **dynamic range** - loud to soft difference. -> compress on the voice; keep the bed free
- **limiter** - a hard ceiling for peaks. -> the loudness stage at export
- **clipping** - distortion from too much level. -> lower gain_db on the hit
- **normalization** - bring level to a target. -> settings lufs; export
- **headroom** - space before clipping. -> hits at gain_db -3 to -6
- **fade in/out of the whole film** - soft start and end. -> settings fade {in, out}
- **mono-compatible** - still works on one speaker. -> keep voice and bass centred; width <= 1.5
- **stems / deliverables** - separate music, effects, voice. -> keep audio items separate
- **loudness consistency** - one level across clips. -> gain_db matched; settings lufs

### genres-and-moods
Words for what the music feels like. IRIS makes four beds; the others guide the choice and the fx.
- **ambient** - slow, soft, spacious pad. -> video_music mood ambient
- **pulse / tech** - steady light beat under a pad. -> video_music mood pulse, bpm 100-120
- **cinematic** - low drones, a slow swell. -> video_music mood cinematic
- **bright / uplifting** - major pad with a light beat. -> video_music mood bright, bpm 110-125
- **lo-fi** - dusty, warm, low-passed. -> pulse + fx {lowpass:4000, chorus:true}
- **trailer / epic** - big hits and risers. -> cinematic + impact + riser
- **minimal / sparse** - few sounds, much space. -> ambient, gain_db -24, one chime
- **dark / tense** - low, dissonant. -> cinematic + fx pitch -3
- **playful / quirky** - light, bouncy. -> bright, bpm 125-135, tick accents
- **electronic / synthwave** - saw pads, steady kick. -> pulse bpm 100-120 + chorus + width 1.5
- **corporate** - clean, mid-tempo, positive. -> bright, bpm 100-110
- **acoustic / folk** - warm, natural. -> the user's track; eq mid +2
- **hip hop / trap** - slow, heavy kick, space. -> user track; video_beats for bars
- **lofi / vintage radio** - narrow band. -> fx telephone true on a bed, low gain_db

## Toolbox
Beds: video_music (mood, bpm, seconds), video_import of a user track, video_edit op=music (music, gain_db,
duck, in, fx). Hits: video_sound (whoosh, riser, impact, tick, chime, swipe), video_edit audio_add (src,
at, in, out, gain_db, fade_in, fade_out, fx). Voice: video_voice + shot voice / voice_at. Map: video_beats
(bpm, beats, bars, sections, drops, promo_windows). Mix: settings lufs, fade. Effects on any sound
(audio_add / audio_update / op=music fx): reverb 0..1, echo {delay_ms, decay}, eq {low_db, mid_db,
high_db}, highpass / lowpass Hz, compress (ratio), pitch (semitones, length kept), telephone, chorus,
reverse, width. Examples: a voice with compress 3 + reverb .2 sits forward; a reversed whoosh with
reverb .6 sucks into a reveal; a lowpass on the bed before the drop, removed at the drop.

## Lenses

### voice-forward
Feels like: a person talking to you.
Glossary terms: intimate close-mic, intelligibility, ducking, dry, presence, de-ess, cadence, pause, scratch
track, room tone, clean-up.
Realized with: voice loud and dry, music at gain_db -24 or none, fades on every clip.

### cinematic-bed
Feels like: weight and anticipation.
Glossary terms: drone, texture, riser, impact, braam, reverse swell, sub drop, drop-out, silence before the
payoff, tension, hall reverb, wide stereo.
Realized with: cinematic mood, riser ending on the reveal, impact, fade to silence before the last title.

### beat-driven
Feels like: energy you can dance to.
Glossary terms: tempo, downbeat, drop, build, groove, syncopation, sidechain, swipe, stinger, section change.
Realized with: pulse or the user's track at a drop window, cuts and hits on bars, swipes on transitions.

### calm-ambient
Feels like: focus and polish.
Glossary terms: pad, atmos, room tone, long crossfade, sparse, chime, soft attack, low-pass, wide stereo.
Realized with: ambient mood low, one chime on the key moment, 1-2 s fades.

### trailer-braam
Feels like: a big film is about to open.
Glossary terms: braam, riser, sub drop, stinger, silence, build, hall reverb, low-pass before the drop,
announcer voice, pitch down.
Realized with: cinematic bed, riser then impact fx {pitch:-5, reverb:.5}, one line of low voice.

### lo-fi-warmth
Feels like: a warm room, an old radio, a quiet street.
Glossary terms: lo-fi, telephone band, chorus, vintage, room tone, soft attack, dusty, low-pass.
Realized with: pulse bed fx {lowpass:4000, chorus:true}, telephone voice for a memory.

### product-ui
Feels like: crisp interface sounds and a clean voice.
Glossary terms: UI sound, tick, chime, swipe, sweetener, sync point, dry, close-mic, minimal.
Realized with: ticks and chimes on actions, whoosh on slides, ambient bed low, dry voice.

## Critique
Listen through, eyes closed. Can every word be understood? Does anything click at a start or stop? Do
the hits match the picture, and is each one an accent rather than a habit? Is there one moment of real
contrast? Does the sound have a space (dry, room, hall) that fits the scene? Does it end on a resolve?
Is the loudness near the target? Which artist is missing - sound designer, composer, mixer, foley,
voice director?

## Depth floor - the audio lens

Before a sound enters the plan:

- **Intent**: the emotion and the energy curve (calm, build, drop, release), and where
  silence matters more than a sound.
- **Timing**: each cue's in and out, the picture event it locks to, and the beat or bar it
  lands on. A riser starts before its impact; a whoosh covers the cut.
- **Parameter**: dB per cue, the master target (LUFS), fades, duck amount and threshold,
  EQ and compression, the reverb space.
- **Relationship**: what sits under what - voice over music, music over foley - and what
  the viewer looks at while it plays.
- **Check**: video_inspect loudness and clipping, the drop visible on the picture, the
  voice line clear against the bed.
- **Failure mode**: wallpaper music, a buried voice, a drop with no picture change, an
  accent on every beat.
- **Dependency**: the beat map and the voice lines exist before the mix.
