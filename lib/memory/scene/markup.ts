// The Memory surface's stylesheet and HUD markup, ported from the validated mockup (removed 2026-10-27; the design
// is docs/Design/Memory-Cortex/MEMORY-INTERFACE.md). Every selector is scoped to .iris-memory and nothing is
// position:fixed, so the surface lives inside the dashboard wing like any other surface.
export const MEMORY_CSS = String.raw`
.iris-memory{
  --bg:#020306; --ink:#d4ecf6; --dim:#6c8796; --faint:#33454f; --brand:#00d4ff;
  --warn:#ff4a3d; --amber:#ffb547; --white:#f4fbff;
}
.iris-memory *{box-sizing:border-box}
.iris-memory{position:relative;margin:0;width:100%;height:100%;background:var(--bg);overflow:hidden;color:var(--ink);
  font-family:'JetBrains Mono',ui-monospace,monospace;-webkit-font-smoothing:antialiased}
.iris-memory canvas#gl{position:absolute;inset:0;display:block;width:100%;height:100%}
.iris-memory canvas#tissue{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;opacity:0;transition:opacity .5s}
.iris-memory canvas#tissue.on{pointer-events:auto;opacity:1}
.iris-memory #vignette{position:absolute;inset:0;pointer-events:none;
  background:radial-gradient(ellipse at center,transparent 45%,rgba(0,0,0,.55) 85%,rgba(0,0,0,.9) 100%)}
.iris-memory svg#leaders{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
.iris-memory svg#leaders path{fill:none;stroke:rgba(212,236,246,.38);stroke-width:1}
.iris-memory svg#leaders path.hot{stroke:rgba(244,251,255,.8)}
.iris-memory svg#leaders circle.ghost{fill:rgba(212,236,246,.04);stroke:rgba(226,242,250,.85);stroke-width:1.2;stroke-dasharray:2.5 2;pointer-events:auto;cursor:help}
.iris-memory #labels,.iris-memory #annos{position:absolute;inset:0;pointer-events:none}
.iris-memory .rlabel{position:absolute;white-space:nowrap;font-size:11px;letter-spacing:.04em;color:var(--dim);
  transition:opacity .35s,color .25s;opacity:0}
.iris-memory .rlabel b{font-weight:600;color:var(--ink);margin-right:.6em}
.iris-memory .rlabel i{display:block;font-style:normal;font-size:10px;color:var(--faint);line-height:1.5}
.iris-memory .syncr{font-family:'JetBrains Mono',ui-monospace,monospace;font-size:10px;letter-spacing:.06em;white-space:nowrap}
.iris-memory .sync{display:inline-block;width:42px;height:3px;margin:0 .5em;vertical-align:middle;background:rgba(212,236,246,.14)}.iris-memory .sync i{display:block;height:100%;background:currentColor}
.iris-memory .rlabel.hot b{color:var(--white)} .iris-memory .rlabel.hot i{color:var(--dim)}
.iris-memory .rlabel i.knows{display:none} .iris-memory .rlabel.hot i.knows{display:block;color:var(--ink)}
.iris-memory .anno{position:absolute;max-width:360px;pointer-events:none;opacity:0;transition:opacity .3s}
.iris-memory .anno.on{opacity:1}
.iris-memory .anno .k{font-size:10px;letter-spacing:.14em;text-transform:lowercase;color:#9cb6c3}
.iris-memory .anno .t{font-family:'Inter Tight',sans-serif;font-weight:400;font-size:19px;line-height:1.3;
  color:var(--white);margin:.35em 0 .5em}
.iris-memory .anno .m{font-size:10.5px;line-height:1.75;color:#b3c9d4}
.iris-memory /* leader-line labels float on the scene: a dark halo behind each glyph keeps them readable */
.anno:not(.cell){text-shadow:0 0 3px #000,0 0 8px #000,0 0 16px rgba(0,0,0,.9)}
.iris-memory /* cell: the point swells into an organic cell with the full text inside (artifact-cell language) */
.anno.cell{max-width:none;width:340px;padding:64px 46px 70px;text-align:center;
  background:radial-gradient(ellipse at 50% 42%,rgba(9,20,30,.96),rgba(3,8,14,.93) 72%);
  border:1px solid var(--cell,#7fe8ff);
  box-shadow:inset 0 0 22px -6px var(--cell,#7fe8ff),0 0 26px -6px var(--cell,#7fe8ff),0 0 70px -24px var(--cell,#7fe8ff);
  -webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);
  border-radius:47% 53% 44% 56% / 55% 45% 55% 45%;
  transform:scale(.04);opacity:0;transition:transform .55s cubic-bezier(.2,.9,.25,1.12),opacity .22s;
  animation:membrane 7s ease-in-out infinite alternate}
.iris-memory .anno.cell.on{transform:scale(1);opacity:1}
.iris-memory .anno.cell .k{color:var(--cell,#7fe8ff)}
.iris-memory .anno.cell .t{font-size:17.5px;color:#fff;margin:.45em 0 .6em;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.iris-memory .anno.cell .m{font-size:11px;color:#c3d6df}
.iris-memory .anno.cell .go{margin:.8em .45em 0}
/* the blob's edge curves in: its first and last rows stay narrow so they sit inside the shape (owner: text did not fit) */
.iris-memory .anno.cell .k,.iris-memory .anno.cell .acts{max-width:80%;margin-left:auto;margin-right:auto}
.iris-memory .anno.cell .acts{margin-top:12px;line-height:1.7}
@keyframes membrane{0%{border-radius:47% 53% 44% 56%/55% 45% 55% 45%}50%{border-radius:55% 45% 52% 48%/46% 56% 44% 54%}
  100%{border-radius:44% 56% 49% 51%/52% 48% 57% 43%}}
@media (prefers-reduced-motion:reduce){.iris-memory .anno.cell{animation:none;transition:opacity .2s}}
.iris-memory .anno .m em{font-style:normal;color:var(--ink)}
.iris-memory .anno .m .w{color:var(--warn)} .iris-memory .anno .m .u{color:var(--white)}
.iris-memory .anno .go{display:inline-block;margin-top:.6em;font-size:10.5px;color:var(--brand);pointer-events:auto;cursor:pointer}
.iris-memory .anno .go.step{display:block;margin-top:.2em;color:#b3c9d4}
.iris-memory .anno .go.step:hover{color:var(--ink)}
.iris-memory .anno .go.step .out{display:block;margin:.4em 0 .2em;max-height:160px;overflow:auto;white-space:pre-wrap;font-family:ui-monospace,monospace;font-size:10px;line-height:1.5;color:var(--ink);background:rgba(212,236,246,.05);padding:.4em .5em;border-radius:3px}
.iris-memory .anno .go.step .plain{display:block;font-size:9.5px;color:#6c8796}
.iris-memory .anno .go:hover{color:var(--white)}
.iris-memory .anno .go+.go{margin-left:1.1em}   /* two paths on one card never run together */
.iris-memory .anno.right{text-align:left} .iris-memory .anno.left{text-align:right}
.iris-memory #hud{position:absolute;inset:0;pointer-events:none}
.iris-memory #brand{position:absolute;left:22px;top:18px;font-size:11px;letter-spacing:.32em;color:var(--ink)}
.iris-memory #brand span{color:var(--dim)}
.iris-memory #local{position:absolute;left:22px;top:36px;font-size:10px;color:var(--faint);letter-spacing:.06em}
.iris-memory #crumb{position:absolute;left:22px;top:52px;font-size:10px;letter-spacing:.14em;color:var(--faint);white-space:nowrap;max-width:60vw;overflow:hidden;text-overflow:ellipsis}
.iris-memory #crumb b{font-weight:400;color:var(--dim)}.iris-memory #crumb .when{display:block;width:max-content;margin-top:6px;color:var(--amber);cursor:pointer;pointer-events:auto}.iris-memory #crumb .when:hover{color:var(--white)}.iris-memory #crumb i{font-style:normal;margin:0 .7em;opacity:.6}
.iris-memory .corner{position:absolute;width:18px;height:18px;border:0 solid rgba(212,236,246,.2)}
.iris-memory .corner.tl{left:10px;top:10px;border-left-width:1px;border-top-width:1px}.iris-memory .corner.tr{right:10px;top:10px;border-right-width:1px;border-top-width:1px}
.iris-memory .corner.bl{left:10px;bottom:10px;border-left-width:1px;border-bottom-width:1px}.iris-memory .corner.br{right:10px;bottom:10px;border-right-width:1px;border-bottom-width:1px}
.iris-memory #stats{position:absolute;right:22px;top:18px;font-size:10px;color:var(--faint);text-align:right;line-height:1.7}
.iris-memory #stats em{font-style:normal;color:var(--dim)}
.iris-memory #title{position:absolute;left:22px;top:100px;max-width:520px;font-family:'Inter Tight',sans-serif;
  font-weight:300;font-size:24px;line-height:1.25;color:var(--white);opacity:0;transition:opacity .6s}
.iris-memory #title small{display:block;font-family:'JetBrains Mono',monospace;font-size:10.5px;color:var(--dim);margin-top:.6em;letter-spacing:.04em} .iris-memory #title small .w{color:var(--warn)}
.iris-memory #ticker{position:absolute;left:22px;bottom:22px;font-size:11px;line-height:1.8;max-width:46vw}
.iris-memory #ticker .line{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;transition:opacity .6s}
.iris-memory #ticker .line.old{opacity:.32}
.iris-memory #follow{position:absolute;left:22px;bottom:66px;font-size:9.5px;letter-spacing:.08em;color:var(--faint);cursor:pointer;pointer-events:auto;user-select:none}
.iris-memory .anno .acts{margin-top:8px;font-size:10px;letter-spacing:.06em;color:var(--faint);pointer-events:auto}
.iris-memory .anno .acts a{color:var(--dim);cursor:pointer}.iris-memory .anno .acts a:hover{color:var(--white)}
.iris-memory #mine{position:absolute;left:22px;bottom:84px;font-size:9.5px;letter-spacing:.08em;color:var(--faint);max-width:min(420px,46vw);pointer-events:auto}
.iris-memory #mine .head{cursor:pointer}.iris-memory #mine .head:hover{color:var(--dim)}
.iris-memory #mine .list{margin-bottom:6px;max-height:40vh;overflow:auto}
.iris-memory #mine .row{padding:4px 0;border-top:1px solid rgba(212,236,246,.06);line-height:1.5}.iris-memory #mine .row.gone{opacity:.45}
.iris-memory #mine .row .t{color:var(--dim)}.iris-memory #mine a[data-undo-id],.iris-memory #mine a[data-claim]{color:var(--brand);cursor:pointer}
.iris-memory #crumb .strandact{display:block;width:max-content;margin-top:4px;color:var(--faint);cursor:pointer;pointer-events:auto;font-size:9.5px}
.iris-memory #crumb .strandact:hover{color:var(--amber)}
.iris-memory #health{position:absolute;left:50%;top:64px;transform:translateX(-50%);background:rgba(2,5,9,.6);border-radius:8px;padding:4px 10px;width:min(430px,84%);box-sizing:border-box;font-size:10px;letter-spacing:.06em;color:var(--dim);text-align:center;opacity:0;transition:opacity .4s;pointer-events:none}
/* the Oracle tab's cards (design 2026-11-30): a job, one decision and the first-visit card dock on the right; the iris stays clear */
.iris-memory .anno .acts a.w,.iris-memory .anno .m .w{color:#ff8a7a}
.iris-memory .anno .acts.ready{color:#ffb547}
.iris-memory .anno .orccard{background:rgba(2,5,9,.9);border:1px solid rgba(127,232,255,.14);border-radius:8px;padding:10px 12px;pointer-events:auto}
.iris-memory .anno.dock .orccard{background:none;border:0;padding:0}
.iris-memory .anno.dock:has(.orccard){width:clamp(220px,34vw,300px)}   /* 2026-12-02: was min(340px,56%) - in a narrow window the panel took more than half and the eye shrank to its floor (engine ORC_PANEL must match) */
.iris-memory .orccard .m,.iris-memory .orccard .sec{color:#b9cdd8}
.iris-memory .anno.dock .orccard .sec{font-size:11px;line-height:1.55;margin:9px 0}
.iris-memory .anno.dock .orccard .sec em{color:#86a6b6;text-transform:uppercase;font-size:8.5px;letter-spacing:.14em;margin:2px 0 3px}
.iris-memory .anno.dock .orccard em.n{display:inline;font-style:normal;font-size:inherit;letter-spacing:0;text-transform:none;color:#fff;margin:0}
.iris-memory .orccard small{display:block;font-size:9.5px;color:#7f97a4;line-height:1.45}
.iris-memory .orccard .hint{margin-top:4px}
.iris-memory .anno.dock .orccard .cv{padding:4px 8px;margin:3px 0}.iris-memory .anno.dock .orccard .cv b{font-size:11.5px;line-height:1.35}
.iris-memory .orccard .dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px;vertical-align:1px}
.iris-memory .orccard .dot.m-decides{background:#7fe8ff}.iris-memory .orccard .dot.m-samples,.iris-memory .orccard .dot.m-vetoes{background:#ffb347}.iris-memory .orccard .dot.m-watches,.iris-memory .orccard .dot.m-measures{background:#8696a8}
.iris-memory .orccard .chk{display:flex;gap:8px;line-height:1.45;margin:3px 0;color:#9fb3bf}
.iris-memory .orccard .chk i{font-style:normal;width:10px;flex:none;text-align:center}
.iris-memory .orccard .chk.ok i{color:#7fe8ff}.iris-memory .orccard .chk.gap{color:#fff}.iris-memory .orccard .chk.gap i{color:#fff}.iris-memory .orccard .chk.na{opacity:.55}
.iris-memory .orccard .opt{display:grid;grid-template-columns:minmax(0,1fr) 84px 32px;gap:8px;align-items:center;margin:3px 0;color:#9fb3bf}
.iris-memory .orccard .opt span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.iris-memory .orccard .opt i{display:block;height:5px;border-radius:3px;background:rgba(127,232,255,.1)}
.iris-memory .orccard .opt u{display:block;height:100%;border-radius:3px;background:rgba(127,232,255,.45)}
.iris-memory .orccard .opt small{display:inline;text-align:right;font-size:10px}
.iris-memory .orccard .opt.me{color:#fff}.iris-memory .orccard .opt.me u{background:#7fe8ff}
.iris-memory .orccard .dt div{margin:5px 0;line-height:1.45}.iris-memory .orccard .dt b{display:block;font-weight:500;color:#dcebf2;font-size:10px}
.iris-memory .rlabel.slice{pointer-events:auto;cursor:pointer;white-space:normal;width:max-content;max-width:150px;line-height:1.25;padding:3px 4px;transition:opacity .3s}
.iris-memory .rlabel.slice b{display:block;margin:0;font-weight:500;color:#b9cdd8}
.iris-memory .rlabel.slice i{font-size:9px;letter-spacing:.1em;text-transform:uppercase}
.iris-memory .rlabel.slice.m-decides i{color:#7fe8ff}.iris-memory .rlabel.slice.m-samples i,.iris-memory .rlabel.slice.m-vetoes i{color:#ffb347}.iris-memory .rlabel.slice.m-watches i,.iris-memory .rlabel.slice.m-measures i{color:#8696a8}
.iris-memory .rlabel.slice.hot b{color:#fff}
.iris-memory .anno .orccard .m{line-height:1.55}.iris-memory .anno .orccard .m b{font-weight:500;color:var(--ink)}
.iris-memory #health.on{opacity:1}.iris-memory #health em{font-style:normal;color:var(--ink)}.iris-memory #health .dim{color:var(--faint)}
.iris-memory .rlabel.sub{font-size:9.5px;letter-spacing:.16em;text-transform:lowercase;color:var(--faint);transition:opacity .3s}
.iris-memory .rlabel.near{font-size:10px;color:var(--dim);max-width:220px;white-space:nowrap;transition:opacity .3s}
.iris-memory .rlabel.tick{font-size:9px;letter-spacing:.14em;color:var(--faint);transition:opacity .3s}
.iris-memory .rlabel.lod{font-size:10px;color:var(--dim);letter-spacing:.03em;transition:opacity .3s}
.iris-memory .rlabel.job{font-size:9px;letter-spacing:.18em;text-transform:lowercase;color:var(--faint);transition:opacity .4s}
.iris-memory .anno .ladder{margin-top:7px;font-size:9.5px;color:var(--faint)}.iris-memory .anno .ladder i{display:inline-block;width:6px;height:6px;margin-right:4px;border-radius:50%;border:1px solid rgba(212,236,246,.35)}
.iris-memory .anno .ladder i.on{background:var(--brand);border-color:var(--brand)}.iris-memory .anno .ladder i.gap{background:var(--white);border-color:var(--white);box-shadow:0 0 6px var(--white)}.iris-memory .anno .ladder i.na{opacity:.25}
.iris-memory .anno .ladder span{margin-left:4px}
.iris-memory .anno .gapw{color:var(--white)}   /* the missing step: white like its rung in the iris (amber means trying out), never the red of a failure */
.iris-memory .anno svg.curve{display:block;margin-top:8px}.iris-memory .anno svg.curve path{fill:none}.iris-memory .anno svg.curve .diag{stroke:rgba(212,236,246,.15);stroke-dasharray:2 3}
.iris-memory .anno svg.curve .fit{stroke:var(--brand);stroke-width:1.2}.iris-memory .anno svg.curve .notch{stroke:var(--amber);stroke-width:1.5}
.iris-memory #orcline{position:absolute;transform:translateX(-50%);text-align:center;font-size:10.5px;line-height:1.7;letter-spacing:.04em;color:var(--dim);pointer-events:none;white-space:nowrap;opacity:0;text-shadow:0 0 8px #020306}
.iris-memory #orcline em{font-style:normal;color:var(--ink)}
.iris-memory #orclive{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}.iris-memory #orclive path{fill:none}
.iris-memory #orclive .ray{stroke:rgba(212,236,246,.5);stroke-width:1}.iris-memory #orclive .ray.acted{stroke:var(--brand);stroke-width:1.6}
.iris-memory #orclive .arc{stroke:rgba(212,236,246,.35);stroke-width:3}.iris-memory #orclive .arc.on{stroke:var(--white);stroke-width:4}
.iris-memory #follow:hover{color:var(--dim)} .iris-memory #follow i[data-replay]{font-style:normal;margin-left:.4em}.iris-memory #follow i[data-replay]:hover{color:var(--white)} .iris-memory #follow b{font-weight:400;color:var(--amber)}
.iris-memory #follow .dot{display:inline-block;width:5px;height:5px;border-radius:50%;margin-right:.7em;vertical-align:1px;border:1px solid var(--faint)}
.iris-memory #follow .dot.on{background:var(--brand);border-color:var(--brand);box-shadow:0 0 6px var(--brand);animation:iris-mem-live 2.4s ease-in-out infinite}
.iris-memory #crumb .when.pulse{animation:iris-mem-live 1.2s ease-in-out infinite}
.iris-memory #crumb .tr{display:block;width:max-content;margin-top:6px;color:#cfe6f0;cursor:pointer;pointer-events:auto}.iris-memory #crumb .tr:hover{color:var(--white)}
.iris-memory #crumb .chat{display:block;width:max-content;margin-top:6px;color:var(--brand);cursor:pointer;pointer-events:auto}.iris-memory #crumb .chat:hover{color:var(--white)}
.iris-memory #crumb input.rename{display:block;margin-top:6px;width:min(320px,60vw);background:rgba(2,3,6,.7);color:var(--white);border:1px solid rgba(212,236,246,.3);border-radius:3px;font:inherit;padding:3px 6px;pointer-events:auto}
.iris-memory #crumb{white-space:normal}
.iris-memory #crumb .path{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.iris-memory #crumb .acts{display:flex;flex-wrap:wrap;align-items:baseline;gap:5px 16px;margin-top:8px;letter-spacing:.06em;font-size:9.5px}
.iris-memory #crumb .acts>a,.iris-memory #crumb .acts>span,.iris-memory #crumb .acts .more>a{display:inline-block;margin-top:0}
.iris-memory #crumb .acts .more{display:none;flex-wrap:wrap;gap:5px 16px}.iris-memory #crumb .acts .more.on{display:inline-flex}
.iris-memory #crumb .moreT{color:var(--faint);cursor:pointer;pointer-events:auto}.iris-memory #crumb .moreT:hover{color:var(--white)}
.iris-memory #stats{pointer-events:auto}
.iris-memory #stats .sum{cursor:pointer;color:var(--faint)}.iris-memory #stats .sum i{font-style:normal;margin-left:.4em;color:var(--dim)}.iris-memory #stats .sum:hover{color:var(--dim)}
.iris-memory #stats .det{margin-top:2px}
.iris-memory #stats .tidyT{display:block;width:max-content;margin:4px 0 0 auto;cursor:pointer;color:var(--faint);letter-spacing:.08em;font-size:9.5px}.iris-memory #stats .tidyT:hover{color:var(--white)}
.iris-memory #hint{transition:opacity .6s;pointer-events:auto}
.iris-memory.tidy #local{display:none}
.iris-memory.tidy #crumb{top:38px}
.iris-memory.tidy #ticker .line.old{display:none}
.iris-memory.tidy #mine.none{display:none}
.iris-memory.tidy #hint:not(.fresh):not(:hover){opacity:.0}
.iris-memory.tidy #key a span{max-width:0;overflow:hidden;opacity:0;transition:max-width .35s,opacity .35s;white-space:nowrap}
.iris-memory.tidy #key:hover a span,.iris-memory.tidy #key a.on span{max-width:16em;opacity:1}
.iris-memory #crumb .copylink{display:block;width:max-content;margin-top:6px;color:var(--dim);cursor:pointer;pointer-events:auto}.iris-memory #crumb .copylink:hover{color:var(--white)}
@keyframes iris-mem-live{50%{opacity:.35}}
@media (prefers-reduced-motion:reduce){.iris-memory #follow .dot.on,.iris-memory #crumb .when.pulse{animation:none}}
.iris-memory #ticker .dot{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:.7em;vertical-align:1px}
.iris-memory .rlabel.gsys,.iris-memory .rlabel.gdial{background:rgba(2,5,9,.74);border-radius:5px;padding:1px 6px}
.iris-memory .rlabel.glay{background:rgba(2,5,9,.62);border-radius:6px;padding:1px 8px;font-size:10px;pointer-events:auto;cursor:help}.iris-memory .rlabel.glay span{opacity:.6}
.iris-memory .gleg{position:absolute;left:50%;bottom:40px;transform:translateX(-50%);display:flex;flex-direction:column;gap:1px;align-items:center;white-space:nowrap;font-size:9.5px;color:var(--dim);transition:opacity .4s;pointer-events:none}
.iris-memory .gleg div{display:flex;gap:9px;align-items:center;background:rgba(0,2,5,.66);border-radius:7px;padding:0 8px}.iris-memory .gleg a{display:flex;align-items:center;gap:3px;cursor:pointer;pointer-events:auto}.iris-memory .gleg a:hover,.iris-memory .gleg a.on{color:#fff}.iris-memory .gleg canvas{width:20px;height:20px}.iris-memory .gleg i{font-style:normal;opacity:.5}
.iris-memory .anno.dock{left:auto!important;right:12px!important;top:72px!important;width:min(286px,56%);max-width:none;max-height:calc(100% - 178px);overflow-y:auto;overflow-x:hidden;background:rgba(2,6,10,.88);border:1px solid rgba(127,232,255,.16);border-radius:12px;padding:11px 13px 12px;text-shadow:none;pointer-events:auto;-webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);scrollbar-width:thin}
.iris-memory .anno.dock::-webkit-scrollbar{width:5px}.iris-memory .anno.dock::-webkit-scrollbar-track{background:transparent}.iris-memory .anno.dock::-webkit-scrollbar-thumb{background:rgba(127,232,255,.25);border-radius:3px}.iris-memory .anno.dock{scrollbar-color:rgba(127,232,255,.25) transparent}
.iris-memory.gin #crumb .path,.iris-memory.gin #brand+div:not(#crumb){opacity:0;pointer-events:none}
.iris-memory.gin #ticker,.iris-memory.gin #follow,.iris-memory.gin #mine{transform:translateY(-32px)}.iris-memory.gin #ticker .line.old{display:none}
.iris-memory .anno.dock:not(.on){pointer-events:none}
.iris-memory .anno.dock .t{font-size:15px;line-height:1.32;overflow-wrap:anywhere}.iris-memory .anno.dock .m.sub{opacity:.7;margin-bottom:4px;overflow-wrap:anywhere}
.iris-memory .anno.dock .sec{margin:7px 0;line-height:1.55;overflow-wrap:anywhere;white-space:normal}.iris-memory .anno.dock .sec em{display:block;font-style:normal;font-size:9px;letter-spacing:.1em;color:#7f9aa8;margin-bottom:1px}
.iris-memory .anno.dock .dimm{opacity:.5}.iris-memory .anno.dock .chip{display:inline-block;border:1px solid rgba(127,232,255,.24);border-radius:5px;padding:0 5px;margin:1px 0;font-size:9.5px;color:#cfe9f5}.iris-memory .anno.dock .chip.bad{border-color:rgba(255,138,106,.5);color:#ffb7a3}.iris-memory .anno.dock .arr{font-style:normal;opacity:.4;margin:0 3px}
.iris-memory .anno.dock .cv{display:block;cursor:pointer;padding:4px 7px;margin:2px 0;border-radius:6px;background:rgba(127,232,255,.06)}.iris-memory .anno.dock .cv:hover{background:rgba(127,232,255,.16)}.iris-memory .anno.dock .cv b{display:block;font-weight:500;color:#e6f5fb}.iris-memory .anno.dock .cv small{font-size:9px;opacity:.6}.iris-memory .anno.dock .cv.off{cursor:default;opacity:.4;background:none}.iris-memory .anno.dock .cv.busy{opacity:.5}
/* z-index: the hint (invisible in tidy mode, still hoverable) lay over the lens links at 700-1100 px and took their clicks */
.iris-memory #lenses{position:absolute;left:50%;bottom:20px;transform:translateX(-50%);display:flex;gap:26px;pointer-events:auto;z-index:2}
.iris-memory #lenses a{font-size:11px;letter-spacing:.22em;color:var(--faint);cursor:pointer;text-transform:lowercase;user-select:none;transition:color .25s}
.iris-memory #lenses a:hover{color:var(--dim)} .iris-memory #lenses a.on{color:var(--white);text-shadow:0 0 12px rgba(0,212,255,.6)}
.iris-memory #key{position:absolute;right:22px;bottom:104px;display:flex;flex-direction:column;gap:9px;pointer-events:auto;opacity:0;transition:opacity .5s}
.iris-memory #key.on{opacity:1}.iris-memory #key:not(.on){pointer-events:none}
.iris-memory #key a{display:flex;align-items:center;justify-content:flex-end;gap:9px;font-size:10px;letter-spacing:.08em;color:var(--faint);cursor:pointer;user-select:none;transition:color .25s,opacity .25s}
.iris-memory #key a:hover{color:var(--dim)}.iris-memory #key a .kn{font-style:normal;color:var(--dim);font-variant-numeric:tabular-nums;min-width:3.4em;text-align:right;opacity:.8}.iris-memory #key a.on{color:var(--white)}.iris-memory #key.iso a:not(.on){opacity:.35}.iris-memory #key canvas{width:22px;height:22px}
.iris-memory #hint{position:absolute;right:22px;bottom:22px;font-size:10px;color:var(--faint);text-align:right;line-height:1.8}
.iris-memory #key.gfold a:not(.kt){display:none}.iris-memory #key.gfold{gap:5px;flex-direction:row;right:14px;bottom:14px}.iris-memory #key.gopen{right:14px;bottom:14px;max-height:62%;overflow-y:auto}
.iris-memory #key.gopen{background:rgba(2,5,9,.92)!important;gap:3px!important;scrollbar-width:thin;scrollbar-color:rgba(127,232,255,.25) transparent}
.iris-memory #key.gopen a:not(.kt){color:#b9cfdb}.iris-memory #key.gopen a:not(.kt):hover{color:#fff}.iris-memory #key.gopen a:not(.kt) span{max-width:none!important;opacity:1!important}
.iris-memory #key.gopen a.kt{order:-1;align-self:flex-end;position:sticky;top:0}.iris-memory #key.gopen a.kt.pj{display:none}
.iris-memory #key.gopen{background:rgba(0,0,0,.72);border:1px solid rgba(127,232,255,.14);border-radius:10px;padding:10px 12px}
.iris-memory #key a.kt{color:var(--dim);border:1px solid rgba(127,232,255,.22);border-radius:6px;padding:1px 6px;font-size:10px;line-height:15px;min-width:20px;justify-content:center;background:rgba(2,6,10,.5)}
.iris-memory #key a.helpk{margin-top:4px;color:var(--dim)}.iris-memory #key a.helpk:hover{color:#cfe3ee}
/* the control sheet (UX-PLAN 3.3): thin-line HUD, never a modal; the keys of the view you are in */
.iris-memory #help{position:absolute;right:22px;top:96px;min-width:260px;max-width:340px;padding:12px 14px 10px;border:1px solid rgba(160,200,220,.22);background:rgba(4,8,12,.72);
  font-size:10.5px;line-height:1.75;color:var(--dim);pointer-events:auto;opacity:0;transform:translateY(6px);transition:opacity .25s,transform .25s;visibility:hidden}
.iris-memory #help.on{opacity:1;transform:none;visibility:visible}
.iris-memory #help h4{margin:0 0 6px;font-size:9.5px;letter-spacing:.16em;font-weight:500;color:#cfe3ee;text-transform:uppercase;display:flex;justify-content:space-between}
.iris-memory #help h4 a{cursor:pointer;color:var(--faint)}.iris-memory #help h4 a:hover{color:#cfe3ee}
.iris-memory #help .row{display:flex;gap:12px}.iris-memory #help .row b{flex:0 0 112px;font-weight:500;color:#cfe3ee;text-align:right;white-space:nowrap}
/* first-open coach marks (UX-PLAN 3.3): three gestures, shown once per viewer, dismissible */
.iris-memory #coach{position:absolute;left:50%;top:64px;transform:translateX(-50%);display:flex;gap:22px;align-items:center;padding:9px 16px;border:1px solid rgba(160,200,220,.22);
  background:rgba(4,8,12,.66);font-size:10.5px;letter-spacing:.06em;color:var(--dim);pointer-events:auto;opacity:0;transition:opacity .5s;visibility:hidden}
.iris-memory #coach.on{opacity:1;visibility:visible}.iris-memory #coach b{color:#cfe3ee;font-weight:500;margin-right:6px}
.iris-memory #coach a{cursor:pointer;color:var(--faint)}.iris-memory #coach a:hover{color:#cfe3ee}
@media (prefers-reduced-motion:reduce){.iris-memory #help,.iris-memory #coach{transition:none}}
/* the live dot (UX-PLAN 6.3 / 13): IRIS is working on a turn now - one meaning everywhere */
.iris-memory #crumb .livedot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--brand,#7fe8ff);margin-right:8px;vertical-align:1px;
  box-shadow:0 0 6px var(--brand,#7fe8ff);animation:iris-live 1.4s ease-in-out infinite}
@keyframes iris-live{0%,100%{opacity:.35}50%{opacity:1}}
@media (prefers-reduced-motion:reduce){.iris-memory #crumb .livedot{animation:none}}
/* timeline filter chips (UX-PLAN 8.3): the key's style, above the helix; they dim, never remove */
.iris-memory #chips{position:absolute;left:50%;top:22px;transform:translateX(-50%);display:flex;flex-wrap:wrap;justify-content:center;gap:4px 12px;
  max-width:min(760px,70vw);font-size:10px;letter-spacing:.06em;color:var(--faint);pointer-events:auto;opacity:0;visibility:hidden;transition:opacity .4s}
.iris-memory #chips.on{opacity:1;visibility:visible}.iris-memory.searching #chips{opacity:0;visibility:hidden}
.iris-memory #chips a{cursor:pointer;white-space:nowrap}.iris-memory #chips a:hover{color:var(--dim)}
.iris-memory #chips a.on{color:#cfe3ee;text-decoration:underline;text-underline-offset:3px}
.iris-memory #chips i{font-style:normal;color:var(--faint);font-variant-numeric:tabular-nums}.iris-memory #chips b{font-weight:400;color:rgba(160,200,220,.25)}
.iris-memory #scrub{position:absolute;left:50%;bottom:56px;width:min(520px,60vw);height:24px;transform:translateX(-50%);
  pointer-events:auto;cursor:ew-resize;opacity:0;transition:opacity .4s}
.iris-memory #scrub.on{opacity:1}
.iris-memory #scrub .track{position:absolute;left:0;right:0;top:12px;height:1px;background:var(--faint)}
.iris-memory #scrub .fill{position:absolute;left:0;top:12px;height:1px;background:var(--brand);box-shadow:0 0 8px var(--brand)}
.iris-memory #scrub .lbl{position:absolute;right:0;top:-4px;font-size:9.5px;color:var(--dim);letter-spacing:.06em}
.iris-memory #scrub .lbl0{position:absolute;left:0;top:-4px;font-size:9.5px;color:var(--faint)}
.iris-memory #search{position:absolute;left:0;right:0;top:0;padding:22px 16px 56px;text-align:center;opacity:0;transition:opacity .3s;pointer-events:none;
  background:linear-gradient(180deg,rgba(2,3,6,.94) 0%,rgba(2,3,6,.86) 62%,rgba(2,3,6,0) 100%)}
.iris-memory.searching #brand,.iris-memory.searching #stats,.iris-memory.searching #crumb{opacity:.12;transition:opacity .3s}
.iris-memory #search.on{opacity:1;pointer-events:auto}
.iris-memory #search input{background:transparent;border:0;border-bottom:1px solid var(--faint);color:var(--white);
  font:300 18px 'Inter Tight',sans-serif;width:min(420px,70vw);text-align:center;outline:none;padding:4px 0}
.iris-memory #search #qres{font-size:10px;color:var(--dim);margin:6px auto 0;letter-spacing:.06em;width:min(560px,86%);max-height:min(46vh,420px);overflow-y:auto;scrollbar-width:none}
.iris-memory #qres .qh{display:block;margin-bottom:8px}.iris-memory #qres .qh b{font-weight:400;color:var(--amber)}.iris-memory #qres.busy .qh{opacity:.45}
.iris-memory #qres .r{display:block;text-align:left;padding:4px 0 4px 6.2em;text-indent:-6.2em;cursor:pointer;color:var(--dim);font-size:11px;line-height:1.35;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;transition:color .15s}
.iris-memory #qres .r .kw{display:inline-block;width:6.2em;text-indent:0;color:var(--faint);letter-spacing:.14em;font-size:9.5px}
.iris-memory #qres .r .why{display:block;text-indent:0;color:var(--faint);font-size:9.5px;overflow:hidden;text-overflow:ellipsis}
.iris-memory #qres .r.on{color:var(--white)}.iris-memory #qres .r.on .kw{color:var(--brand)}.iris-memory #qres .r.on .why{color:var(--dim)}
.iris-memory #qres .r.gone .tt{opacity:.55;font-style:italic}
.iris-memory #warp{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;display:none}
.iris-memory #flash{position:absolute;inset:0;background:#fff;opacity:0;pointer-events:none}
.iris-memory /* thread rail: the session's neurons and tasks laid out in time; click one to travel there */
#rail{position:absolute;left:50%;bottom:52px;transform:translateX(-50%);width:min(680px,calc(100cqw - 56px));height:42px;pointer-events:none;opacity:0;transition:opacity .4s}
.iris-memory #rail.on{opacity:1;pointer-events:auto}
.iris-memory #rail svg{width:100%;height:28px;overflow:visible;display:block}
.iris-memory #rail .rl{font-size:11px;line-height:14px;color:#c6dae4;text-align:center;height:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-shadow:0 0 4px #000,0 0 8px #000;cursor:pointer}
.iris-memory #rail .rl:hover{color:#fff}
/* the corner lines stand above the bar, never on it */
.iris-memory:has(#rail.on) #ticker,.iris-memory:has(#rail.on) #follow,.iris-memory:has(#rail.on) #mine{transform:translateY(-42px)}.iris-memory:has(#rail.on) #ticker .line.old{display:none}
.iris-memory #rail circle,.iris-memory #rail rect{cursor:pointer}
.iris-memory #err{position:absolute;inset:0;display:none;align-items:center;justify-content:center;font-size:12px;color:var(--dim)}
.iris-memory #lenses a{white-space:nowrap}
/* NARROW (the panel, not the window: the memory often sits in a ~470 px dashboard pane) - one column, nothing overlaps */
.iris-memory{container-type:size}
@container (max-width:700px){.iris-memory #lenses{gap:14px;bottom:14px}.iris-memory #lenses a{letter-spacing:.1em}.iris-memory #hint{display:none}
  .iris-memory #stats .sum,.iris-memory #stats .det{display:none}.iris-memory #stats{right:16px}
  .iris-memory #brand,.iris-memory #local,.iris-memory #crumb{left:16px}.iris-memory #crumb{max-width:calc(100cqw - 32px)}
  .iris-memory #scrub{bottom:42px;width:calc(100cqw - 32px)}
  .iris-memory #ticker{max-width:calc(100cqw - 32px);left:16px;bottom:66px}.iris-memory #ticker .line.old{display:none}
  .iris-memory #follow{left:16px;bottom:90px}.iris-memory #mine{left:16px;bottom:108px;max-width:calc(100cqw - 32px)}}
`;

