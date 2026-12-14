# Image

Terms are ingredients, not rules. Each one is a word some artist uses; draw inspiration from it,
or ignore it. Lenses combine, and so do glossary terms: invent styles nobody has named. Text,
2D images, 3D renders (scene_render stills) and elements each carry style and can combine in one
design. Save a reusable look, text style, effect or layout to the library (board_library op=save).

## Glossary

### photorealism
For a photographic brief, choose viewpoint, scale cues and light direction before
fine texture. For a landscape study try board_add kind=code library_id=alpine-lake.
Adapt its code with board_update, then image_edit from_code at 1440x900.

- **Atmospheric perspective** reduces contrast with distance -> blend each
  depth slice toward the sky color in iris.paint.
- **Relief shading** reveals form -> derive slope, shadow and snow cover from
  the same elevation samples. Use scene_edit geometry for a moving camera.
- **Scale cues** suggest distance -> vary conifer spacing and apparent height
  with iris.noise. Check for repeated silhouettes at native resolution.
- **Specular reflection** follows viewing angle -> reflect each depth slice
  about its waterline before adding ripples. Flipping a finished silhouette
  around a single shoreline produces vertical seams.
- **Contact shadows** anchor objects -> darken the bank at the waterline.
  After a source change use image_edit rebuild so the reflection follows the
  edit. Inspect image_export at 1:1 for clipped peaks and detached banks.

### code-to-layers
Choose code for repeatable detail, physical light or animation. Plan each output for its next plate.
Create iris.layer canvases back to front, even when painting them later.
For touching edges see masks-and-blend-modes. Rebuild preserves the current stack.
Choose a technique by the boundary you need. In board_library, ember-fox clips
paper markings to a shared Path2D, amber-glass isolates the label and clips
glints to the glass, and night-transit reserves the moving train below fixed
wires on an integer grid. Each uses board_add kind=code with library_id.
For new subjects adapt the method or write fresh code. To verify an edit,
compare source_pixels and export_pixels, then inspect the changed region.
For editable studies, board_library op=get id=stratified-coast demonstrates displacement.
Use drifting-medusae for fine translucent edges and motion. Call the item's tool with
its params, then use the code address with image_edit. Adapt the technique to the brief.

- **Procedural modeling** uses parameters to repeat forms -> Three.js geometry on a code plate.
- **Render pass** isolates a visual contribution -> one iris.layer canvas per pass.
- **Procedural painting** uses a repeatable field to control value, pigment or opacity.
  Keep the seed fixed while revising one property. Use precise paths for silhouettes,
  letterforms and marks. Reserve noise for structure that benefits from variation.

       const noise = iris.noise(17)
       const field = (u,v) => noise(6*u,6*v,5)
       window.render = t => {
         iris.paint('Height',(u,v) => {
           const z = 255*field(u,v)
           return [z,z,z]
         })
         iris.paint('Pigment',(u,v) => {
           const a=field(u,v)
           return [36+145*a,52+83*a,79+31*a]
         })
       }

  Coordinates u,v run from the top left to bottom right. Optional third and fourth
  arguments are integer pixel x,y. Return RGB or RGBA bytes. The callback replaces
  the layer and returns its 2D context for paths and highlights. Noise returns 0 to 1
  with 1 to 10 octaves. Start small, then inspect at final size. Cache static passes
  outside render for motion. Set `iris.layer('Height').hidden=true` to retain the
  height data while excluding it from the first composite and motion footage.
  A rebuild preserves the designer's current visibility choices.
  Use from_code's media by name directly for raw passes. Use image_export layer for
  transformed passes. On a scene_edit plane pass Pigment as image and Height as
  height_map, with relief in scene units. Avoid painted shadows on relit surfaces.
  Rebuild and explicitly update the receiving object's changed media. Verify in
  a new view and compare unchanged outputs against the previous revision.
