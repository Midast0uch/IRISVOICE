# Page

Terms are ingredients, not rules. Each one is a word a web designer, UX designer, interaction
designer, front-end animator or accessibility specialist uses; draw inspiration, or ignore it.
Lenses combine, and so do terms: invent styles nobody has named. A page can carry 3D renders
(scene_render stills), 2D images, text and board elements, each with its own style. Save
reusable motion, effect, look or layout items to the library (board_library op=save).

## Glossary

### layout-systems
How the page is divided; the web designer's structure words.
- **grid** - columns and rows that hold content. -> add_css display:grid; grid-template-columns
- **12-column grid** - the classic division. -> add_css grid-template-columns repeat(12, 1fr)
- **flexbox** - one-axis flowing layout. -> add_css display:flex; gap; justify-content
- **auto-fit grid** - cards fill the row. -> add_css repeat(auto-fit, minmax(260px, 1fr))
- **container** - centered column with a max width. -> add_css max-width:1120px; margin:0 auto
- **gutter** - space between columns. -> add_css gap 24px-48px
- **section rhythm** - steady vertical spacing. -> add_css section { padding: 96px 24px }
- **whitespace** - empty space that gives calm. -> more padding, fewer blocks
- **split layout** - two halves, text and image. -> grid-template-columns 1fr 1fr
- **z-pattern** - eyes sweep top-left, diagonal, bottom-right. -> hero text left, action right
- **f-pattern** - eyes scan lines down the left. -> left-aligned headings and lists
- **asymmetric layout** - unequal columns. -> grid-template-columns 2fr 1fr
- **full-bleed** - content reaches the screen edge. -> width:100vw; margin-left calc(50% - 50vw)
- **sticky** - an item holds while the page scrolls. -> add_css position:sticky; top:0
- **layered / overlapping** - items overlap for depth. -> position:relative + negative margin; z-index
- **masonry** - columns of uneven cards. -> add_css column-count / columns
- **holy grail** - header, sidebar, content, footer. -> grid-template-areas
- **aspect-ratio box** - keeps a shape for media. -> add_css aspect-ratio:16/9
- **fold** - bottom of the first screen. -> keep the promise and action above it
- **viewport units** - sizes relative to the screen. -> add_css 100vh / 100svh / vw
- **intrinsic sizing** - content decides size. -> min-content, fit-content, clamp()
- **subgrid / container query** - children follow the parent. -> add_css @container

### responsive-and-adaptive
One page, any screen.
- **mobile-first** - design the phone, then enlarge. -> base CSS small; @media (min-width:768px)
- **breakpoint** - width where layout changes. -> add_css @media (min-width: 640px / 1024px)
- **fluid type** - text size scales with width. -> add_css font-size: clamp(2rem, 5vw, 4rem)
- **fluid space** - spacing that scales. -> padding: clamp(24px, 6vw, 96px)
- **tap target** - touchable area; 44 px minimum. -> add_css min-height:44px on buttons, links
- **thumb zone** - reachable area on a phone. -> actions at the bottom
- **stack** - columns turn into a column. -> flex-direction:column on small widths
- **responsive image** - right size per screen. -> img max-width:100%; height:auto; srcset
- **art direction (images)** - different crop per screen. -> picture + source media
- **safe area inset** - notch and bar room. -> env(safe-area-inset-bottom)
- **orientation** - portrait or landscape. -> @media (orientation: landscape)
- **hover vs touch** - no hover on a phone. -> @media (hover: hover) for hover effects
- **overflow** - content wider than the screen. -> page_check overflow; fix with max-width, min-width:0
- **device check** - see phone, tablet, desktop. -> page_check sizes [phone, tablet, desktop]
- **prefers-color-scheme** - dark or light by system. -> add_css @media (prefers-color-scheme: dark)
- **reduced motion** - user wants less movement. -> @media (prefers-reduced-motion: reduce)