export const MEMORY_HTML = String.raw`<canvas id="gl"></canvas>
<div id="vignette"></div>
<canvas id="tissue"></canvas>
<svg id="leaders"></svg>
<div id="labels"></div>
<div id="annos"></div>
<canvas id="warp"></canvas>
<div id="hud">
  <div id="brand">IRIS <span>· MEMORY</span></div>
  <div id="local">everything here lives on this machine</div>
  <div id="crumb"></div>
  <div class="corner tl"></div><div class="corner tr"></div><div class="corner bl"></div><div class="corner br"></div>
  <div id="stats"></div>
  <div id="title"></div>
  <div id="ticker"><div class="line old"></div><div class="line"></div></div>
  <nav id="lenses"></nav>
  <div id="scrub"><span class="lbl0"></span><span class="lbl"></span><div class="track"></div><div class="fill"></div></div>
  <div id="rail"><svg></svg><div class="rl"></div></div>
  <div id="search"><input id="q" placeholder="search what IRIS remembers" autocomplete="off"><div id="qres"></div></div>
  <div id="chips" aria-label="filter the strands"></div>
  <div id="key"></div>
  <div id="help" role="dialog" aria-label="keys for this view"></div>
  <div id="coach" role="note"></div>
  <div id="hint"></div>
</div>
<div id="flash"></div>
<div id="err">This view needs WebGL2.</div>`;