- **Alpha matte** keeps the silhouette independent -> image_export layer to PNG.
- **Texture mapping** wraps an image around geometry -> scene_edit object image on a mesh.
- **Match lighting** aligns key direction, warmth and shadow softness -> inspect scene_render stills.
- **Frame stepping** samples animation at precise times -> video_graphic object_id on the code plate.
  Create the scene and renderer once outside window.render(t), then update transforms by time.

1. Use board_add kind=code. Put plain JavaScript in body. Three.js is preloaded as THREE.
   Give each independently editable element a stable iris.layer(name) canvas. For example

       const c = iris.layer('Sky').getContext('2d')
       c.fillStyle = '#ffdbaf'
       c.fillRect(0, 0, iris.width, iris.height)
       const renderer = new THREE.WebGLRenderer({
         canvas: iris.layer('Object'), alpha: true, antialias: true, preserveDrawingBuffer: true
       })
       const scene = new THREE.Scene()
       const camera = new THREE.PerspectiveCamera(40, iris.width/iris.height, .1, 100)
       camera.position.z = 5
       const mesh = new THREE.Mesh(new THREE.TorusGeometry(1,.18,48,128),
         new THREE.MeshStandardMaterial({color:0xba4622, roughness:.45}))
       const key = new THREE.DirectionalLight(0xffe5cc, 3)
       key.position.set(-2,3,4)
       scene.add(mesh, key, new THREE.HemisphereLight(0xfff5e7,0x594849,1))
       window.render = t => {
         mesh.rotation.y = t * .6
         renderer.render(scene,camera)
       }

2. Call image_edit op=from_code object_id=<code address> size=landscape time=0.
   Return a promise from render for asynchronous work. Use deterministic seeds and time.
   For static HTML, use image_edit op=create with html or a source page object_id.
   Mark each top-level element data-layer="name", use self-contained styles and absolute positioning.
3. Inspect image_export on the resulting image plate. Export a named layer with layer="Object"
   as a transparent PNG. scene_edit accepts its media as image on a panel or textured primitive.
   For a new angle, change the camera in source or build the mesh in a scene plate.
4. Revise the code with board_update. Call image_edit op=rebuild on the image address,
   then image_export. Keep output names stable to preserve masks, transforms and layer order.
   Check edge halos, light direction, contact shadows, scale and perspective in the receiving plate.
   Use a second time sample for motion. A captured layer is a still.

### composition-and-layout
How things sit in the frame - the grammar of placement, used by every art director and poster artist.
- **rule of thirds** - frame split in 3x3; subjects sit on the crossings. -> layer x/y at .33 / .67
- **golden ratio** - 1:1.618 proportion that feels natural. -> w/h or x/y split at .382 / .618
- **grid** - invisible columns and rows all edges snap to. -> consistent x/y/w steps across layers
- **modular grid** - a grid of equal cells, as in Swiss posters. -> shape rect layers in equal w/h cells
- **column grid** - vertical bands for text and images. -> text layers with w .28 / .44 / .92
- **margin** - empty border keeping content off the edge. -> layers inside .06-.92 frame
- **gutter** - gap between columns or cells. -> .02-.04 gap between layer x extents
- **symmetry** - mirror balance; formal, calm, authoritative. -> centered x .5, mirrored pairs
- **asymmetry** - uneven balance held by weight; dynamic. -> big layer x .3, small ones x .75
- **focal point** - the place the eye lands first. -> biggest, brightest, sharpest layer
- **negative space** - empty area that shapes the subject. -> remove a layer, enlarge margins
- **bleed** - art running past the trim edge. -> image layer w/h > 1, x/y at edge
- **overlap** - items covering each other for depth. -> layer_move z-order, opacity .8-.95
- **layering** - stacked planes: background, middle, front. -> layer order; layer_move to
- **framing** - a shape inside the frame that frames the subject. -> shape rect stroke, mask rounded
- **broken grid** - one element ignores the grid on purpose. -> one layer rotated or off-margin

