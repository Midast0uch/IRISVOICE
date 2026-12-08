# Scene (3D) - the craft notebook

Seeds, not rules: a starting point for a 3D artist's eye. The scene plate (scene_edit,
scene_render, scene_export) is a small film set - props, materials, light, a camera, motion,
characters on rigs. Use it to make a hero shot of an idea, a diorama of a product, a logo
that turns in light, an abstract loop behind type, a character that points at the feature.
Blend the lenses, invert them, or leave them when the piece asks.

## Grammar

### form-and-silhouette
What the eye reads first: the outline against the background.
- A strong silhouette reads in one second, even small. Test it dark on light.
  Levers: scene_render still_at with background "#ffffff" and emissive 0; a few big shapes
  (box, torusknot, capsule) before details; fit on an imported model.
- Contrast of scale tells the story: one big hero, a few mid forms, many small accents.
  Levers: size per object; parent small parts to the hero so they move with it.
- Bevel the hard edge: perfect edges look fake, slightly soft ones catch light.
  Levers: capsule and sphere for soft forms; roughness 0.3-0.6; a rim light on the edge.

### light
Light is the mood; three lights make almost any object read.
- Key, fill, rim: a strong key from above-side, a soft fill, a rim from behind for the edge.
  Levers: lights directional (key, shadow true), hemisphere (fill, ground_color),
  point or spot behind (rim, intensity 2-4).
- Shadows ground an object; without them it floats.
  Levers: ground {color, shadow: true}; key shadow true; a low key angle for long shadows.
