# Image

Seeds, not rules. A design is a set of decisions the eye can feel. Each dimension below is
one kind of decision, with the levers that make it. A lens is a way in; the design is done
when every element earns its place, whichever lens got you there.

## Grammar

### purpose
What the picture must do, and for whom.
- One message: if the viewer remembers one thing, what is it? Design around that.
  Levers: the biggest, highest-contrast layer carries the message; everything else is
  smaller (style size) or lower contrast (opacity).
- Context decides form: a thumbnail is read at 120 px, a poster from across a room, a
  slide from a seat.
  Levers: image_edit sizes (thumbnail, og, square, portrait, story, poster, banner, [w, h]);
  export scale for print.

### hierarchy
The order the eye reads in.
- First, second, last: size, contrast, color and position set the order.
  Levers: style size (headline 2-4x the sub), weight; layer z-order (layer_move); the
  accent color on the first thing only.
- Group what belongs together; separate what does not.
  Levers: shared x alignment; shape panels (rect, low opacity fill) behind a group;
  spacing between groups larger than inside them.

### composition
Where things sit.
- Grids create calm; breaking the grid once creates focus.
  Levers: layer x/y on a consistent grid (e.g. .1 margins, thirds); one element rotated or
  overlapping on purpose (rotation, scale).
- Balance: a big element on one side, several small on the other; or perfect symmetry for
  authority.
  Levers: x positions; centered layout (x .5) vs offset (x .3/.7).
- Negative space is a material: margins of 6-10% feel deliberate, crowding feels cheap.
  Levers: keep layers inside a .08-.92 frame; remove a layer before shrinking everything.
- Depth: overlap, shadow, blur and scale make layers feel physical.
  Levers: effects shadow, glow, blur; masks (fade-bottom to melt into the background).

### type
Words as shapes.
- One family, two or three sizes, clear weight steps.
  Levers: style font, size, weight; reuse one style object across text layers.
- Short lines (under ~12 words for display), tight leading for headlines.
  Levers: w of the text layer sets the line width; split long text into headline + sub.
- Contrast for legibility: on busy images use a panel, a shadow or a fade mask.
  Levers: style bg + radius + pad; effects shadow; an image layer mask fade-bottom.
- Type as image: huge words can be the composition itself.
  Levers: text layers at size 200+, blend overlay or difference over an image.

### color
Mood and meaning.
- Base, main, accent: the accent marks the one thing to read or touch.
  Levers: canvas bg (color or gradient), text style color/accent, shape fill/stroke.
- Temperature sets mood: warm = human, cool = tech/calm; saturation = energy.
  Levers: image layer effects (saturate, hue, brightness, contrast, sepia, grayscale).
- Harmony: analogous (calm) or complementary (vivid); gradients between two of them.
  Levers: bg gradient [c1, c2] with angle or radial.

### image-treatment
How pictures are shaped and finished.
- Crop for story: tight crops feel intense, wide crops feel calm.
  Levers: crop [l, t, r, b]; fit cover; scale.
- Shape the frame: rounded corners, circles, fades soften and modernize.
  Levers: mask (rounded, circle, fade-*), radius.
- Treat for unity: the same grade on every picture makes a set.
  Levers: effects brightness/contrast/saturate/hue on each image layer; overlay tint
  shapes with blend overlay/multiply.
- Blend for atmosphere: light leaks, glows, textures over the picture.
  Levers: shape or image layers with blend screen/add/soft-light; big blurred circles.

### finish
The difference between made and crafted.
- Alignment you can feel: edges and centers line up.
- Consistent spacing, radius and shadows.
- One detail that rewards a second look (a subtle glow, a tiny label, an echo shape).
  Levers: layer_duplicate for consistent elements; export at 2x for crisp edges; look at
  image_path before calling it done.

## Toolbox
image_edit (create with size + bg; layer_add text / image / shape / html with x, y, w, h,
scale, rotation, opacity, blend, effects, mask, crop; layer_update / remove / move /
duplicate; settings; layers=[...] batches) and image_export (png / jpg / webp, scale).
Sources: board_view pictures of the real board, user images (video_import), html layers
for anything you can draw in HTML/CSS/SVG, renders from the 3D plate when present.

## Lenses

### minimal-product
Feels like: premium and quiet.
Pushes: purpose (one hero), composition (big margins), finish.
Levers: one hero image centered (fit contain, shadow); dark or white field; one short
headline; no more than three elements.
Branch off: detail crop series, spec sheet.

### bold-editorial
Feels like: a magazine cover.
Pushes: type as image, composition (asymmetric), color blocks.
Levers: huge type overlapping the image (blend, masks); a strong color block (shape rect);
asymmetric grid.
Branch off: quote card, campaign poster.

### tech-gradient
Feels like: modern software.
Pushes: color (dark gradient + glow), depth, image treatment (rounded UI shots).
Levers: dark gradient field; blurred glow orbs (circle shapes, blur 60-120, low opacity);
glass panels (rounded rect, light fill .08); UI pictures with rounded masks and shadows;
one glowing headline.
Branch off: feature card, launch banner.

### social-post
Feels like: stops the scroll.
Pushes: purpose (one statement), hierarchy (huge), contrast.
Levers: square or portrait; one big statement; high contrast; brand color; a face or
product close-up.
Branch off: carousel (one idea per slide), announcement.

### thumbnail
Feels like: readable at 120 px wide.
Pushes: hierarchy (3-4 words), contrast, scale.
Levers: 3-4 words max, huge, on a panel or with a heavy shadow; a face or object large;
one bright accent; nothing small.
Branch off: a series look (same layout, new words).

## Critique
Look at the export small and large: What is seen first - is it the right thing? Can the
text be read at thumbnail size? Is anything touching an edge without meaning to? Is there
one accent, or many? Does every element earn its place?