### hierarchy-and-emphasis
The order the eye reads in; the art director's main tool.
- **scale contrast** - big next to small. -> style size 2-4x ratio between headline and sub
- **weight contrast** - bold next to light. -> style weight 800 vs 300
- **color contrast** - one hue stands out. -> accent color on one layer only
- **proximity** - near things read as a group. -> small gaps in group, large between groups
- **alignment** - shared edge or axis. -> same x on text layers, style align
- **repetition** - the same form again builds rhythm. -> layer_duplicate with step in x/y
- **rhythm** - repeating beats with variation. -> duplicate shapes, vary size / opacity
- **contrast** - difference that creates attention. -> any pair: size, hue, value, texture
- **kicker** - small label above a headline. -> text layer field kicker
- **figure / ground** - subject against its field. -> mask + blend, bg gradient behind subject

### typography
Words as shapes: the typographer's vocabulary.
- **typeface** - a family of letter designs. -> text style font
- **serif** - strokes with small feet; editorial, trusted. -> style font Georgia / Playfair / similar
- **sans-serif** - clean strokes, no feet; modern. -> style font Inter / Helvetica / Arial
- **display face** - made for big sizes with character. -> style size 120+, weight 800-900
- **text face** - made for small sizes, readable. -> style size 14-20, weight 400
- **x-height** - height of lowercase letters; sets perceived size. -> pick faces with big x-height
- **baseline** - the line letters sit on. -> align text layers on a shared y
- **kerning** - spacing of one letter pair. -> html layer with span margin-left per pair
- **tracking** - even spacing over a whole word. -> html layer letter-spacing .04em..-.04em
- **leading** - space between lines. -> html layer line-height .95-1.6; text sub for 2nd line
- **measure** - line length; 45-75 characters for reading. -> text layer w .4-.6
- **ragged-right** - uneven right edge, natural. -> style align left
- **optical size** - letter shapes tuned for the size. -> display weights big, text faces small
- **type scale** - a ratio ladder of sizes (1.25, 1.5). -> sizes 16 / 24 / 36 / 54 / 80
- **type pairing** - two faces that contrast well. -> serif display + sans text, or the reverse
- **pull quote** - a lifted quote in large type. -> text layer size 60+, kicker as source
- **kinetic type** - words as moving shapes. -> video_graphic (M.splitText / M.stagger)
- **type as image** - letters so big they become the picture. -> text size 200+, blend difference

### color
The color theorist's and colorist's vocabulary.
- **hue** - the color family. -> effects hue (degrees), fill values
- **saturation** - color intensity. -> effects saturate .3-1.8
- **value** - lightness or darkness. -> effects brightness; tonal layers
- **temperature** - warm (red/orange) or cool (blue). -> bg gradient; sepia vs hue 200
- **analogous** - neighbor hues; calm. -> gradient of two close hues
- **complementary** - opposite hues; vivid. -> accent opposite on the wheel from the base
- **triadic** - three evenly spaced hues. -> three shape fills 120 degrees apart
- **monochrome** - one hue, many values. -> one hue for all fills, vary brightness
- **duotone** - image mapped to two colors. -> grayscale image + overlay shape blend multiply/screen
- **palette** - the chosen set of colors. -> reuse the same hex values in every layer
- **accent** - the one color that marks action. -> style accent on one element only
- **color blocking** - big flat fields side by side. -> shape rect layers, full bleed
- **gradient** - smooth change between colors. -> bg {gradient: [c1, c2], angle}
- **radial gradient** - color spreading from a point. -> bg {gradient, radial: true}
- **gradient mesh** - many-point smooth gradient. -> several blurred circle shapes, effects blur 80+
- **color grading** - set tone across the picture. -> effects contrast/saturate/hue; tint shape overlay
- **cast** - an overall tint. -> shape rect, blend overlay or soft-light, opacity .2
- **color psychology** - meaning of hues: red urgency, blue trust. -> choose bg / accent by mood

