#!/usr/bin/env node
/**
 * build_readme_slideshow.mjs - one animated SVG containing six detailed slides.
 *
 * GitHub renders SVG images but does not run JavaScript in a README. CSS
 * keyframes inside an SVG DO animate when the SVG is opened directly, and the
 * first frame remains a complete static slide when animation is unavailable.
 *
 * Run from the repository root:
 *   node scripts/build_readme_slideshow.mjs
 *
 * Output: docs/assets/iris-core-features-slideshow.svg
 */
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(ROOT, "docs", "assets");
const TARGET = path.join(OUT, "iris-core-features-slideshow.svg");
const W = 1200;
const H = 760;
const SLIDE_SECONDS = 7;
const FADE_SECONDS = 0.9;
const TOTAL = SLIDE_SECONDS * 8;

const C = {
  cyan: "#7fe7df",
  amber: "#ffbe68",
  coral: "#ff8f7a",
  mint: "#9be8b4",
  ink: "#071319",
  ink2: "#0b1d25",
  ink3: "#102c35",
  paper: "#eef8f5",
  muted: "#8fb2b4",
  mono: "Cascadia Mono, Consolas, monospace",
  serif: "Iowan Old Style, Palatino Linotype, Georgia, serif",
};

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

function lines(text, x, y, maxChars, lineHeight, attrs) {
  const parts = wrap(text, maxChars).slice(0, 5);
  return `<text x="${x}" y="${y}" ${attrs}>${parts.map((part, i) =>
    `<tspan x="${x}" dy="${i === 0 ? 0 : lineHeight}">${esc(part)}</tspan>`).join("")}</text>`;
}

function panel(x, y, w, h, title, body, color, tag = "") {
  return `<g>
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="14" fill="${C.ink2}" fill-opacity="0.92" stroke="${color}" stroke-opacity="0.34"/>
    <rect x="${x}" y="${y}" width="5" height="${h}" rx="2.5" fill="${color}"/>
    ${tag ? `<text x="${x + 20}" y="${y + 28}" font-family="${C.mono}" font-size="11" letter-spacing="1.6" fill="${color}">${esc(tag)}</text>` : ""}
    <text x="${x + 20}" y="${y + (tag ? 58 : 38)}" font-family="${C.serif}" font-size="22" fill="${C.paper}">${esc(title)}</text>
    ${lines(body, x + 20, y + (tag ? 88 : 68), Math.floor(w / 10), 24, `font-family="${C.mono}" font-size="15" fill="${C.muted}"`)}
  </g>`;
}

function node(x, y, r, label, color, number) {
  return `<g>
    <circle cx="${x}" cy="${y}" r="${r}" fill="${C.ink2}" stroke="${color}" stroke-opacity="0.55" stroke-width="1.5"/>
    <circle cx="${x}" cy="${y}" r="${r - 8}" fill="none" stroke="${color}" stroke-opacity="0.16" stroke-dasharray="3 5"/>
    <text x="${x}" y="${y - 2}" text-anchor="middle" font-family="${C.mono}" font-size="13" fill="${color}">${number}</text>
    <text x="${x}" y="${y + 18}" text-anchor="middle" font-family="${C.mono}" font-size="12" fill="${C.paper}">${esc(label)}</text>
  </g>`;
}