### typography-for-web
The typographer's words, tuned for the screen.
- **type scale** - ratio ladder of sizes. -> add_css h1 56px, h2 32px, p 18px
- **modular scale** - sizes by a ratio (1.25, 1.333). -> CSS variables --step-0..5
- **measure** - line length 50-75 characters. -> add_css max-width:65ch
- **leading** - line height. -> line-height 1.5-1.7 body, 1.05-1.2 headings
- **tracking** - letter spacing. -> letter-spacing -.02em headings, .08em caps labels
- **kerning** - pair spacing. -> font-kerning:normal; manual span for display
- **x-height** - lowercase height; readability. -> pick faces with a large x-height for body
- **optical size** - shapes tuned per size. -> font-optical-sizing:auto with variable fonts
- **variable font** - sliding weight and width. -> font-variation-settings "wght" 300-800
- **display face** - character face for big heads. -> h1 with a distinct family
- **text face** - quiet face for reading. -> body in a readable sans or serif
- **type pairing** - two contrasting faces. -> serif headings + sans body
- **system font stack** - fast native fonts. -> font-family: system-ui, -apple-system, Segoe UI
- **font loading** - how fonts appear. -> font-display:swap; preload; inline data: url
- **FOUT / FOIT** - flash of unstyled / invisible text. -> font-display:swap avoids FOIT
- **hierarchy** - h1 > h2 > p by size and weight. -> add_css h1, h2, p; one h1 per page
- **eyebrow** - small label over a heading. -> p.eyebrow with caps + tracking
- **balanced wrap** - even line breaks. -> add_css text-wrap:balance (headings), pretty (body)
- **hanging punctuation** - quotes outside the edge. -> hanging-punctuation:first
- **tabular numbers** - aligned digits. -> font-variant-numeric: tabular-nums
- **small caps** - small capitals. -> font-variant-caps: all-small-caps
- **gradient text** - fill text with a gradient. -> background-clip:text; color:transparent
- **text shadow / outline** - text on busy backgrounds. -> text-shadow; -webkit-text-stroke
- **kinetic type** - moving words. -> video_graphic (M.splitText / M.stagger) or CSS @keyframes

### color-and-surface
Visual design vocabulary for color, depth and material.
- **design token** - named value for color, size, radius. -> add_css :root { --accent; --radius }
- **palette** - base, text, accent, surface. -> :root variables
- **accent** - the color of action. -> buttons, links only
- **semantic color** - success, warning, error. -> --ok, --warn, --err
- **dark mode** - dark surface palette. -> @media (prefers-color-scheme: dark) { :root {...} }
- **elevation** - depth by shadow and surface. -> box-shadow levels 1-4
- **gradient** - smooth color change. -> linear-gradient / radial-gradient / conic-gradient
- **mesh gradient** - soft multicolor field. -> several radial-gradients + blur
- **glassmorphism** - frosted translucent panel. -> backdrop-filter:blur(20px); rgba bg; 1px border
- **neumorphism** - soft extruded surface. -> dual box-shadow light and dark
- **neubrutalism** - thick border, hard shadow, flat color. -> border:3px solid; box-shadow 6px 6px 0
- **claymorphism** - puffy rounded 3D shapes. -> big radius, inner + outer shadow
- **brutalist web** - raw, system fonts, harsh. -> default-ish type, big borders, stark color
- **minimalism** - few elements, one accent. -> big whitespace, one face
- **bento grid** - tiles of different sizes. -> display:grid; grid-column: span 2
- **aurora** - drifting blurred color fields. -> blurred circles with CSS animation
- **grain / noise** - texture on flat color. -> SVG feTurbulence data: url overlay
- **duotone image** - image tinted with two colors. -> mix-blend-mode on gradient overlay
- **border radius** - corner roundness. -> --radius 8 / 16 / 24
- **divider** - line between sections. -> hr / border-top 1px, low opacity
- **blend mode** - layers mix. -> mix-blend-mode: multiply | screen | overlay | difference
- **3D render embed** - lit object as an image. -> scene_render still_at -> image_export / file in page

### components
Named parts the page is built from.
- **hero** - the first big section. -> insert section: h1, subline, primary button, visual
- **headline + subline** - promise then support. -> h1 and p.lead
- **primary / secondary button** - main and quiet action. -> add_class on button
- **CTA** - call to action. -> one primary per screen; repeat at the end
- **navbar** - top links. -> header nav with sticky; logo + 3-5 links + CTA
- **mega menu** - big dropdown. -> nav with grid panel on hover / focus
- **hamburger / drawer** - small-screen menu. -> button aria-expanded + hidden list
- **card** - boxed unit. -> div.card with radius, shadow, padding
- **bento tile** - card in a mosaic. -> grid with span rules
- **feature row** - image + text, alternating. -> grid 2 columns, swap per row
- **three-up** - three benefit columns. -> grid repeat(3, 1fr)
- **logo cloud** - proof strip. -> flex row of svg marks, grayscale
- **testimonial** - quote with name and face. -> figure, blockquote, figcaption
- **pricing table** - tiers side by side. -> three cards, one highlighted
- **FAQ / accordion** - questions that open. -> details / summary
- **tabs** - switch panels. -> role=tablist; buttons; hidden panels
- **modal / dialog** - overlay content. -> dialog element
- **toast** - brief message. -> role=status
- **tooltip** - hint on hover. -> title or aria-describedby
- **breadcrumb** - path trail. -> nav aria-label=breadcrumb
- **form** - input with labels. -> label + input pairs, button type=submit
- **badge / chip** - small status label. -> span.badge with radius 999px
- **footer** - links, legal, final CTA. -> footer with columns
- **stat counter** - big number with label. -> video_graphic M.counter, or CSS counter
- **device frame** - screenshot in a phone or window. -> img in div with radius + shadow
- **timeline** - steps in order. -> ol with border-left and dots
- **marquee** - scrolling strip. -> CSS @keyframes translateX loop
- **empty state** - what shows with no data. -> icon + one line + action