### light-and-shadow
What the painter, photographer and retoucher shape.
- **key light** - main source. -> brightest side; gradient overlay layer
- **fill light** - soft light for shadows. -> low opacity screen shape
- **rim light** - bright edge outlining a subject. -> glow effect behind subject, or thin stroke
- **chiaroscuro** - strong light-dark contrast. -> dark bg, one bright layer, contrast 1.3
- **drop shadow** - offset shadow under an item. -> effects shadow 0.3-0.8
- **long shadow** - flat shadow stretching away. -> html layer repeated text-shadow or CSS skew shape
- **glow** - light bleeding out of an item. -> effects glow 0.3-1
- **bloom** - bright areas flood into neighbors. -> blurred copy layer, blend screen / add
- **lens flare** - streaks from a bright source. -> html layer radial / linear gradients, blend add
- **light leak** - warm wash at the edge. -> shape circle orange, blur 100, blend screen
- **vignette** - darkened corners. -> html layer radial-gradient transparent to black, opacity .4
- **reflection** - mirrored surface. -> layer_duplicate, rotation 180, mask fade-bottom
- **3D lighting** - render with real lights. -> scene_render still_at, then image layer (src)

### texture-and-materials
Surface qualities, used by illustrators and set designers.
- **grain** - film-like speckle. -> html layer SVG feTurbulence noise, blend overlay, opacity .1
- **noise** - random pixel variance. -> same, higher baseFrequency
- **paper texture** - fiber and tooth. -> html layer noise + warm bg, multiply
- **halftone** - dots whose size shows tone. -> html layer radial-gradient dot pattern, blend multiply
- **scanlines** - horizontal screen lines. -> html layer repeating-linear-gradient, opacity .15
- **hatching** - tone from parallel lines. -> html layer repeating-linear-gradient 45deg
- **glass** - clear, refractive. -> shape rect light fill .08-.15, blur behind, stroke white .2
- **frosted glass** - blurred translucent panel. -> html layer backdrop-filter blur(24px)
- **foil / metallic** - shiny gradient. -> html layer linear-gradient gold stops, background-clip text
- **texture overlay** - texture laid over a flat area. -> image layer blend overlay / soft-light
- **material study** - one surface rendered in detail. -> scene_render still_at (3D scene plate)

### illustration-and-style
Named looks an illustrator or poster artist can reach for.
- **flat design** - shapes without depth. -> shape layers, solid fills, no shadow
- **material design** - flat plus soft layered shadows. -> shape rect radius, effects shadow .3
- **isometric** - 30-degree 3D look in 2D. -> html layer CSS transform rotateX(60deg) rotateZ(45deg)
- **line art** - pictures from strokes. -> shape line / html SVG, stroke only
- **geometric** - built from circles, squares, triangles. -> shape circle / rect, html polygon
- **memphis** - 80s shapes, squiggles, bright pairs. -> scattered shapes, html SVG squiggles
- **bauhaus** - primary colors, basic shapes, grids. -> red/blue/yellow fills on a grid
- **swiss / international** - grid, sans type, asymmetry. -> column grid, one sans face, left align
- **brutalist / neubrutalism** - hard edges, thick outline, flat color. -> stroke_w 6, offset hard shadow
- **risograph** - 2-3 ink layers, misregistration, grain. -> duotone shapes, offset 4px, blend multiply
- **screen print** - flat inks, few colors. -> 3-4 fills, blend multiply, rough edges
- **collage** - cut pieces layered. -> image layers with crop, rotation, white stroke edge
- **gradient mesh** - smooth multi-color gradients. -> blurred circles (see color family)
- **glassmorphism** - frosted glass cards on color. -> frosted glass panels over blurred orbs
- **neumorphism** - soft extruded UI. -> html layer dual box-shadow light and dark
- **vaporwave** - pink / cyan gradients, grids, statues. -> gradient bg, html grid lines, scanlines
- **retro / vintage** - faded colors, grain, old type. -> sepia, grain, serif display
- **sticker** - cut-out with white outline. -> image layer stroke white, shadow
- **3D render look** - lit solid objects. -> scene_render still_at -> image layer

