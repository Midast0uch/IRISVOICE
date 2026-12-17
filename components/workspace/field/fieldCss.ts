/**
 * The field's style, ported from the approved concept v2
 * (docs/Design/workspace-hub-2026-12-06/iris-workspace-field-v2.html, D16), scoped
 * under .iris-field-root. Injected once by WorkspaceHub as a <style> element so it
 * needs no Tailwind recompile (public/globals.css is a prebuilt file).
 * Brand hues come from --b1..--b3, set on .iris-dash from the user's palette.
 */
export const FIELD_CSS = `
.iris-field-root{--ink:#04050c;--ink-2:#080a16;--ink-3:#0e1122;--ink-4:#141831;--hair:rgba(160,190,255,.09);--hair-2:rgba(160,190,255,.17);--hair-3:rgba(160,190,255,.28);
  --fg:#e6e9f2;--muted:#8a92a8;--faint:rgba(230,233,242,.4);--run:#f2c14e;--ok:#5fcf98;--bad:#ff7a6e;--peer:#c69bff;
  --mono:"JetBrains Mono",ui-monospace,Consolas,monospace;--sans:"Inter Tight","Space Grotesk",system-ui,sans-serif;--voice:"Newsreader",Georgia,serif;
  position:relative;width:100%;height:100%;display:flex;flex-direction:column;background:var(--ink);color:var(--fg);font:14px/1.5 var(--sans);border-radius:12px;overflow:hidden;border:1px solid var(--hair);isolation:isolate}
.iris-field-root button{font:inherit;color:inherit;background:none;border:0;cursor:pointer;padding:0}
.iris-field-root :focus-visible{outline:1px solid var(--b1);outline-offset:2px}
.ifr-head{position:relative;height:44px;flex:none;display:flex;align-items:center;gap:10px;padding:0 12px;border-bottom:1px solid var(--hair);z-index:40;background:var(--ink)}
.ifr-proj{display:flex;align-items:center;gap:6px;min-width:0}
.ifr-proj select{background:var(--ink-2);color:var(--fg);border:1px solid var(--hair-2);border-radius:8px;font:500 13px var(--sans);padding:4px 8px;max-width:220px}
.ifr-proj small{font:10px var(--mono);color:var(--faint);white-space:nowrap}
.ifr-save{font:10.5px var(--mono);color:var(--faint);display:flex;align-items:center;gap:6px;white-space:nowrap}
.ifr-save i{width:6px;height:6px;border-radius:50%;background:var(--ok)}
.ifr-save[data-s=saving] i{background:var(--run)} .ifr-save[data-s=not_saved] i,.ifr-save[data-s=offline] i{background:var(--bad)}
.ifr-now{font:italic 12px var(--voice);color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:360px}
.ifr-hicon{font:12px var(--mono);color:var(--muted);padding:5px 8px;border-radius:8px;white-space:nowrap}
.ifr-hicon:hover:not(:disabled){color:var(--fg);background:var(--ink-3)}
.ifr-hicon:disabled{opacity:.35;cursor:default}
.ifr-body{position:relative;flex:1;min-height:0;display:flex}
.ifr-stage{position:relative;flex:1;min-width:0}
.ifr-field{position:absolute;inset:0;cursor:grab;touch-action:none;overflow:hidden;outline:none;background:radial-gradient(120% 90% at 55% 40%,transparent 55%,rgba(0,0,0,.55)),var(--ink)}
.ifr-field.panning{cursor:grabbing}
.ifr-field canvas.layer{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.ifr-world{position:absolute;left:0;top:0;transform-origin:0 0;will-change:transform}
.ifr-region{position:absolute;border-radius:28px;pointer-events:none}
.ifr-region .rt{position:absolute;left:22px;top:16px;font:600 11px/1 var(--mono);letter-spacing:.2em;text-transform:uppercase;color:var(--faint);display:flex;gap:10px;align-items:center;white-space:nowrap}
.ifr-region .rt::before{content:"";width:18px;height:1px;background:var(--hair-3)}
.ifr-region .rt span{letter-spacing:.04em;text-transform:none;font-weight:400;opacity:.7}
.ifr-region.hot .rt{color:var(--b1)}
.z-far .ifr-region .rt .note{display:none}
.z-far .ifr-region .rt{letter-spacing:.12em;font-size:calc(13px * var(--inv,1));top:calc(48px - 15px * var(--inv,1));color:var(--fg)} .z-far .ifr-region .rt span{font-size:calc(11px * var(--inv,1))}
.ifr-plate{position:absolute;border-radius:14px;background:linear-gradient(180deg,color-mix(in oklab,var(--ink-3) 88%,transparent),color-mix(in oklab,var(--ink-2) 96%,transparent));
  border:1px solid var(--hair);box-shadow:inset 0 1px 0 rgba(200,220,255,.05);transition:opacity .35s,filter .35s,border-color .25s,box-shadow .3s;display:flex;flex-direction:column;outline:none}
.ifr-plate.glide{transition:left .9s cubic-bezier(.3,.7,.2,1),top .9s cubic-bezier(.3,.7,.2,1),opacity .35s,filter .35s,border-color .25s}
.ifr-plate:hover,.ifr-plate:focus-within{border-color:var(--hair-2)}
.ifr-plate.sel{border-color:color-mix(in oklab,var(--b1) 50%,transparent)}
.ifr-plate.inside{border-color:color-mix(in oklab,var(--b1) 75%,transparent);box-shadow:0 0 0 1px color-mix(in oklab,var(--b1) 30%,transparent)}
.ifr-plate.held,.ifr-plate.dragging{border-color:color-mix(in oklab,var(--b1) 70%,transparent);box-shadow:inset 0 1px 0 rgba(200,220,255,.08),0 0 0 1px color-mix(in oklab,var(--b1) 25%,transparent),0 18px 60px -20px color-mix(in oklab,var(--b1) 45%,transparent);z-index:5}
/* The perimeter identifies the medium. The centre bead carries workflow status. */
.ifr-plate{--trace:var(--b1);--rim:color-mix(in oklab,var(--trace) 48%,var(--ink-4))}
.ifr-plate:is([data-kind=code],[data-kind=diff],[data-kind=terminal]){--trace:#79bdff}
.ifr-plate:is([data-kind=image],[data-kind=diagram]){--trace:#c296ff}
.ifr-plate:is([data-kind=video],[data-kind=animation]){--trace:#fa97bc}
.ifr-plate:is([data-kind=cad],[data-kind=model3d]){--trace:#80a0ff}
.ifr-plate[data-kind=audio]{--trace:#61d7c6}
.ifr-plate[data-kind=page]{--trace:#6ed3ff}
.ifr-plate:is([data-kind=document],[data-kind=note],[data-kind=pdf],[data-kind=file]){--trace:#c0c7e1}
.ifr-plate[data-kind=data]{--trace:#a7d889}
.ifr-plate[data-kind=task]{--trace:#efbe82}
.ifr-plate[data-kind]{border-color:var(--rim)}
.ifr-plate[data-kind]:is(.sel,.inside,.held,.dragging,:focus-within,:hover){
  border-color:color-mix(in oklab,var(--trace) 72%,var(--ink-4))}
.ifr-plate[data-kind]:is(.sel,.inside){box-shadow:0 0 0 1px color-mix(in oklab,var(--trace) 20%,transparent),0 0 24px color-mix(in oklab,var(--trace) 7%,transparent)}
.ifr-plate>.ifr-ph :is(.g,.kd){color:color-mix(in oklab,var(--trace) 82%,var(--fg))}
.ifr-plate>.ifr-ph .by{color:var(--muted)}
.ifr-trace{position:absolute;top:-.5px;left:-.5px;width:calc(100% + 1px);height:calc(100% + 1px);overflow:visible;pointer-events:none;fill:none;stroke:var(--trace);stroke-width:1.5;stroke-linecap:round;stroke-dasharray:4 96;stroke-dashoffset:1.8;opacity:.8}
.ifr-plate:is(:hover,.sel,.inside)>.ifr-trace{opacity:1;stroke-width:2}
.ifr-plate:is(.working,[data-st=work])>.ifr-trace{stroke-dasharray:12 88;stroke-width:2;opacity:1;animation:ifr-perimeter 4s linear infinite}
@keyframes ifr-perimeter{to{stroke-dashoffset:-98.2}}
.ifr-field.spot .ifr-plate:not(.sel):not(.inside){opacity:.3;filter:saturate(.6) blur(2px)}
.ifr-field.filtered .ifr-plate.dim{opacity:.22}
.ifr-pedge{position:absolute;left:16px;right:16px;top:-1px;height:1px;display:flex;align-items:center;pointer-events:none}
.ifr-pedge i{flex:1;height:1px;background:linear-gradient(90deg,transparent,var(--hair-3))}
.ifr-pedge i:last-child{background:linear-gradient(90deg,var(--hair-3),transparent)}
.ifr-pedge b{width:22px;height:9px;display:grid;place-items:center}
.ifr-pedge b::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--st,var(--muted));box-shadow:0 0 8px 1px var(--st,transparent)}
.ifr-plate[data-st=work]{--st:var(--b1)} .ifr-plate[data-st=review]{--st:var(--run)} .ifr-plate[data-st=done]{--st:#dfe8ff} .ifr-plate[data-st=fail]{--st:var(--bad)}
.ifr-plate[data-st=work] .ifr-pedge b::before{animation:ifr-pulse 1.8s ease-in-out infinite}
@keyframes ifr-pulse{50%{box-shadow:0 0 14px 4px var(--b1)}}
.ifr-ph{display:flex;align-items:center;gap:8px;padding:11px 10px 7px 14px;cursor:grab;user-select:none;min-height:38px}
.dragging .ifr-ph{cursor:grabbing}
.ifr-ph .g{font:13px var(--mono);color:var(--b1);width:16px;text-align:center;flex:none}
.ifr-ph .ti{font:500 13.5px/1.2 var(--sans);color:var(--fg);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.ifr-ph .kd{font:600 9.5px/1 var(--mono);letter-spacing:.14em;text-transform:uppercase;color:var(--faint);white-space:nowrap}
.ifr-ph .by{font:10px var(--mono);color:var(--faint);white-space:nowrap}
.ifr-amb{width:6px;height:6px;border-radius:50%;background:var(--run);flex:none}
.ifr-ctl{display:flex;gap:2px;margin-left:auto;opacity:0;transition:opacity .2s;flex:none}
.ifr-plate:hover .ifr-ctl,.ifr-plate:focus-within .ifr-ctl,.ifr-plate.sel .ifr-ctl,.ifr-plate.inside .ifr-ctl{opacity:1}
.ifr-ctl button{min-width:24px;height:24px;border-radius:7px;font:12px/24px var(--mono);color:var(--muted);text-align:center}
.ifr-ctl button:hover{background:var(--ink-4);color:var(--fg)}
.ifr-pb{padding:0 14px 14px;font-size:12.5px;flex:1;min-height:0;overflow:hidden;position:relative}
.ifr-plate.inside .ifr-pb{overflow:auto}
.ifr-rz{position:absolute;right:3px;bottom:3px;width:14px;height:14px;cursor:nwse-resize;opacity:0;background:linear-gradient(135deg,transparent 50%,var(--hair-3) 50%,transparent 62%,var(--hair-3) 62%,transparent 74%)}
.ifr-plate:hover .ifr-rz{opacity:1}
.ifr-plate.folded{border-radius:999px;height:auto!important}
.ifr-plate.folded .ifr-pb,.ifr-plate.folded .ifr-rz,.ifr-plate.folded .by{display:none}
.ifr-plate.folded .ifr-ph{padding:8px 10px 8px 14px}
.ifr-cnt{font:10px var(--mono);color:var(--muted);border:1px solid var(--hair-2);border-radius:999px;padding:2px 7px;white-space:nowrap}
.ifr-plate.ghost{background:transparent;border:1px dashed var(--hair-3);box-shadow:none}
.ifr-plate.ghost>*:not(.ifr-ghostmsg){visibility:hidden}
.ifr-ghostmsg{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:10px;font:12px var(--mono);color:var(--muted);text-align:center}
.ifr-ghostmsg button{font:11px var(--mono);color:var(--fg);border:1px solid var(--hair-3);border-radius:999px;padding:7px 12px}
.ifr-farlab{position:absolute;inset:0;display:none;align-items:center;justify-content:center;flex-direction:column;gap:calc(4px * var(--inv,1));font:500 calc(15px * var(--inv,1))/1.1 var(--sans);text-align:center;padding:10px;pointer-events:none;overflow:hidden;word-break:break-word}
.ifr-farlab small{font:400 calc(11px * var(--inv,1)) var(--mono);color:var(--muted)}
.z-far .ifr-plate:not(.folded):not(.ghost) .ifr-farlab{display:flex}
.z-far .ifr-plate:not(.folded) .ifr-ph,.z-far .ifr-plate:not(.folded) .ifr-pb{visibility:hidden}
.ifr-code{font:11.5px/1.7 var(--mono);color:#b9c1d6;white-space:pre;overflow:hidden;margin:0}
.ifr-code .a{color:var(--ok)} .ifr-code .d{color:var(--bad)} .ifr-code .ln{display:inline-block;width:26px;color:var(--faint);opacity:.6;user-select:none}
.ifr-markdown{white-space:normal;overflow-wrap:anywhere;line-height:1.5;font-family:var(--sans)}
.ifr-markdown :is(h1,h2,h3,h4,h5,h6){font-weight:650;margin:.45em 0;font-size:1.12em}
.ifr-markdown h1{font-size:1.42em}.ifr-markdown h2{font-size:1.25em}
.ifr-markdown :is(p,pre,ul,ol,table){margin:0 0 .65em}
.ifr-markdown ul{list-style:disc;padding-left:1.4em}.ifr-markdown ol{list-style:decimal;padding-left:1.4em}
.ifr-markdown pre{white-space:pre-wrap}.ifr-markdown :is(td,th){padding:.2em .45em;border:1px solid var(--hair-3)}
.ifr-text{font:12.5px/1.55 var(--sans);color:#c9cfdd;white-space:pre-wrap;overflow:hidden}
.ifr-voice{font:16px/1.4 var(--voice);color:var(--fg);white-space:pre-wrap}
.ifr-ap{position:absolute;width:16px;height:16px;border-radius:50%;display:grid;place-items:center;cursor:pointer;z-index:2}
.ifr-ap::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--fg);box-shadow:0 0 10px 3px color-mix(in oklab,var(--b1) 70%,transparent)}
.ifr-ap[data-state=answered]::before{background:var(--b1)} .ifr-ap[data-state=resolved]::before{opacity:.4;box-shadow:none}
.ifr-ap::after{content:"";position:absolute;inset:0;border-radius:50%;border:1px solid color-mix(in oklab,var(--b1) 60%,transparent);animation:ifr-ring 2.8s ease-out infinite}
@keyframes ifr-ring{from{transform:scale(.6);opacity:1}to{transform:scale(2.2);opacity:0}}
.ifr-chips{display:flex;flex-wrap:wrap;gap:5px}
.ifr-chip{font:10.5px/1 var(--mono);color:var(--muted);padding:6px 8px;border:1px solid var(--hair);border-radius:7px;white-space:nowrap}
.ifr-chip:hover{color:var(--fg);border-color:var(--hair-3)}
.ifr-kv{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;font:11px var(--mono);color:var(--muted)} .ifr-kv b{font-weight:400;color:var(--fg)}
.ifr-progress{position:absolute;left:14px;right:14px;bottom:8px;height:2px;border-radius:2px;background:var(--ink-4);overflow:hidden}
.ifr-progress i{position:absolute;inset:0;width:40%;background:var(--b1);animation:ifr-load 1.2s ease-in-out infinite}
@keyframes ifr-load{from{transform:translateX(-100%)}to{transform:translateX(250%)}}
.ifr-err{font:11.5px var(--mono);color:var(--bad);display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.ifr-err button{font:11px var(--mono);color:var(--fg);border:1px solid var(--hair-3);border-radius:999px;padding:4px 10px}
.ifr-keel{width:212px;flex:none;border-right:1px solid var(--hair);background:var(--ink);display:flex;flex-direction:column;overflow:auto;z-index:20}
.ifr-keel.strip{width:44px}
.ifr-ksec{border-bottom:1px solid var(--hair)}
.ifr-ksec>button{width:100%;display:flex;align-items:center;gap:8px;padding:10px 12px;font:600 10px var(--mono);letter-spacing:.14em;text-transform:uppercase;color:var(--faint);text-align:left}
.ifr-ksec>button:hover{color:var(--fg)}
.ifr-ksec>button .n{margin-left:auto;font-weight:400;letter-spacing:0;color:var(--muted)}
.ifr-ksec>button .light{width:6px;height:6px;border-radius:50%;background:var(--muted)}
.ifr-ksec ul{list-style:none;margin:0;padding:0 0 8px}
.ifr-kitem{display:flex;gap:10px;align-items:flex-start;width:100%;padding:6px 12px;text-align:left;border-radius:0 10px 10px 0;font-size:12.5px}
.ifr-kitem:hover,.ifr-kitem:focus-visible{background:var(--ink-3)}
.ifr-kitem small{display:block;font:10px var(--mono);color:var(--faint)}
.ifr-bead{width:11px;height:11px;flex:none;margin-top:4px;border-radius:50%;background:rgba(138,146,168,.35)}
.ifr-bead[data-s=in_progress]{background:var(--b1);box-shadow:0 0 12px 2px color-mix(in oklab,var(--b1) 60%,transparent)}
.ifr-bead[data-s=review]{background:var(--run)}
.ifr-bead[data-s=learned]{border-radius:2px;transform:rotate(45deg) scale(.85);background:#dfe8ff}
.ifr-kempty{padding:4px 12px 10px;font:italic 12px var(--voice);color:var(--muted)}
.ifr-dock-drop{outline:1px dashed var(--b1);outline-offset:-3px}
.ifr-zoom{position:absolute;left:12px;bottom:14px;z-index:25;display:flex;gap:4px;font:10px var(--mono);color:var(--faint);letter-spacing:.1em;text-transform:uppercase}
.ifr-zoom button{padding:5px 8px;border-radius:7px;border:1px solid transparent;min-height:24px}
.ifr-zoom button.on{color:var(--fg);border-color:var(--hair-2)}
.ifr-hint{position:absolute;left:14px;top:10px;z-index:22;font:10.5px var(--mono);color:var(--faint);display:flex;gap:14px;pointer-events:none}
.ifr-hint b{font-weight:400;color:var(--muted)}
.ifr-hint-state{background:color-mix(in oklab,var(--ink-2) 92%,transparent);border:1px solid var(--hair-2);border-radius:999px;padding:4px 10px;color:var(--fg)}
.ifr-map{position:absolute;right:14px;bottom:14px;z-index:25;width:210px;height:124px;border:1px solid var(--hair-2);border-radius:12px;background:color-mix(in oklab,var(--ink-2) 92%,transparent);overflow:hidden;cursor:pointer}
.ifr-map canvas{width:100%;height:100%;display:block}
.ifr-map span{position:absolute;left:8px;top:6px;font:9px var(--mono);letter-spacing:.14em;text-transform:uppercase;color:var(--faint)}
.ifr-toast{position:absolute;left:50%;top:12px;transform:translate(-50%,-8px);opacity:0;transition:.3s;z-index:45;display:flex;gap:12px;align-items:center;font:12px var(--mono);color:var(--fg);background:var(--ink-2);border:1px solid var(--hair-2);border-radius:999px;padding:7px 8px 7px 14px;pointer-events:none}
.ifr-toast.show{opacity:1;transform:translate(-50%,0);pointer-events:auto}
.ifr-toast button{font:11px var(--mono);color:var(--b1);border:1px solid color-mix(in oklab,var(--b1) 40%,transparent);border-radius:999px;padding:4px 10px}
.ifr-narr{position:absolute;z-index:35;pointer-events:none;font:italic 14px/1.3 var(--voice);color:var(--fg);background:color-mix(in oklab,var(--ink-2) 85%,transparent);border:1px solid color-mix(in oklab,var(--b1) 30%,transparent);border-radius:10px;padding:6px 10px;white-space:nowrap}
.ifr-guide{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;z-index:24;pointer-events:none}
.ifr-guide>div{pointer-events:auto;max-width:440px;border:1px solid var(--hair-2);border-radius:14px;background:color-mix(in oklab,var(--ink-2) 94%,transparent);padding:18px 20px}
.ifr-guide h3{margin:0 0 6px;font:400 22px var(--voice)}
.ifr-guide p{margin:0 0 10px;color:var(--muted);font-size:13px}
.ifr-guide ul{margin:0 0 12px;padding-left:18px;color:var(--muted);font-size:13px}
.ifr-guide b{color:var(--fg);font-weight:500}
.ifr-fill{position:absolute;inset:0;z-index:30;background:var(--ink);display:flex;flex-direction:column}
/* Fill follows its container even when resizing only updates the board's size ref. */
.ifr-fill .ifr-plate{width:100%!important;height:100%!important}
.ifr-find{position:absolute;left:50%;top:56px;transform:translateX(-50%);z-index:46;width:min(520px,80%);background:var(--ink-2);border:1px solid var(--hair-3);border-radius:12px;overflow:hidden}
.ifr-find input{width:100%;background:transparent;border:0;outline:0;color:var(--fg);font:14px var(--sans);padding:12px 14px;border-bottom:1px solid var(--hair)}
.ifr-find button{display:flex;gap:10px;width:100%;padding:8px 14px;text-align:left;font-size:13px}
.ifr-find button[aria-selected=true],.ifr-find button:hover{background:var(--ink-3)}
.ifr-find small{font:10px var(--mono);color:var(--faint)}
.ifr-pointer{position:absolute;z-index:60;pointer-events:none;transform:scale(var(--inv,1));transform-origin:0 0;transition:left .85s cubic-bezier(.45,.05,.2,1),top .85s cubic-bezier(.45,.05,.2,1);filter:drop-shadow(0 4px 10px rgba(0,0,0,.55))}
.ifr-pointer i{position:absolute;left:-14px;top:-14px;width:30px;height:30px;border-radius:50%;border:2px solid var(--b1);animation:ifr-click .55s ease-out forwards}
@keyframes ifr-click{from{transform:scale(.3);opacity:1}to{transform:scale(1.6);opacity:0}}
.stage-clean .ifr-head,.stage-clean .ifr-hint,.stage-clean .ifr-toast{display:none!important}
/* B22 (2026-12-09): the side panel (threads, plan, "IRIS replied") was in every frame of the film. On a clean stage keel=false removes it: the frame is the field. */
.stage-clean .ifr-keel.strip{display:none!important}
.ifr-marquee{position:absolute;border:1px solid color-mix(in oklab,var(--b1) 60%,transparent);background:color-mix(in oklab,var(--b1) 8%,transparent);pointer-events:none;z-index:6}
.ifr-lens{position:absolute;top:0;right:0;bottom:0;width:340px;background:var(--ink-2);border-left:1px solid var(--hair);z-index:32;display:flex;flex-direction:column}
.ifr-lens header{padding:14px 16px 10px;border-bottom:1px solid var(--hair);display:flex;gap:10px;align-items:flex-start}
.ifr-lens .thread{flex:1;overflow:auto;padding:14px 16px;display:flex;flex-direction:column;gap:12px}
.ifr-msg .who{font:10px var(--mono);color:var(--faint);margin-bottom:3px}
.ifr-msg.agent .body{font:15px/1.5 var(--voice)} .ifr-msg.agent .who{color:var(--b1)}
.ifr-lens footer{padding:10px 16px;border-top:1px solid var(--hair);display:flex;flex-direction:column;gap:8px}
.ifr-lens textarea{width:100%;min-height:60px;resize:vertical;background:var(--ink);border:1px solid var(--hair-2);border-radius:10px;padding:8px 10px;color:var(--fg);font:13px var(--sans)}
.ifr-lens .row{display:flex;gap:8px;justify-content:flex-end}
.ifr-lens .row button{font:11px var(--mono);border:1px solid var(--hair-3);border-radius:999px;padding:5px 11px}
.ifr-lens .row button.primary{border-color:var(--b1);color:var(--b1)}
.ifr-offline{font:11px var(--mono);color:var(--bad)}
@media (prefers-reduced-motion:reduce){.iris-field-root *{animation:none!important;transition:none!important}}
`
