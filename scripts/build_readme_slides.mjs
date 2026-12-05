#!/usr/bin/env node
/**
 * build_readme_slides.mjs - generate the static SVG slide deck used by README.md.
 *
 * GitHub does not run JavaScript in a README, so the README cannot host the
 * interactive explainer. These SVGs are the visual assets it CAN render. Every
 * slide is data-driven and dependency-free. Run from the repository root:
 *
 *   node scripts/build_readme_slides.mjs
 *
 * Output: docs/assets/slides/NN-name.svg
 */
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(ROOT, "docs", "assets", "slides");
const W = 1000;
const H = 620;
const ACCENT = "#7fe7df";
const AMBER = "#ffbe68";
const INK = "#071319";
const INK_2 = "#0b1d25";
const PAPER = "#eef8f5";
const MUTED = "#8fb2b4";
const MONO = "Cascadia Mono, Consolas, monospace";
const SERIF = "Iowan Old Style, Palatino Linotype, Georgia, serif";

const esc = (value) => String(value)
  .replaceAll("&", "&amp;")
  .replaceAll("<", "&lt;")
  .replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;");

function wrap(text, maxChars) {
  const words = String(text).split(/\s+/).filter(Boolean);
  const lines = [];
  let line = "";
  for (const word of words) {
    const next = line ? `${line} ${word}` : word;
    if (next.length > maxChars && line) {
      lines.push(line);
      line = word;
    } else {
      line = next;
    }
  }
  if (line) lines.push(line);
  return lines;
}

function textLines(lines, x, y, lineHeight, attrs = "") {
  return `<text x="${x}" y="${y}" ${attrs}>${lines.map((line, i) =>
    `<tspan x="${x}" dy="${i === 0 ? 0 : lineHeight}">${esc(line)}</tspan>`).join("")}</text>`;
}

function box(x, y, w, h, label, color, opts = {}) {
  const lines = wrap(label, opts.chars || Math.max(12, Math.floor(w / 9.5))).slice(0, opts.lines || 3);
  const parts = [
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${opts.radius || 10}" fill="${opts.fill || INK_2}" stroke="${color}" stroke-opacity="${opts.strokeOpacity || 0.42}"/>`,
  ];
  if (opts.tag) {
    parts.push(`<text x="${x + 14}" y="${y + 20}" font-family="${MONO}" font-size="10" letter-spacing="1.2" fill="${color}">${esc(opts.tag)}</text>`);
  }
  const startY = opts.tag ? y + 46 : y + h / 2 - (lines.length - 1) * 10 + 5;
  parts.push(textLines(lines, x + w / 2, startY, 19, `text-anchor="middle" font-family="${MONO}" font-size="15" fill="${PAPER}"`));
  return parts.join("\n  ");
}

function arrow(x1, y1, x2, y2, color, label = "", dashed = false) {
  const parts = [`<path d="M${x1} ${y1} L${x2} ${y2}" stroke="${color}" stroke-opacity="0.62" stroke-width="1.5" ${dashed ? 'stroke-dasharray="5 5"' : ""} marker-end="url(#arrow)"/>`];
  if (label) {
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2 - 8;
    parts.push(`<text x="${mx}" y="${my}" text-anchor="middle" font-family="${MONO}" font-size="11" fill="${MUTED}">${esc(label)}</text>`);
  }
  return parts.join("\n  ");
}

function loop(x1, y1, x2, y2, color, label) {
  const midY = Math.max(y1, y2) + 42;
  return `<path d="M${x1} ${y1} V${midY} H${x2} V${y2}" fill="none" stroke="${color}" stroke-opacity="0.45" stroke-width="1.4" stroke-dasharray="5 5" marker-end="url(#arrow)"/>\n  <text x="${(x1 + x2) / 2}" y="${midY - 7}" text-anchor="middle" font-family="${MONO}" font-size="11" fill="${MUTED}">${esc(label)}</text>`;
}