### photo-and-retouch
What a photographer and retoucher say.
- **depth of field** - the sharp zone; the rest is soft. -> effects blur on background layer only
- **shallow focus** - thin sharp zone; subject isolated. -> bg blur 8-20, subject sharp
- **bokeh** - soft discs of out-of-focus light. -> several circle shapes, blur 6-14, blend screen
- **crop** - choose the frame from a picture. -> crop [l, t, r, b]
- **exposure** - overall brightness. -> effects brightness
- **contrast curve** - how lights and darks separate. -> effects contrast 1.1-1.4
- **dodge / burn** - lighten or darken an area. -> soft shape blend color-dodge / multiply, blur 60
- **retouch** - clean and polish. -> mask rounded, remove a layer, cover with a patch
- **cutout / extraction** - subject isolated from its bg. -> image layer src (cut media) + mask
- **composite** - parts merged into one scene. -> image layers + masks + blend + grade
- **matching grade** - same grade on every part. -> same effects on all image layers
- **film look** - grain, faded blacks, warm tone. -> sepia .2, grain overlay, contrast 1.1
- **double exposure** - two pictures blended. -> two image layers, blend screen / lighten
- **glitch** - broken signal. -> effects glitch on a layer; offset copies, blend difference
- **screenshot / mockup** - UI shown in a device. -> board_view picture + mask rounded + shadow

### masks-and-blend-modes
Compositing: how layers combine.
- **Edge coverage** -> extend the rear surface behind the foreground. Let the
  foreground alone soften the shared edge. Two half-transparent edges over sky
  leave 25% sky showing. For an intentional hole use a mask. Crop intersects
  the mask in the layer's own box before rotation.
- **Registration** -> share a path or coordinate function across related layers.
  Convert local coordinates to canvas coordinates once. For a reflection, use
  the same waterline for the object and its mirror. Never feed a signed local
  distance into a formula expecting a normalized frame position.
- **Overlap** -> use image_export overlap=["Subject","Foreground"] on a full
  design PNG. Check front, shared pixels and bounds_xyxy (right and bottom
  exclusive) at the delivery size. The pair is isolated from the other layers.
  A sliver of contact may still miss the requested composition. Inspect the
  composite too. Anchor the crossing to the subject size so it survives resizing.
- **Silhouette** -> antialias the contour with Canvas paths, or sample coverage
  along raster edges using the covered colors in alpine-lake. Keep pixel art
  crisp when intended. Inspect against light and dark backgrounds and compare
  native exports before and after. Check surrounding pixels and protected layers.
- **mask** - hides parts of a layer. -> mask {shape: circle | rounded | fade-*}
- **normal** - top layer covers. -> blend normal
- **multiply** - darkens; shadows, ink. -> blend multiply
- **screen** - lightens; glows, light. -> blend screen
- **overlay** - contrast boost by the layer below. -> blend overlay
- **soft light** - gentle overlay. -> blend soft-light
- **add / linear dodge** - brightness adds. -> blend add
- **lighten / darken** - keep the lighter / darker pixel. -> blend lighten / darken
- **difference** - absolute difference; inverts. -> blend difference
- **knockout** - text cut out of a shape. -> html layer mix-blend-mode / background-clip text

### effects
Filters and treatments the compositor applies.
- **gaussian blur** - smooth soft focus. -> effects blur 4-120
- **background blur** - blur what is behind a panel. -> html layer backdrop-filter
- **drop shadow** - see light family. -> effects shadow 0..1
- **outer glow** - light halo. -> effects glow 0..1
- **stroke** - outline on a shape. -> shape stroke, stroke_w
- **noise / grain overlay** - texture lift. -> html SVG feTurbulence, blend overlay
- **duotone map** - two-tone color mapping. -> grayscale image + two overlay shapes
- **entrance animation** - video layers enter in: fade, rise, pop, wipe... -> video layer enter
- **effect preset** - saved filter stack. -> library kind effect