### motion-and-interaction
The interaction designer's and front-end animator's words.
- **micro-interaction** - small response to a touch. -> :hover / :active transform scale(.97)
- **hover state** - reaction to a pointer. -> add_css .btn:hover { transform: translateY(-2px) }
- **focus state** - reaction to the keyboard. -> :focus-visible outline 2px
- **active / pressed** - during a press. -> :active scale .96
- **transition** - eased change between states. -> add_css transition: transform .25s ease
- **easing** - speed curve. -> cubic-bezier(.2,.8,.2,1); ease-out for enter
- **spring** - bouncy settle. -> video_graphic M.spring; CSS linear() easing
- **duration** - how long. -> 150-250 ms small, 400-700 ms large
- **stagger** - children start one after another. -> animation-delay: calc(var(--i) * 80ms); M.stagger
- **reveal** - appears on entering view. -> IntersectionObserver in a script + opacity/translate
- **scroll-triggered** - animation tied to scroll position. -> animation-timeline: view() / scroll()
- **scroll-snap** - sections lock into place. -> scroll-snap-type:y mandatory
- **parallax** - layers move at different speeds. -> animation-timeline: scroll(); translateY ratios
- **sticky scroll story** - pinned scene while text changes. -> position:sticky + stepped sections
- **marquee / ticker** - endless slide. -> @keyframes translateX(-50%) linear infinite
- **fade-up** - fade and rise. -> opacity 0->1, translateY 16px->0
- **clip reveal** - mask wipes in. -> clip-path inset() animated
- **text split** - words or letters animate apart. -> M.splitText (video_graphic) or spans + delay
- **draw-on SVG** - a line draws itself. -> stroke-dasharray animation; M.drawPath
- **count-up** - number runs to value. -> M.counter or a small script
- **cursor follower** - element follows the pointer. -> script mousemove; transform
- **magnetic button** - button leans to the pointer. -> script + transform
- **skeleton** - gray placeholder while loading. -> animated gradient blocks
- **page transition** - view-to-view change. -> View Transitions API; library kind transition
- **loop** - motion that repeats. -> animation-iteration-count: infinite
- **choreography** - ordered motion across items. -> sequence delays; library kind motion
- **film the page** - record the page in motion. -> board_film inside / fill on the page plate

### accessibility
The accessibility specialist's vocabulary; part of the craft.
- **semantic HTML** - elements that carry meaning. -> header, nav, main, section, button, not div
- **landmark** - region screen readers jump to. -> main, nav, footer, aside
- **heading order** - h1 then h2, no jumps. -> page_check heading jumps; set tags
- **alt text** - picture description. -> page_edit set_attr alt
- **decorative image** - hidden from readers. -> alt="" or aria-hidden=true
- **ARIA label** - name for an unlabeled control. -> set_attr aria-label
- **aria-live** - announces changes. -> set_attr aria-live=polite
- **focus order** - tab sequence. -> DOM order; tabindex only 0 or -1
- **focus ring** - visible keyboard focus. -> :focus-visible { outline: 2px solid var(--accent) }
- **skip link** - jump past navigation. -> a href=#main first in body
- **contrast ratio** - text vs background; 4.5:1 body, 3:1 large. -> check CSS variables
- **target size** - 44 px touch target. -> min-width and min-height 44px
- **reduced motion** - motion off on request. -> @media (prefers-reduced-motion: reduce)
- **lang attribute** - page language. -> set_attr on html lang
- **title** - page name. -> set_title
- **label** - input name. -> label for= or aria-labelledby
- **error message** - tells what went wrong. -> role=alert near the field
- **not color alone** - meaning has a second cue. -> icon + text with color
- **screen reader** - reads the page aloud. -> page_check accessibility list empty
- **keyboard trap** - focus that cannot leave. -> test modals and menus