const SLIDES = [
  {
    file: "00-overview",
    kicker: "SYSTEM VIEW",
    title: "One request. One connected system.",
    lead: "A message becomes either a direct answer or a plan of real work.",
    useCase: "Ask a quick question or request a multi-step fix.",
    significance: "Small work stays fast. Real work gets tools and evidence.",
    code: ["kernel/turn.py", "kernel/der/run.py"],
    diagram: (c) => `
      ${box(60, 285, 150, 74, "Voice or text", c, { tag: "INPUT" })}
      ${box(270, 285, 150, 74, "Turn entry", c, { tag: "ENTRY" })}
      ${box(480, 250, 180, 64, "Direct answer", c, { tag: "SIMPLE" })}
      ${box(480, 335, 180, 64, "DER plan", c, { tag: "TOOL WORK" })}
      ${box(720, 250, 220, 64, "Model reply", c, { tag: "OUTPUT" })}
      ${box(720, 335, 220, 64, "Nodes + tools + evidence", c, { tag: "OUTPUT" })}
      ${arrow(210, 322, 270, 322, c)}
      ${arrow(420, 310, 480, 282, c, "no tools")}
      ${arrow(420, 334, 480, 367, c, "tools")}
      ${arrow(660, 282, 720, 282, c)}
      ${arrow(660, 367, 720, 367, c)}
      ${loop(830, 399, 570, 399, c, "outcome returns to the plan")}
    `,
  },
  {
    file: "01-voice",
    kicker: "INPUT / OUTPUT",
    title: "Hear the request. Speak the short version.",
    lead: "The wake word opens listening. The reply stays full on screen.",
    useCase: "Ask a question while your editor has focus.",
    significance: "Hands-free use stays private because wake and STT run locally.",
    code: ["audio/voice_command.py", "kernel/surface.py"],
    diagram: (c) => `
      ${box(60, 285, 130, 74, "Wake word", c, { tag: "LOCAL" })}
      ${box(230, 285, 150, 74, "VAD + mic frames", c, { tag: "CAPTURE" })}
      ${box(420, 285, 160, 74, "Phonon-2 stream", c, { tag: "CPU" })}
      ${box(620, 285, 140, 74, "Turn entry", c, { tag: "AGENT" })}
      ${box(800, 250, 140, 64, "Full chat reply", c, { tag: "DISPLAY" })}
      ${box(800, 335, 140, 64, "Short line", c, { tag: "TTS" })}
      ${arrow(190, 322, 230, 322, c)}
      ${arrow(380, 322, 420, 322, c)}
      ${arrow(580, 322, 620, 322, c)}
      ${arrow(760, 310, 800, 282, c)}
      ${arrow(760, 334, 800, 367, c)}
      ${loop(870, 399, 490, 399, c, "interim words appear while you speak")}
    `,
  },
  {
    file: "02-memory",
    kicker: "RECALL / RECORD",
    title: "Remember what is relevant, and let it be corrected.",
    lead: "Memory supplies earlier context and keeps the outcome of this turn.",
    useCase: "Ask about a decision from an earlier conversation.",
    significance: "Continuity across sessions only helps when a wrong fact can be challenged.",
    code: ["memory/interface.py", "research_memory.py"],
    diagram: (c) => `
      ${box(60, 285, 130, 74, "New turn", c, { tag: "INPUT" })}
      ${box(240, 250, 180, 64, "Recall chunks + research", c, { tag: "BEFORE PLAN" })}
      ${box(240, 335, 180, 64, "Plan context", c, { tag: "DER" })}
      ${box(470, 285, 150, 74, "Execute + finalize", c, { tag: "WORK" })}
      ${box(670, 250, 270, 64, "Encrypted memory store", c, { tag: "RECORD" })}
      ${box(670, 335, 270, 64, "Memory surface + corrections", c, { tag: "VISIBLE" })}
      ${arrow(190, 310, 240, 282, c)}
      ${arrow(190, 334, 240, 367, c)}
      ${arrow(420, 282, 470, 310, c)}
      ${arrow(420, 367, 470, 334, c)}
      ${arrow(620, 310, 670, 282, c)}
      ${arrow(620, 334, 670, 367, c)}
      ${loop(805, 399, 330, 399, c, "corrections change future recall")}
    `,
  },
  {
    file: "03-clm",
    kicker: "CONTEXT",
    title: "Set a large result aside without losing it.",
    lead: "CLM keeps the model window useful as a long task grows.",
    useCase: "A tool reads a large document, and a later step needs its exact text.",
    significance: "The model continues without losing the original evidence.",
    code: ["context_view.py", "tool_bridge.py"],
    diagram: (c) => `
      ${box(60, 285, 140, 74, "Tool result", c, { tag: "FULL TEXT" })}
      ${box(250, 285, 150, 74, "Context view", c, { tag: "BLOCKS" })}
      ${box(450, 250, 160, 64, "Gauge", c, { tag: "TOKENS" })}
      ${box(450, 335, 160, 64, "Offload gate", c, { tag: "RULES" })}
      ${box(660, 250, 280, 64, "Placeholder + stored reference", c, { tag: "DESK NOTE" })}
      ${box(660, 335, 280, 64, "recall_memory(expand=ref)", c, { tag: "RESTORE" })}
      ${arrow(200, 322, 250, 322, c)}
      ${arrow(400, 310, 450, 282, c)}
      ${arrow(400, 334, 450, 367, c)}
      ${arrow(610, 282, 660, 282, c, "over limit")}
      ${arrow(610, 367, 660, 367, c, "needed later")}
      ${loop(800, 399, 330, 399, c, "exact bytes return to the next model call")}
    `,
  },
  {
    file: "04-workbench",
    kicker: "COMPUTATION",
    title: "Keep data in a worker, not in the prompt.",
    lead: "The Workbench holds a Python namespace for one conversation.",
    useCase: "Read twenty CSV files and return one checked total.",
    significance: "Fewer model calls, less context growth and a concrete check.",
    code: ["workbench/manager.py", "tool_bridge.py"],
    diagram: (c) => `
      ${box(60, 285, 140, 74, "Planner brief", c, { tag: "OUTPUTS + CHECK" })}
      ${box(250, 285, 150, 74, "Tool model", c, { tag: "WRITES CODE" })}
      ${box(450, 250, 180, 64, "Persistent worker", c, { tag: "NAMESPACE" })}
      ${box(450, 335, 180, 64, "Check runner", c, { tag: "NO MODEL" })}
      ${box(680, 250, 260, 64, "Digest + wb: references", c, { tag: "MODEL SEES" })}
      ${box(680, 335, 260, 64, "Repair after two failures", c, { tag: "BOUNDED" })}
      ${arrow(200, 322, 250, 322, c)}
      ${arrow(400, 310, 450, 282, c)}
      ${arrow(400, 334, 450, 367, c)}
      ${arrow(630, 282, 680, 282, c, "passed")}
      ${arrow(630, 367, 680, 367, c, "failed")}
      ${loop(810, 399, 325, 399, c, "one Brain outline, tool model runs it")}
    `,
  },
  {
    file: "05-browser",
    kicker: "TOOL FAMILY",
    title: "Use the real page. Let the user take control.",
    lead: "IRIS can open, observe, act on and read a live web page.",
    useCase: "Compare products, fill a form, or hand a CAPTCHA to the user.",
    significance: "Live work stays possible without giving web content access to the app.",
    code: ["tools/browser_tools.py", "api/browser_surface.py"],
    diagram: (c) => `
      ${box(60, 285, 130, 74, "browser_open", c, { tag: "AGENT" })}
      ${box(230, 250, 160, 64, "browser_observe", c, { tag: "MARKS" })}
      ${box(230, 335, 160, 64, "browser_act", c, { tag: "INPUT" })}
      ${box(440, 285, 150, 74, "Live Chromium page", c, { tag: "ISOLATED" })}
      ${box(640, 250, 300, 64, "Capture / guarded proxy", c, { tag: "PANEL" })}
      ${box(640, 335, 300, 64, "Pause IRIS / Resume IRIS", c, { tag: "USER CONTROL" })}
      ${arrow(190, 310, 230, 282, c)}
      ${arrow(190, 334, 230, 367, c)}
      ${arrow(390, 282, 440, 310, c)}
      ${arrow(390, 367, 440, 334, c)}
      ${arrow(590, 310, 640, 282, c)}
      ${arrow(590, 334, 640, 367, c)}
      ${loop(790, 399, 305, 399, c, "the same page returns to the agent")}
    `,
  },
  {
    file: "06-der",
    kicker: "EXECUTION",
    title: "Plan, act, verify, then keep the evidence.",
    lead: "A plan becomes dependency-aware nodes with bounded tool loops.",
    useCase: "Update three files, run the tests and report the failed check.",
    significance: "Long work stays visible and recoverable, and each result is recorded.",
    code: ["kernel/der/run.py", "node_executor.py"],
    diagram: (c) => `
      ${box(60, 285, 130, 74, "Planner", c, { tag: "GOALS" })}
      ${box(230, 285, 150, 74, "Director queue", c, { tag: "READY NODES" })}
      ${box(430, 250, 150, 64, "Reviewer", c, { tag: "BEFORE WORK" })}
      ${box(430, 335, 150, 64, "run_node", c, { tag: "TOOL LOOP" })}
      ${box(630, 250, 310, 64, "Finalize: verify + record + fragment", c, { tag: "EVIDENCE" })}
      ${box(630, 335, 310, 64, "Recovery or continuation", c, { tag: "NEXT STEP" })}
      ${arrow(190, 322, 230, 322, c)}
      ${arrow(380, 310, 430, 282, c)}
      ${arrow(380, 334, 430, 367, c)}
      ${arrow(580, 282, 630, 282, c)}
      ${arrow(580, 367, 630, 367, c)}
      ${loop(785, 399, 305, 399, c, "open work returns to the queue")}
    `,
  },
  {
    file: "07-oracle",
    kicker: "DECISION AID",
    title: "Narrow the choice. Do not write the answer.",
    lead: "d1 scores a supplied menu and returns a distribution.",
    useCase: "A step could read a file or run a test.",
    significance: "A narrow class or shortlist reduces wrong turns, while the tool model still decides.",
    code: ["tool_decision.py", "decision_backend_d1.py"],
    diagram: (c) => `
      ${box(60, 285, 130, 74, "Step frame", c, { tag: "CONTEXT" })}
      ${box(230, 285, 150, 74, "d1 question", c, { tag: ":8082" })}
      ${box(430, 250, 160, 64, "Class margin", c, { tag: "0.30 GATE" })}
      ${box(430, 335, 160, 64, "Top-k shortlist", c, { tag: "FALLBACK" })}
      ${box(640, 250, 300, 64, "Tool model picks exact tool + args", c, { tag: "FINAL PICK" })}
      ${box(640, 335, 300, 64, "Four-key gate: switch, bar, threshold, config", c, { tag: "ENFORCEMENT" })}
      ${arrow(190, 322, 230, 322, c)}
      ${arrow(380, 310, 430, 282, c)}
      ${arrow(380, 334, 430, 367, c)}
      ${arrow(590, 282, 640, 282, c)}
      ${arrow(590, 367, 640, 367, c)}
      ${loop(790, 399, 305, 399, c, "shadow rows measure before it acts")}
    `,
  },
  {
    file: "08-reply",
    kicker: "CLOSE THE LOOP",
    title: "Show the full result. Speak the useful part.",
    lead: "One exit guards labels and claims, then sends two channels.",
    useCase: "Ask for a code change and see the explanation while you hear the result.",
    significance: "Detail stays visible, speech stays short and a false success claim is stopped.",
    code: ["kernel/surface.py", "iris_gateway.py"],
    diagram: (c) => `
      ${box(60, 285, 130, 74, "Step results", c, { tag: "EVIDENCE" })}
      ${box(230, 285, 150, 74, "Synthesis", c, { tag: "REPLY" })}
      ${box(430, 250, 160, 64, "Reply guard", c, { tag: "LABELS + CLAIMS" })}
      ${box(430, 335, 160, 64, "turn.end", c, { tag: "ONE EXIT" })}
      ${box(640, 250, 300, 64, "Chat: full text + artifacts", c, { tag: "DISPLAY" })}
      ${box(640, 335, 300, 64, "TTS: short spoken line", c, { tag: "AUDIO" })}
      ${arrow(190, 322, 230, 322, c)}
      ${arrow(380, 310, 430, 282, c)}
      ${arrow(380, 334, 430, 367, c)}
      ${arrow(590, 282, 640, 282, c)}
      ${arrow(590, 367, 640, 367, c)}
      ${loop(790, 399, 125, 399, c, "persisted turn becomes memory for the next request")}
    `,
  },
];