### iconography-and-marks
What an icon designer and brand designer draw.
- **glyph** - single-color icon. -> html SVG path, fill current color
- **corner radius** - rounding of corners. -> radius on shapes, one value
- **wordmark** - brand name as the mark. -> text layer, tuned tracking
- **logomark / symbol** - the picture part of a logo. -> html SVG, shape combos
- **lockup** - mark and name arranged together. -> grouped layers, fixed spacing
- **app icon** - rounded-square mark. -> size square, mask rounded radius 220
- **arrow / connector** - shows direction. -> shape arrow, line
- **underline / highlight** - marks a word. -> shape underline, rect blend multiply

### brand-systems
The brand designer's kit; reuse it across a set.
- **brand kit** - colors, type, logo, rules. -> a note or image plate; library kind look
- **type system** - roles for faces and sizes. -> one text style object reused
- **template** - fixed layout with swappable content. -> image_edit + layer_duplicate; kind layout
- **pattern** - a repeating tile. -> html layer repeating gradients / SVG pattern
- **motif** - one recurring graphic idea. -> echo shape in every piece
- **consistency** - same treatment across a set. -> same effects, radius, shadow
- **mood board** - pictures that set direction. -> board_add image plates, board_layout arrange
- **look** - a saved visual style. -> library kind look

### formats-and-print
Sizes and production words; art directors and print designers.
- **aspect ratio** - width over height (1:1, 4:5, 16:9, 9:16). -> size square / portrait / landscape / story
- **square** - 1080x1080. -> size square
- **portrait** - 1080x1350. -> size portrait
- **story / vertical** - 1080x1920. -> size story
- **landscape / video frame** - 1920x1080. -> size landscape
- **thumbnail** - 1280x720. -> size thumbnail
- **poster** - 2480x3508 (A4 at 300 dpi). -> size poster
- **banner / og** - wide strip 1500x500; link preview 1200x630. -> size banner / og; or size [w, h]
- **resolution / dpi** - pixels per inch; 300 for print. -> image_export scale 0.25-4
- **bleed (print)** - extra area past the trim. -> design larger, keep text inside safe area
- **CMYK / RGB** - print vs screen color. -> choose less neon values for print
- **PNG / JPG / WebP** - file formats. -> image_export format png | jpg | webp
- **carousel** - a set of swipe slides. -> one plate per slide, same layout
- **cover / key art** - the front image of a work. -> poster or landscape, one hero
- **mockup** - the design shown in context. -> image layer of board_view / scene_render

### 3d-and-element-styles
Where 3D, 2D, text and elements meet; all four carry style.
- **3D still** - a lit render used as a picture. -> scene_render still_at -> image layer src
- **transparent render** - an object with alpha. -> scene_render transparent=true
- **turntable look** - object seen from one clean angle. -> scene_render still_at, then grade
- **scene style** - material, light and camera of a 3D scene. -> library kind scene3d
- **text style** - a saved type look. -> library kind text
- **element** - a board object with its own look. -> board_view picture as image layer
- **board capture** - a picture of the live board. -> board_view moves [{do, arg}] -> media: name
- **page capture** - a picture of a web page plate. -> page_check image_path
- **motion style** - how things move in a set. -> library kind motion
- **transition style** - how shots join. -> library kind transition
- **hybrid** - 3D object + flat type + grain. -> scene_render still + text layers + overlay noise
- **cross-medium unity** - one grade across 3D, 2D and text. -> same palette and effects on all layers

## Toolbox
Prefer procedural JavaScript with Three.js for complex scenery. Read topic=code-to-layers.
Use image_edit from_code then rebuild for named outputs. Keep the code editable.
For a native painting use board_add kind=image with a body like
`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800" data-paint="watercolor" data-wet="0.55"><g data-layer="Wash"><path data-brush="wash" d="M70 360 Q500 170 1100 460" fill="none" stroke="#447679" stroke-width="95"/></g></svg>`.
Vary data-wet from 0 to 1. Build luminous washes, broken dry strokes (data-brush="dry")
and selective sharp detail (plain path). Keep groups in drawing order, transparent where
another plate needs a cutout. Use board_update edits to revise one mark. image_export
returns media for a scene_edit image panel and save_as for a texture. A camera moving
around a subject needs actual geometry. Check scale, silhouette and light in the recipient.
image_edit (op create with size + bg; layer_add text / image / shape / html with x, y, w, h,
scale, rotation, opacity, blend, effects, mask, crop; layer_update / layer_remove / layer_move /
layer_duplicate; settings; layers=[...] batches) and image_export (format png / jpg / webp, scale
0.25-4). Sources: board_view pictures of the real board, user images (video_import), page_check
pictures, scene_render stills, html layers for anything drawn in HTML/CSS/SVG. Use inline SVG for
logomarks, icons, diagrams and exact vector paths; image_export renders the result to PNG/JPG/WebP.
Motion for graphics: video_graphic. Reusable looks: board_library (op list / get / save).