### performance-as-craft
Speed is part of the feel; front-end craft words.
- **LCP** - when the biggest element shows. -> small hero image; no blocking scripts
- **CLS** - layout jumping. -> width/height or aspect-ratio on media
- **INP** - response to input. -> light scripts; transitions on transform
- **critical CSS** - CSS the first screen needs. -> inline small styles via add_css
- **lazy loading** - load below-fold later. -> img loading=lazy
- **image format** - webp / svg for light weight. -> image_export format webp
- **inline SVG** - vector graphics, no request. -> insert svg html
- **GPU-friendly animation** - move with transform and opacity. -> animate transform, not top/left
- **will-change** - hint of coming change. -> use rarely
- **no network** - the page is a single file. -> data: urls, inline SVG, no external fonts
- **weight budget** - small total size. -> few images, no libraries
- **overflow check** - nothing wider than the screen. -> page_check overflow
- **script errors** - clean console. -> page_check errors

### visual-styles-and-lenses
Named looks a page can wear (terms to mix).
- **editorial** - magazine type and layout. -> serif display, drop cap, columns, big image
- **swiss** - grid, sans, asymmetry. -> 12-column grid, one sans, one accent
- **bauhaus** - primary colors, geometry. -> red/blue/yellow blocks, bold sans
- **retro-futurism** - neon, grids, chrome. -> dark bg, glow, perspective grid
- **organic** - soft shapes, earthy color. -> blobs via border-radius, warm palette
- **dashboard** - dense data panels. -> grid of cards, tabular numbers, small type
- **docs** - readable reference. -> left nav, content column, code blocks
- **storytelling** - scroll-led narrative. -> sticky scenes, reveals, one idea per screen
- **playful** - bouncy, colorful, round. -> big radius, spring hover, bright fills
- **luxury** - black, gold, thin serif, space. -> wide tracking, slow fades
- **tech terminal** - mono type, green on black. -> font monospace, caret blink
- **zine / collage** - cut pieces, tape, rotation. -> rotated cards, noise, hard shadow

## Toolbox
board_add kind=page (a complete HTML page), page_edit (edits=[{op, selector, index?}] with
set_text, set_html, set_attr, remove_attr, set_style, add_class, remove_class, insert (position
append | prepend | before | after), replace, remove, add_css, set_title; many edits in one call),
page_check (sizes phone, tablet, desktop: screenshots, errors, overflow, accessibility). Pictures
for the page: image_export, board_view, scene_render stills. Motion kit for graphics:
video_graphic. Film the page: board_film inside / fill on it. Library: board_library.

## Lenses

### product-landing
Feels like: a premium product page.
Pushes: bento tiles, hero, huge product image, whitespace, fluid type, reveal on scroll.
Levers: huge hero headline + one line; full-width product image; one feature per section with
a large image; one accent color on buttons.
Branch off: feature deep-dive, comparison page.

### saas-clear
Feels like: trustworthy software.
Pushes: three-up benefits, device frame, logo cloud, pricing cards, FAQ accordion.
Levers: hero with a framed product screenshot; numbers or logos as proof; semantic color.
Branch off: docs home, changelog.

### portfolio
Feels like: the work speaks.
Pushes: masonry or large grid, minimal captions, hover reveal, full-bleed.
Levers: a grid of large images; small captions; one contact action.
Branch off: case study.

### scroll-story
Feels like: a guided film in the browser.
Pushes: sticky scroll story, scroll-triggered, parallax, text split, scroll-snap.
Levers: pinned scene, steps that reveal in order, count-up numbers, one CTA at the end.
Branch off: annual report, launch event page.

### glass-aurora
Feels like: soft depth and light.
Pushes: aurora, glassmorphism, mesh gradient, grain, dark mode.
Levers: blurred color fields, frosted cards, thin borders, glow on one headline.
Branch off: app marketing page, music page.

### neubrutalist-site
Feels like: loud and honest.
Pushes: thick border, hard shadow, flat fills, mono labels, marquee.
Levers: border 3px, box-shadow 6px 6px 0, bright blocks, big caps type.
Branch off: shop page, event page.

## Critique
Open page_check. Is the first screen clear on a phone? Any overflow or errors? Which words would
a designer use for what feels flat - motion, hierarchy, rhythm, contrast? Does every section earn
its place? Would a first-time visitor know the next step? Is the accessibility list empty?

## Depth floor - the page lens

Before a page plate enters the plan:

- **Intent**: the one action the viewer must see the product do, and the one idea it must
  prove.
- **Timing**: the click path, the scroll, the moment the UI changes - in seconds.
- **Parameter**: the states, the selectors or coordinates, the viewport sizes, the data
  shown.
- **Relationship**: the page's story against the film's beat - which shot steps inside it.
- **Check**: page_check at phone, tablet and desktop, no horizontal overflow, no script
  error, every interaction used in the film works.
- **Failure mode**: fake data, a dead button, text that overflows, a loading state filmed
  as content.
- **Dependency**: the page's real content exists before it is filmed.