function edge(x1, y1, x2, y2, color, label = "", dashed = false) {
  return `<g>
    <path d="M${x1} ${y1} L${x2} ${y2}" stroke="${color}" stroke-opacity="0.55" stroke-width="1.6" ${dashed ? 'stroke-dasharray="6 6"' : ""} marker-end="url(#arrow-${color === C.amber ? "amber" : "cyan"})"/>
    ${label ? `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 10}" text-anchor="middle" font-family="${C.mono}" font-size="12" fill="${C.muted}">${esc(label)}</text>` : ""}
  </g>`;
}

function chip(x, y, text, color) {
  const w = Math.max(120, text.length * 9 + 28);
  return `<g>
    <rect x="${x}" y="${y}" width="${w}" height="34" rx="17" fill="${C.ink2}" stroke="${color}" stroke-opacity="0.4"/>
    <text x="${x + w / 2}" y="${y + 22}" text-anchor="middle" font-family="${C.mono}" font-size="13" fill="${color}">${esc(text)}</text>
  </g>`;
}

function header(index, kicker, title, lead, color) {
  return `<text x="70" y="62" font-family="${C.mono}" font-size="12" letter-spacing="2.6" fill="${C.muted}">IRIS VOICE / CORE FEATURES</text>
  <text x="1130" y="62" text-anchor="end" font-family="${C.mono}" font-size="14" letter-spacing="1.6" fill="${color}">${String(index + 1).padStart(2, "0")} / 08</text>
  <text x="70" y="126" font-family="${C.mono}" font-size="12" letter-spacing="2.2" fill="${color}">${esc(kicker)}</text>
  <text x="70" y="180" font-family="${C.serif}" font-size="46" fill="${C.paper}">${esc(title)}</text>
  <text x="70" y="218" font-family="${C.serif}" font-size="19" fill="${C.muted}">${esc(lead)}</text>
  <path d="M70 244H1130" stroke="${C.cyan}" stroke-opacity="0.16"/>`;
}

function footer(color) {
  return `<text x="70" y="722" font-family="${C.mono}" font-size="11" fill="${C.muted}" fill-opacity="0.75">Animated SVG. The first slide is the static fallback. Full detail is in README.md.</text>
  <text x="1130" y="722" text-anchor="end" font-family="${C.mono}" font-size="11" fill="${color}" fill-opacity="0.8">AUTOPLAY / ${SLIDE_SECONDS}s PER SLIDE</text>`;
}

const slides = [
  {
    kicker: "VOICE + ROUTING",
    title: "From a spoken request to the right path",
    lead: "The first decision is not what to answer. It is how much machinery the request needs.",
    color: C.cyan,
    body: () => `
      ${node(150, 360, 48, "Wake", C.cyan, "01")}
      ${node(330, 360, 48, "Speech", C.cyan, "02")}
      ${node(510, 360, 48, "Turn", C.cyan, "03")}
      ${node(700, 310, 52, "Direct", C.mint, "04")}
      ${node(700, 430, 52, "DER", C.amber, "05")}
      ${node(930, 360, 52, "Reply", C.cyan, "06")}
      ${edge(198, 360, 282, 360, C.cyan, "local")}
      ${edge(378, 360, 462, 360, C.cyan, "stream")}
      ${edge(558, 348, 648, 320, C.mint, "simple")}
      ${edge(558, 372, 648, 420, C.amber, "tool work")}
      ${edge(752, 310, 878, 350, C.mint)}
      ${edge(752, 430, 878, 370, C.amber)}
      ${chip(90, 500, "Violawake", C.cyan)}
      ${chip(250, 500, "Phonon-2", C.cyan)}
      ${chip(410, 500, "Routing gate", C.amber)}
      ${chip(590, 500, "InferenceRouter", C.cyan)}
      ${panel(70, 560, 1060, 130, "Why it matters", "A greeting should not pay for a tool loop. A coding task should not be answered from guesswork. The route decides the cost, speed and evidence level before work starts.", C.cyan, "USE CASE: ask a question, or ask for a multi-step fix")}
    `,
  },
  {
    kicker: "EXECUTION",
    title: "A plan becomes bounded, evidenced work",
    lead: "DER turns a goal into steps. Each step runs as a node with a tool loop and a recorded outcome.",
    color: C.amber,
    body: () => `
      ${node(140, 360, 48, "Plan", C.amber, "01")}
      ${node(320, 360, 48, "Queue", C.amber, "02")}
      ${node(500, 360, 48, "Review", C.coral, "03")}
      ${node(680, 360, 52, "Node", C.amber, "04")}
      ${node(880, 360, 52, "Finalize", C.mint, "05")}
      ${edge(188, 360, 272, 360, C.amber, "goals")}
      ${edge(368, 360, 452, 360, C.amber, "ready")}
      ${edge(548, 360, 628, 360, C.coral, "check")}
      ${edge(732, 360, 828, 360, C.amber, "result")}
      ${edge(880, 412, 680, 470, C.amber, "open work returns", true)}
      ${chip(90, 500, "NodeRecord", C.amber)}
      ${chip(250, 500, "Tool calls", C.amber)}
      ${chip(410, 500, "Verify", C.mint)}
      ${chip(570, 500, "Fragment to memory", C.cyan)}
      ${panel(70, 560, 1060, 130, "Why it matters", "A plan makes long work visible and recoverable. A failed step enters recovery. A successful step leaves evidence the final answer can use instead of a claim.", C.amber, "USE CASE: change three files, run tests, report the failed check")}
    `,
  },
  {
    kicker: "CONTEXT LIFECYCLE",
    title: "Set a large result aside without losing it",
    lead: "CLM keeps the model window useful as a long task grows.",
    color: C.cyan,
    body: () => `
      ${node(140, 350, 48, "Result", C.cyan, "01")}
      ${node(320, 350, 48, "Gauge", C.cyan, "02")}
      ${node(500, 350, 48, "Gate", C.amber, "03")}
      ${node(680, 350, 48, "Ref", C.cyan, "04")}
      ${node(880, 350, 48, "Restore", C.mint, "05")}
      ${edge(188, 350, 272, 350, C.cyan)}
      ${edge(368, 350, 452, 350, C.cyan)}
      ${edge(548, 350, 632, 350, C.amber, "allowed")}
      ${edge(728, 350, 832, 350, C.mint, "by ref")}
      ${chip(90, 470, "ContextView", C.cyan)}
      ${chip(250, 470, "Offload rules", C.amber)}
      ${chip(410, 470, "Placeholder", C.cyan)}
      ${chip(570, 470, "Exact bytes", C.mint)}
      ${panel(70, 530, 1060, 160, "Why it matters", "A tool result leaves the window as a placeholder. The exact bytes return when a later step asks for that reference. OFFLOADED, RESTRETCHED and PREMATURE_EVICTION show what the system set aside and whether it returned too soon.", C.cyan, "USE CASE: keep a large document available across later steps")}
    `,
  },
  {
    kicker: "WORKBENCH",
    title: "Keep data in a worker, not in the prompt",
    lead: "A persistent Python worker holds one conversation's computation.",
    color: C.amber,
    body: () => `
      ${node(140, 350, 48, "Brief", C.amber, "01")}
      ${node(320, 350, 48, "Code", C.amber, "02")}
      ${node(500, 350, 48, "Worker", C.cyan, "03")}
      ${node(680, 350, 48, "Check", C.mint, "04")}
      ${node(880, 350, 48, "Digest", C.amber, "05")}
      ${edge(188, 350, 272, 350, C.amber, "outputs")}
      ${edge(368, 350, 452, 350, C.amber, "run")}
      ${edge(548, 350, 632, 350, C.cyan, "verify")}
      ${edge(728, 350, 832, 350, C.mint, "evidence")}
      ${chip(90, 470, "run_python", C.amber)}
      ${chip(250, 470, "wb: refs", C.cyan)}
      ${chip(410, 470, "One repair", C.coral)}
      ${chip(570, 470, "Bounded workers", C.mint)}
      ${panel(70, 530, 1060, 160, "Why it matters", "The model sees a bounded digest and a check result, not every row. After two real failed checks one Brain call supplies a repair outline. Worker count, memory, time and callbacks stay bounded.", C.amber, "USE CASE: read twenty CSV files and return one checked total")}
    `,
  },
  {
    kicker: "IN-APP BROWSER",
    title: "Act on the live web, with the user in control",
    lead: "IRIS opens a real page, lists what can be used, acts, and shows the same page in the panel.",
    color: C.amber,
    body: () => `
      ${node(140, 350, 48, "Open", C.amber, "01")}
      ${node(320, 350, 48, "Observe", C.amber, "02")}
      ${node(500, 350, 48, "Act", C.coral, "03")}
      ${node(680, 350, 48, "Capture", C.cyan, "04")}
      ${node(880, 350, 48, "Panel", C.mint, "05")}
      ${edge(188, 350, 272, 350, C.amber)}
      ${edge(368, 350, 452, 350, C.amber, "marks")}
      ${edge(548, 350, 632, 350, C.coral, "result")}
      ${edge(728, 350, 832, 350, C.cyan, "sandbox")}
      ${chip(90, 470, "Isolated context", C.amber)}
      ${chip(250, 470, "Click safety", C.coral)}
      ${chip(410, 470, "Pause / resume", C.amber)}
      ${chip(570, 470, "Guarded proxy", C.cyan)}
      ${panel(70, 530, 1060, 160, "Why it matters", "Many tasks need the live site, not a search snippet. You can watch the page, pause IRIS, solve a challenge and resume. Web content cannot read the app.", C.amber, "USE CASE: compare products, fill a form or hand over a CAPTCHA")}
    `,
  },
  {
    kicker: "MEMORY",
    title: "Recall what matters, then let the user correct it",
    lead: "Memory supplies earlier context and keeps the outcome of this turn for the next one.",
    color: C.mint,
    body: () => `
      ${node(140, 350, 48, "Turn", C.mint, "01")}
      ${node(320, 350, 48, "Recall", C.cyan, "02")}
      ${node(500, 350, 48, "Work", C.amber, "03")}
      ${node(680, 350, 48, "Record", C.mint, "04")}
      ${node(880, 350, 48, "Correct", C.coral, "05")}
      ${edge(188, 350, 272, 350, C.mint)}
      ${edge(368, 350, 452, 350, C.cyan, "context")}
      ${edge(548, 350, 632, 350, C.amber, "outcome")}
      ${edge(728, 350, 832, 350, C.mint, "evidence")}
      ${chip(90, 470, "Chunks + research", C.cyan)}
      ${chip(250, 470, "memory_chain", C.mint)}
      ${chip(410, 470, "Memory surface", C.cyan)}
      ${chip(570, 470, "Forgotten filter", C.coral)}
      ${panel(70, 530, 1060, 160, "Why it matters", "Continuity across sessions only helps when a wrong fact can be challenged. Corrections and forgetting change later recall, so the assistant does not keep repeating a mistake.", C.mint, "USE CASE: ask about a decision from an earlier conversation")}
    `,
  },
  {
    kicker: "ORACLE",
    title: "A measured model narrows the menu",
    lead: "The Oracle sorts and picks. It does not write prose, run tools or decide on its own evidence.",
    color: C.cyan,
    body: () => `
      ${node(140, 350, 48, "Frame", C.cyan, "01")}
      ${node(320, 350, 48, "d1", C.cyan, "02")}
      ${node(500, 350, 48, "Narrow", C.amber, "03")}
      ${node(680, 350, 48, "Gate", C.coral, "04")}
      ${node(880, 350, 48, "Tool model", C.mint, "05")}
      ${edge(188, 350, 272, 350, C.cyan, "state")}
      ${edge(368, 350, 452, 350, C.cyan, "scores")}
      ${edge(548, 350, 632, 350, C.amber, "class / top-k")}
      ${edge(728, 350, 832, 350, C.coral, "may act")}
      ${chip(90, 470, "One question", C.cyan)}
      ${chip(250, 470, "Zero text tokens", C.cyan)}
      ${chip(410, 470, "Four keys", C.coral)}
      ${chip(570, 470, "Shadow rows", C.mint)}
      ${panel(70, 530, 1060, 160, "Why it matters", "A narrow menu reduces wrong turns without letting a small model take over. The owner switch, earned bar, fitted threshold and current configuration must all hold before it acts.", C.cyan, "USE CASE: choose between reading a file and running a test")}
    `,
  },
  {
    kicker: "REPLY",
    title: "One exit. Two channels. A closed loop.",
    lead: "The full answer goes to chat. A short line goes to speech. The turn is saved to its own conversation.",
    color: C.amber,
    body: () => `
      ${node(140, 350, 48, "Results", C.amber, "01")}
      ${node(320, 350, 48, "Synthesis", C.amber, "02")}
      ${node(500, 350, 48, "Guard", C.coral, "03")}
      ${node(680, 310, 48, "Chat", C.cyan, "04")}
      ${node(680, 420, 48, "TTS", C.mint, "05")}
      ${node(900, 360, 52, "Persist", C.cyan, "06")}
      ${edge(188, 350, 272, 350, C.amber)}
      ${edge(368, 350, 452, 350, C.amber)}
      ${edge(548, 338, 632, 318, C.cyan, "full text")}
      ${edge(548, 362, 632, 412, C.mint, "short line")}
      ${edge(728, 310, 848, 350, C.cyan)}
      ${edge(728, 420, 848, 370, C.mint)}
      ${chip(90, 500, "Strip labels", C.coral)}
      ${chip(250, 500, "Check claims", C.coral)}
      ${chip(410, 500, "turn.end", C.amber)}
      ${panel(70, 560, 1060, 130, "Why it matters", "Detail stays readable, speech stays short, and a claimed memory deletion must match a real tool event. The saved turn becomes memory for the next request.", C.amber, "USE CASE: hear the result while the full explanation stays on screen")}
    `,
  },
];

const slideGroups = slides.map((slide, i) => {
  const start = i * SLIDE_SECONDS;
  const end = start + SLIDE_SECONDS;
  const fadeIn = i === 0 ? 0 : FADE_SECONDS;
  const fadeOut = FADE_SECONDS;
  const keyTimes = i === 0
    ? `0;${((SLIDE_SECONDS - fadeOut) / TOTAL).toFixed(4)};${(SLIDE_SECONDS / TOTAL).toFixed(4)};1`
    : `0;${(start / TOTAL).toFixed(4)};${((start + fadeIn) / TOTAL).toFixed(4)};${((end - fadeOut) / TOTAL).toFixed(4)};${(end / TOTAL).toFixed(4)};1`;
  const values = i === 0
    ? "1;1;0;0"
    : `0;0;1;1;0;0`;
  return `<g class="slide slide-${i}">
    ${header(i, slide.kicker, slide.title, slide.lead, slide.color)}
    ${slide.body()}
    ${footer(slide.color)}
    <animate attributeName="opacity" values="${values}" keyTimes="${keyTimes}" dur="${TOTAL}s" repeatCount="indefinite" calcMode="linear"/>
  </g>`;
}).join("\n");

const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="title desc">
  <title id="title">IRIS Voice core features - animated eight-slide explainer</title>
  <desc id="desc">Eight slides explain voice and routing, DER execution, CLM, Workbench, browser, memory, the Oracle and the final reply. The first slide is a complete static fallback.</desc>
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="${C.ink2}"/>
      <stop offset="0.6" stop-color="${C.ink}"/>
      <stop offset="1" stop-color="#041015"/>
    </linearGradient>
    <radialGradient id="glow" cx="0.88" cy="0.12" r="0.75">
      <stop offset="0" stop-color="${C.cyan}" stop-opacity="0.11"/>
      <stop offset="1" stop-color="${C.cyan}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="grid" width="48" height="48" patternUnits="userSpaceOnUse">
      <path d="M48 0H0V48" fill="none" stroke="${C.cyan}" stroke-opacity="0.07" stroke-width="1"/>
    </pattern>
    <marker id="arrow-cyan" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="5" markerHeight="5" orient="auto">
      <path d="M0 0L8 4L0 8z" fill="${C.cyan}" fill-opacity="0.7"/>
    </marker>
    <marker id="arrow-amber" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="5" markerHeight="5" orient="auto">
      <path d="M0 0L8 4L0 8z" fill="${C.amber}" fill-opacity="0.7"/>
    </marker>
  </defs>
  <rect width="${W}" height="${H}" fill="url(#bg)"/>
  <rect width="${W}" height="${H}" fill="url(#grid)"/>
  <rect width="${W}" height="${H}" fill="url(#glow)"/>
  <path d="M0 92H1200M0 700H1200" stroke="${C.cyan}" stroke-opacity="0.13"/>
  ${slideGroups}
</svg>
`;

mkdirSync(OUT, { recursive: true });
writeFileSync(TARGET, svg, "utf8");
console.log(`[readme-slideshow] ${path.relative(ROOT, TARGET)}`);
console.log(`[readme-slideshow] ${slides.length} slides, ${SLIDE_SECONDS}s each, ${TOTAL}s loop`);