## Lenses

### minimal-product
Feels like: premium and quiet.
Pushes: negative space, dominance, soft shadow, one display face.
Levers: one hero image centered (fit contain, contact shadow); dark or white field; one short
headline in a text face; no more than three elements.
Branch off: detail crop series, spec sheet.

### bold-editorial
Feels like: a magazine cover.
Pushes: type as image, asymmetry, color blocking, overlap, blend difference.
Levers: huge type overlapping the image; a strong color block; broken grid.
Branch off: quote card, campaign poster.

### tech-gradient
Feels like: modern software.
Pushes: gradient mesh, glassmorphism, glow, rounded masks, dark value.
Levers: dark gradient field; blurred orbs (circle shapes, blur 60-120); frosted panels; UI
pictures with rounded masks and shadows; one glowing headline.
Branch off: feature card, launch banner.

### social-post
Feels like: stops the scroll.
Pushes: scale contrast, one statement, saturated accent, close crop.
Levers: square or portrait; one huge statement; high contrast; brand color; face or product.
Branch off: carousel (one idea per slide), announcement.

### thumbnail
Feels like: readable at 120 px wide.
Pushes: scale contrast, heavy shadow, cutout, bright accent.
Levers: 3-4 words, huge, on a panel or heavy shadow; a face or object large; nothing small.
Branch off: a series look (same layout, new words).

### risograph-poster
Feels like: hand-printed zine.
Pushes: duotone, misregistration, halftone, grain, flat inks.
Levers: two ink colors, offset copies with blend multiply, halftone dots, paper bg.
Branch off: a series of tour posters.

### neubrutalist-card
Feels like: loud, honest UI.
Pushes: thick stroke, hard offset shadow, flat saturated fills, mono or grotesque type.
Levers: shape rect stroke_w 6 + offset duplicate as shadow; bright fills; tight grid.
Branch off: sticker pack, button set.

### film-still
Feels like: a frame from a movie.
Pushes: shallow focus, film look, vignette, teal-orange grade, scene_render stills.
Levers: wide size, rim-lit subject, grain overlay, letterbox rect bars, small title.
Branch off: key art, title card.

### swiss-grid
Feels like: calm order.
Pushes: modular grid, one sans face, asymmetry, left alignment, one accent.
Levers: column grid, big numerals, thin rules (shape line), generous margin.
Branch off: info poster, program sheet.

## Critique
Look at the export small and large. What is seen first - is it the right thing? Which term would
a poster artist use for what feels off? Can the text be read at thumbnail size? Is anything
touching an edge by accident? Is there one accent, or many? Do the parts share a grade? Does
every element earn its place?

## Depth floor - the image lens

Before an image plate enters the plan:

- **Intent**: what the picture must make the viewer feel or understand, and where it
  lives (a poster on the board, a hero still, a texture, an end card).
- **Timing**: when it is on screen and for how long - or, for a still, the second it
  appears in the film.
- **Parameter**: canvas size, crop, scale, type sizes, hex values, effects, the layer order.
- **Relationship**: what it sits beside or behind, and which plate it decorates.
- **Check**: image_export at 1:1, the headline and the smallest label legible at phone
  size, nothing outside the safe area.
- **Failure mode**: lorem text, a design that only reads at full size, a poster that says
  nothing.
- **Dependency**: the source assets (the mark, the palette, the type) exist first.