function render(slide, index) {
  const color = index % 2 ? AMBER : ACCENT;
  const titleLines = wrap(slide.title, 36).slice(0, 2);
  const leadLines = wrap(slide.lead, 76).slice(0, 2);
  const useLines = wrap(slide.useCase, 39).slice(0, 4);
  const whyLines = wrap(slide.significance, 39).slice(0, 4);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="title desc">
  <title id="title">Slide ${index + 1} of ${SLIDES.length}: ${esc(slide.title)}</title>
  <desc id="desc">${esc(slide.lead)} ${esc(slide.useCase)} ${esc(slide.significance)}</desc>
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="${INK_2}"/>
      <stop offset="0.65" stop-color="${INK}"/>
      <stop offset="1" stop-color="#041015"/>
    </linearGradient>
    <radialGradient id="glow" cx="0.9" cy="0.15" r="0.7">
      <stop offset="0" stop-color="${color}" stop-opacity="0.12"/>
      <stop offset="1" stop-color="${color}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="grid" width="48" height="48" patternUnits="userSpaceOnUse">
      <path d="M48 0H0V48" fill="none" stroke="${ACCENT}" stroke-opacity="0.07" stroke-width="1"/>
    </pattern>
    <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="5" markerHeight="5" orient="auto">
      <path d="M0 0L8 4L0 8z" fill="${color}" fill-opacity="0.65"/>
    </marker>
  </defs>
  <rect width="${W}" height="${H}" fill="url(#bg)"/>
  <rect width="${W}" height="${H}" fill="url(#grid)"/>
  <rect width="${W}" height="${H}" fill="url(#glow)"/>
  <path d="M0 92H1000M0 560H1000" stroke="${ACCENT}" stroke-opacity="0.13"/>
  <path d="M60 32v20M60 32h20M940 32v20M940 32h-20" stroke="${color}" stroke-opacity="0.55" stroke-width="1"/>

  <text x="60" y="55" font-family="${MONO}" font-size="10.5" letter-spacing="2.4" fill="${MUTED}">IRIS / CORE FEATURES</text>
  <text x="940" y="55" text-anchor="end" font-family="${MONO}" font-size="12" letter-spacing="1.5" fill="${color}">${String(index + 1).padStart(2, "0")} / ${String(SLIDES.length).padStart(2, "0")}</text>

  <text x="60" y="120" font-family="${MONO}" font-size="11" letter-spacing="2.1" fill="${color}">${esc(slide.kicker)}</text>
  ${textLines(titleLines, 60, 165, 42, `font-family="${SERIF}" font-size="38" fill="${PAPER}"`)}
  ${textLines(leadLines, 60, 238, 20, `font-family="${SERIF}" font-size="17" fill="${MUTED}"`)}

  ${slide.diagram(color)}

  <g>
    <rect x="60" y="410" width="430" height="135" rx="12" fill="${INK_2}" fill-opacity="0.78" stroke="${color}" stroke-opacity="0.3"/>
    <rect x="60" y="410" width="4" height="135" rx="2" fill="${color}"/>
    <text x="82" y="438" font-family="${MONO}" font-size="11" letter-spacing="1.8" fill="${color}">USE CASE</text>
    ${textLines(useLines, 82, 468, 23, `font-family="${MONO}" font-size="18" fill="${PAPER}"`)}
  </g>
  <g>
    <rect x="510" y="410" width="430" height="135" rx="12" fill="${INK_2}" fill-opacity="0.78" stroke="${color}" stroke-opacity="0.3"/>
    <rect x="510" y="410" width="4" height="135" rx="2" fill="${color}"/>
    <text x="532" y="438" font-family="${MONO}" font-size="11" letter-spacing="1.8" fill="${color}">WHY IT MATTERS</text>
    ${textLines(whyLines, 532, 468, 23, `font-family="${MONO}" font-size="18" fill="${PAPER}"`)}
  </g>

  <text x="60" y="581" font-family="${MONO}" font-size="10.5" letter-spacing="1.3" fill="${MUTED}">SOURCE</text>
  ${slide.code.map((code, i) => `<text x="${125 + i * 230}" y="581" font-family="${MONO}" font-size="11" fill="${ACCENT}" fill-opacity="0.72">${esc(code)}</text>`).join("\n  ")}
  <text x="940" y="581" text-anchor="end" font-family="${MONO}" font-size="10.5" letter-spacing="1" fill="${MUTED}">STATIC SLIDE / FULL DETAIL IN README</text>
  <text x="60" y="604" font-family="${MONO}" font-size="10.5" fill="${MUTED}" fill-opacity="0.72">Generated by scripts/build_readme_slides.mjs. The diagram is a reading aid, not a strict sequence.</text>
</svg>
`;
}

rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });
SLIDES.forEach((slide, index) => {
  const target = path.join(OUT, `${slide.file}.svg`);
  writeFileSync(target, render(slide, index), "utf8");
  console.log(`[readme-slides] ${path.relative(ROOT, target)}`);
});
console.log(`[readme-slides] ${SLIDES.length} slides written to ${path.relative(ROOT, OUT)}`);