- Color temperature: warm key + cool fill reads as cinematic; one colored light reads as
  brand.
  Levers: light color (#ffd9b0 warm, #b0c8ff cool); an emissive accent on the hero.

### material
What it is made of, told by how it holds light.
- Metal reflects, plastic diffuses, glass lets through: pick one per object, on purpose.
  Levers: metalness 0.9 + roughness 0.2 (metal), metalness 0 + roughness 0.5 (plastic),
  opacity 0.3 + roughness 0.05 (glass-like), emissive for screens and neon.
- A limited palette across materials reads as designed; every object a new color reads as
  noise.
  Levers: two or three colors from the blueprint's design system (hex), one accent.
- Texture tells scale and touch: a pattern or a screen image on a panel.
  Levers: an image panel (shape image, src from the image plate or a board_view still);
  text panels for labels in the scene.

### camera-and-lens
Where we stand and how much we see.
- A long lens (fov 18-28) flattens and feels premium; a wide lens (fov 55-75) is dramatic and
  close.
  Levers: camera fov; camera keys fov for a slow zoom.
- Move with purpose: orbit to show all sides, push in for importance, crane up to reveal.
  Levers: camera orbit {turns 0.25-1, radius, height}; camera keys position / target.
- Frame with rules: thirds, leading lines, the hero off-center with room to look into.
  Levers: camera target off the hero by a little; text panels on a third.

### composition-and-space
Depth sells 3D: foreground, hero, background.
- Layer the depth: a soft foreground shape, the hero, a background plane or fog.
  Levers: objects at different z; fog {near, far}; background color close to the fog.
- Negative space lets the hero breathe; clutter kills the read.
  Levers: fewer objects; one ground; a plain background or transparent for a video layer.
- Scale cues: a known object (a cube of 1, a character) tells how big things are.
  Levers: a capsule figure or a rig beside the product; fit on imported models.

### motion-and-timing
3D motion is animation: weight, easing, anticipation.
- Ease every move; linear only for machines.
  Levers: keys with ease inout (default) or linear; spin for a turntable.
- Overlap and follow-through: secondary parts move a beat after the primary.
  Levers: parented parts with their own keys offset in time; float on small parts.
- Hold the pose: motion reads best when it stops to show the result.
  Levers: a key that repeats the last value for 0.5-1 s; still_at on the held pose.

### character-and-pose
A figure that acts sells an idea faster than a label.
- A pose has a line of action: the whole body points one way.
  Levers: a rig (bones, base) posed by angles keys; ik target on the thing it points at.
- Gesture over detail: a capsule figure that points, waves or reaches beats a detailed one
  that stands.
  Levers: shape character (height, build, hair, colors, clip idle / walk / run / wave /
  point / talk / cheer / sit, anim_speed) turned with rotation keys toward the feature; rig
  ik target keys; an imported character (glb / fbx) with its own clip and anim_speed.
- Any creature acts: a dog that wags, a bird that flies past, a serpent that circles, an
  octopus that juggles - not every character is a person.
  Levers: shape creature rig humanoid / quadruped / bird / serpent / tentacle / custom (your
  own bones and clips_def); skin {color, texture fur / scales / skin}; clothes; expression and
  face_keys (smile, open, blink, brows); clips layered with masks (walk on the lower body,
  wave on the upper) and blend_keys; retarget a Mixamo clip onto the rig. The skin is one
  smooth surface per limb by default; face_scale 1.5-2 keeps the face readable in a wide or
  full-body shot (a face nobody can read is not acting).
- Eyeline: what the figure looks at, the viewer looks at.
  Levers: the head (top bone) and the ik target aimed at the hero; camera target the same.

### output-and-use
Where the render goes decides how it is made.
- For a video layer: transparent background, no ground, the hero centred, 2-6 s.
  Levers: scene_render transparent; then video_edit layer_add type clip.
- For a shot: a background, a ground, a camera move with a start and an end pose.
  Levers: scene_render (mp4) -> video_edit add.
- For another app: export.
  Levers: scene_export glb (Blender, game engines), usdz (AR), stl (print), obj / ply.

## Toolbox
scene_edit: create (size, seconds, background, objects), add (objects, lights, rigs),
update {id, set}, remove, camera {fov, position, target, orbit, keys}, settings (seconds,
background, fog, ground, size). Objects: box, sphere, cylinder, cone, torus, torusknot, plane,
capsule, ring, icosahedron, dodecahedron, octahedron, text, image, model (glb, gltf, fbx, obj,
stl, ply, dae, usdz, 3mf; fit, clip, anim_speed). Materials: color, metalness, roughness,
emissive, emissive_intensity, opacity, wireframe, flat. Motion: keys (position, rotation,
scale, opacity), spin, float, ease. Rigs: bones, base, thickness, color, angles keys, ik
target (fixed or keys). scene_render: seconds, still_at, transparent. scene_export: glb, gltf,
obj, stl, ply, usdz.

## Lenses

### product-hero
Feels like: a premium launch shot - one object, perfect light, slow turn.
Pushes: light, material, camera-and-lens.
Levers: one hero (or an imported model, fit 2); key + rim + soft fill; metal or glossy
plastic; fov 24; orbit 0.25-0.5 turn over 4-6 s; dark gradient background; one emissive accent.
Branch off: a split-second reveal from black; the hero exploding into its parts (keys).

### isometric-diorama
Feels like: a tiny world on a table - playful, clear, a whole system at a glance.
Pushes: composition-and-space, form-and-silhouette.
Levers: camera position at equal x/y/z with fov 20; boxes and capsules as buildings and
people; a ground with soft shadow; pastel palette; small float on moving parts.
Branch off: the board itself as a diorama - each plate a building, IRIS's light moving
between them.

### abstract-loop
Feels like: motion design behind a headline - shapes that breathe in time.
Pushes: motion-and-timing, material.
Levers: torus, rings and icosahedrons; spin and float; emissive neon on dark; fog; seconds
equal to a bar of the music; transparent for a layer.
Branch off: shapes that land on the beat (keys at beat times); wireframe for a technical feel.

### clay-and-toy
Feels like: soft, friendly, handmade - an explainer for anyone.
Pushes: material, character-and-pose.
Levers: roughness 0.8, metalness 0; rounded shapes (capsule, sphere); warm key; a rig figure
that points; bright simple palette.
Branch off: a character that walks across the board's features one by one.

### cinematic
Feels like: a film still - moody light, depth, a slow camera.
Pushes: light, camera-and-lens, composition-and-space.
Levers: one strong key with long shadows; fog; fov 30 push-in; warm/cool contrast; dark
ground; the hero lit from the side.
Branch off: a crane reveal from a detail to the whole set.

### glass-and-neon
Feels like: tech, future, night.
Pushes: material, light.
Levers: opacity 0.3 glass shapes; emissive edges in the accent color; dark background;
point lights in the accent color; slow spin.
Branch off: the IRIS orb as a glowing core with panels orbiting it.

## Critique
Render a still and ask: Does the silhouette read in one second? Is there a key, a fill and
a rim - and a shadow that grounds it? Do the materials say what things are made of, in two
or three colors? Is the camera standing somewhere on purpose, with the hero framed on a
third and room to breathe? Does the motion ease, overlap and hold? If a figure is in it,
does its pose point at the idea? Will it be used as a layer (transparent) or a shot
(background, ground)? Push the weakest, render again.
