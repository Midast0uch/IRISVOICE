#!/usr/bin/env node
/**
 * build_readme_slideshow.mjs - one animated SVG containing twelve plain-language slides.
 *
 * GitHub renders SVG images but does not run JavaScript in a README. SVG
 * animation elements DO animate when the SVG is opened directly, and the first
 * frame remains a complete static slide when animation is unavailable.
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
const W = 1800;
const H = 1140;
const SLIDE_SECONDS = 10;
const FADE_SECONDS = 0.8;

const C = {
  cyan: "#7fe7df",
  amber: "#ffbe68",
  coral: "#ff8f7a",
  mint: "#9be8b4",
  ink: "#071319",
  ink2: "#0b1d25",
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

function node(x, y, label, color, number) {
  return `<g>
    <circle cx="${x}" cy="${y}" r="66" fill="${C.ink2}" stroke="${color}" stroke-opacity="0.55" stroke-width="1.5"/>
    <circle cx="${x}" cy="${y}" r="54" fill="none" stroke="${color}" stroke-opacity="0.16" stroke-dasharray="3 5"/>
    <text x="${x}" y="${y - 3}" text-anchor="middle" font-family="${C.mono}" font-size="18" fill="${color}">${number}</text>
    <text x="${x}" y="${y + 26}" text-anchor="middle" font-family="${C.mono}" font-size="18" fill="${C.paper}">${esc(label)}</text>
  </g>`;
}

function edge(x1, y1, x2, y2, color, label = "") {
  return `<g>
    <path d="M${x1} ${y1} L${x2} ${y2}" stroke="${color}" stroke-opacity="0.55" stroke-width="1.6" marker-end="url(#arrow-${color === C.amber ? "amber" : "cyan"})"/>
    ${label ? `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 10}" text-anchor="middle" font-family="${C.mono}" font-size="11" fill="${C.muted}">${esc(label)}</text>` : ""}
  </g>`;
}

function chip(x, y, text, color) {
  const w = Math.max(180, text.length * 12.5 + 42);
  return `<g>
    <rect x="${x}" y="${y}" width="${w}" height="48" rx="24" fill="${C.ink2}" stroke="${color}" stroke-opacity="0.4"/>
    <text x="${x + w / 2}" y="${y + 31}" text-anchor="middle" font-family="${C.mono}" font-size="18" fill="${color}">${esc(text)}</text>
  </g>`;
}

function card(x, y, w, h, title, body, color, tag) {
  return `<g>
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="18" fill="${C.ink2}" fill-opacity="0.92" stroke="${color}" stroke-opacity="0.34"/>
    <rect x="${x}" y="${y}" width="7" height="${h}" rx="3.5" fill="${color}"/>
    <text x="${x + 30}" y="${y + 42}" font-family="${C.mono}" font-size="16" letter-spacing="1.6" fill="${color}">${esc(tag)}</text>
    <text x="${x + 30}" y="${y + 87}" font-family="${C.serif}" font-size="31" fill="${C.paper}">${esc(title)}</text>
    ${lines(body, x + 30, y + 132, Math.floor(w / 15), 34, `font-family="${C.mono}" font-size="21" fill="${C.muted}"`)}
  </g>`;
}

function header(index, kicker, title, lead, color, total) {
  return `<text x="105" y="93" font-family="${C.mono}" font-size="18" letter-spacing="2.6" fill="${C.muted}">IRIS VOICE / HOW IT WORKS</text>
  <text x="1695" y="93" text-anchor="end" font-family="${C.mono}" font-size="21" letter-spacing="1.6" fill="${color}">${String(index + 1).padStart(2, "0")} / ${String(total).padStart(2, "0")}</text>
  <text x="105" y="189" font-family="${C.mono}" font-size="18" letter-spacing="2.2" fill="${color}">${esc(kicker)}</text>
  <text x="105" y="270" font-family="${C.serif}" font-size="66" fill="${C.paper}">${esc(title)}</text>
  <text x="105" y="327" font-family="${C.serif}" font-size="28" fill="${C.muted}">${esc(lead)}</text>
  <path d="M105 366H1695" stroke="${C.cyan}" stroke-opacity="0.16"/>`;
}

function footer(color) {
  return `<text x="105" y="1083" font-family="${C.mono}" font-size="16" fill="${C.muted}" fill-opacity="0.75">Plain-language explainer. Open the SVG directly to watch all slides. Full detail is in README.md.</text>
  <text x="1695" y="1083" text-anchor="end" font-family="${C.mono}" font-size="16" fill="${color}" fill-opacity="0.8">AUTOPLAY / ${SLIDE_SECONDS}s PER SLIDE</text>`;
}

const slides = [
  {
    kicker: "THE BIG PICTURE",
    title: "One request, one connected system",
    lead: "IRIS decides how much work your request needs, then sends it through the right path.",
    color: C.cyan,
    body: () => `
      ${node(225, 525, "You", C.cyan, "1")}
      ${node(525, 525, "Decide", C.amber, "3")}
      ${node(825, 450, "Answer", C.mint, "4")}
      ${node(825, 630, "Plan", C.amber, "6")}
      ${node(1200, 525, "Tools", C.cyan, "7")}
      ${node(1545, 525, "Reply", C.mint, "9")}
      ${edge(291, 525, 459, 525, C.cyan)}
      ${edge(591, 507, 759, 465, C.mint, "simple")}
      ${edge(591, 543, 759, 615, C.amber, "complex")}
      ${edge(891, 450, 1134, 510, C.mint)}
      ${edge(891, 630, 1134, 540, C.amber)}
      ${edge(1266, 525, 1479, 525, C.cyan)}
      ${chip(135, 750, "Ask a question", C.mint)}
      ${chip(390, 750, "Fix a failing test", C.amber)}
      ${chip(675, 750, "One turn, one result", C.cyan)}
      ${card(105, 825, 1590, 210, "Why this matters", "A short question gets a quick answer instead of a long process. A real task gets tools and checks instead of a guess. You save time on simple requests and get trustworthy work on hard ones.", C.cyan, "IN ONE SENTENCE")}
    `,
  },
  {
    kicker: "VOICE",
    title: "Talk to IRIS without stopping your work",
    lead: "The wake word opens the microphone. Words appear as you speak. The answer comes back as text and speech.",
    color: C.cyan,
    body: () => `
      ${node(210, 525, "Wake", C.cyan, "1")}
      ${node(510, 525, "Listen", C.cyan, "3")}
      ${node(810, 525, "Words", C.cyan, "4")}
      ${node(1110, 525, "Answer", C.amber, "6")}
      ${node(1470, 525, "Speak", C.mint, "7")}
      ${edge(276, 525, 444, 525, C.cyan)}
      ${edge(576, 525, 744, 525, C.cyan, "live text")}
      ${edge(876, 525, 1044, 525, C.cyan)}
      ${edge(1176, 525, 1404, 525, C.mint, "short line")}
      ${chip(135, 750, "No cloud key", C.cyan)}
      ${chip(375, 750, "Hands stay on keyboard", C.cyan)}
      ${chip(645, 750, "Full answer on screen", C.mint)}
      ${card(105, 825, 1590, 210, "Why this matters", "Voice is useful only when it is quick and private. Local listening keeps audio on your machine. A short spoken line gives you the result while the full answer stays on screen, so you do not lose code or long detail.", C.cyan, "USE CASE")}
    `,
  },
  {
    kicker: "PLANNING",
    title: "A real task becomes a short list of steps",
    lead: "IRIS writes a plan, then works through the steps. Each step has a goal and a way to check it.",
    color: C.amber,
    body: () => `
      ${node(210, 525, "Goal", C.amber, "1")}
      ${node(510, 525, "Plan", C.amber, "3")}
      ${node(810, 525, "Step 1", C.cyan, "4")}
      ${node(1080, 525, "Step 2", C.cyan, "6")}
      ${node(1350, 525, "Step 3", C.cyan, "7")}
      ${edge(276, 525, 444, 525, C.amber)}
      ${edge(576, 525, 744, 525, C.amber)}
      ${edge(876, 525, 1014, 525, C.cyan)}
      ${edge(1146, 525, 1284, 525, C.cyan)}
      ${chip(135, 750, "What to do", C.amber)}
      ${chip(375, 750, "What to check", C.mint)}
      ${chip(615, 750, "What to use", C.cyan)}
      ${card(105, 825, 1590, 210, "Why this matters", "A plan makes long work visible. You can see what IRIS is doing, and a failed step can be handled without throwing away the whole task. This turns a big request into small steps you can follow.", C.amber, "USE CASE: change three files, run tests, report the failure")}
    `,
  },
  {
    kicker: "EXECUTION",
    title: "Each step runs as a small, bounded job",
    lead: "A step can call tools, look at results and try again. It stops when the work is checked or the budget runs out.",
    color: C.amber,
    body: () => `
      ${node(210, 525, "Step", C.amber, "1")}
      ${node(510, 525, "Tool", C.cyan, "3")}
      ${node(810, 525, "Result", C.cyan, "4")}
      ${node(1110, 525, "Check", C.mint, "6")}
      ${node(1440, 525, "Record", C.amber, "7")}
      ${edge(276, 525, 444, 525, C.amber)}
      ${edge(576, 525, 744, 525, C.cyan)}
      ${edge(876, 525, 1044, 525, C.cyan)}
      ${edge(1176, 525, 1374, 525, C.mint)}
      ${edge(1110, 591, 810, 645, C.amber, "try again")}
      ${chip(135, 750, "Read, write, run, browse", C.cyan)}
      ${chip(435, 750, "No silent failure", C.coral)}
      ${chip(705, 750, "Evidence for the reply", C.mint)}
      ${card(105, 825, 1590, 210, "Why this matters", "A bounded job cannot run forever. Its result is checked and recorded, so the final answer can point to what actually happened. You get a result backed by evidence, not a confident claim.", C.amber, "IN ONE SENTENCE")}
    `,
  },
  {
    kicker: "CONTEXT",
    title: "Long work does not erase the evidence",
    lead: "When a model window fills, IRIS files large results away and leaves a short note with an address.",
    color: C.cyan,
    body: () => `
      ${node(210, 525, "Big result", C.cyan, "1")}
      ${node(510, 525, "Measure", C.cyan, "3")}
      ${node(810, 525, "File away", C.amber, "4")}
      ${node(1110, 525, "Short note", C.cyan, "6")}
      ${node(1440, 525, "Bring back", C.mint, "7")}
      ${edge(276, 525, 444, 525, C.cyan)}
      ${edge(576, 525, 744, 525, C.cyan)}
      ${edge(876, 525, 1044, 525, C.amber)}
      ${edge(1176, 525, 1374, 525, C.mint, "by address")}
      ${chip(135, 750, "Desk and filing cabinet", C.cyan)}
      ${chip(420, 750, "Exact bytes return", C.mint)}
      ${chip(690, 750, "Blind drops are alarms", C.coral)}
      ${card(105, 825, 1590, 210, "Why this matters", "Without this, a long task stops at the window limit or loses evidence. The model keeps working while the original text stays recoverable. You can work on large documents without starting over.", C.cyan, "USE CASE: keep a large document available across later steps")}
    `,
  },
  {
    kicker: "WORKBENCH",
    title: "Let a small program do the heavy counting",
    lead: "For data work, IRIS writes Python that runs in a private workspace. The model sees a short summary, not every row.",
    color: C.amber,
    body: () => `
      ${node(210, 525, "Task", C.amber, "1")}
      ${node(510, 525, "Write code", C.amber, "3")}
      ${node(810, 525, "Private workspace", C.cyan, "4")}
      ${node(1110, 525, "Check", C.mint, "6")}
      ${node(1440, 525, "Summary", C.amber, "7")}
      ${edge(276, 525, 444, 525, C.amber)}
      ${edge(576, 525, 744, 525, C.amber)}
      ${edge(876, 525, 1044, 525, C.cyan)}
      ${edge(1176, 525, 1374, 525, C.mint)}
      ${chip(135, 750, "One worker per chat", C.cyan)}
      ${chip(405, 750, "Bounded memory and time", C.coral)}
      ${chip(705, 750, "One repair after failure", C.amber)}
      ${card(105, 825, 1590, 210, "Why this matters", "This cuts repeated model calls and context growth. A concrete check also gives the step outside evidence instead of a confident guess. Data work finishes faster and you can trust the number it returns.", C.amber, "USE CASE: read twenty files and return one checked total")}
    `,
  },
  {
    kicker: "BROWSER",
    title: "Use the real website, not just a search snippet",
    lead: "IRIS can open a page, see what can be clicked or typed, act, and show you the same page in the panel.",
    color: C.amber,
    body: () => `
      ${node(210, 525, "Open", C.amber, "1")}
      ${node(510, 525, "See options", C.amber, "3")}
      ${node(810, 525, "Click or type", C.coral, "4")}
      ${node(1110, 525, "Read result", C.cyan, "6")}
      ${node(1440, 525, "You watch", C.mint, "7")}
      ${edge(276, 525, 444, 525, C.amber)}
      ${edge(576, 525, 744, 525, C.amber, "numbered")}
      ${edge(876, 525, 1044, 525, C.coral)}
      ${edge(1176, 525, 1374, 525, C.cyan)}
      ${chip(135, 750, "Ask before risky acts", C.coral)}
      ${chip(405, 750, "Pause IRIS / Resume IRIS", C.amber)}
      ${chip(705, 750, "Page cannot read app", C.cyan)}
      ${card(105, 825, 1590, 210, "Why this matters", "Many tasks need the live site. You can watch, solve a challenge yourself and hand the page back. Web content stays in a sandbox, so a page cannot read your app or its data.", C.amber, "USE CASE: compare products, fill a form, hand over a CAPTCHA")}
    `,
  },
  {
    kicker: "MEMORY",
    title: "Remember the useful part, and let you correct it",
    lead: "IRIS recalls earlier context before it plans. After work, it stores the outcome for a later turn.",
    color: C.mint,
    body: () => `
      ${node(210, 525, "New turn", C.mint, "1")}
      ${node(510, 525, "Recall", C.cyan, "3")}
      ${node(810, 525, "Work", C.amber, "4")}
      ${node(1110, 525, "Store outcome", C.mint, "6")}
      ${node(1440, 525, "You correct", C.coral, "7")}
      ${edge(276, 525, 444, 525, C.mint)}
      ${edge(576, 525, 744, 525, C.cyan, "context")}
      ${edge(876, 525, 1044, 525, C.amber)}
      ${edge(1176, 525, 1374, 525, C.mint)}
      ${chip(135, 750, "Earlier threads", C.cyan)}
      ${chip(375, 750, "Claims and evidence", C.mint)}
      ${chip(645, 750, "Forget and undo", C.coral)}
      ${card(105, 825, 1590, 210, "Why this matters", "Continuity only helps when a wrong fact can be challenged. Corrections and forgetting change later recall, so a mistake does not keep returning. IRIS becomes more useful to you over time.", C.mint, "USE CASE: ask about a decision from an earlier conversation")}
    `,
  },
  {
    kicker: "ORACLE",
    title: "A local helper narrows the menu",
    lead: "The Oracle looks at a supplied list and ranks the options. It does not write the answer or run the tool.",
    color: C.cyan,
    body: () => `
      ${node(210, 525, "Situation", C.cyan, "1")}
      ${node(510, 525, "Local model", C.cyan, "3")}
      ${node(810, 525, "Short list", C.amber, "4")}
      ${node(1110, 525, "Permission", C.coral, "6")}
      ${node(1440, 525, "Tool model", C.mint, "7")}
      ${edge(276, 525, 444, 525, C.cyan)}
      ${edge(576, 525, 744, 525, C.cyan)}
      ${edge(876, 525, 1044, 525, C.amber)}
      ${edge(1176, 525, 1374, 525, C.coral)}
      ${chip(135, 750, "Measured first", C.cyan)}
      ${chip(375, 750, "Owner switch", C.coral)}
      ${chip(615, 750, "Fallback stays", C.mint)}
      ${card(105, 825, 1590, 210, "Why this matters", "A shorter menu reduces wrong turns. The helper only acts after it earns the right, and the tool model still makes the final pick. You get fewer wasted actions and no loss of control.", C.cyan, "USE CASE: choose between reading a file and running a test")}
    `,
  },
  {
    kicker: "SAFETY",
    title: "Checks stand between a claim and your trust",
    lead: "IRIS checks the work, the reply and the claim before it tells you something is done.",
    color: C.coral,
    body: () => `
      ${node(210, 525, "Work", C.amber, "1")}
      ${node(510, 525, "Check", C.mint, "3")}
      ${node(810, 525, "Reply", C.cyan, "4")}
      ${node(1110, 525, "Claim guard", C.coral, "6")}
      ${node(1440, 525, "You see", C.mint, "7")}
      ${edge(276, 525, 444, 525, C.amber)}
      ${edge(576, 525, 744, 525, C.mint)}
      ${edge(876, 525, 1044, 525, C.cyan)}
      ${edge(1176, 525, 1374, 525, C.coral)}
      ${chip(135, 750, "Failed steps stay visible", C.coral)}
      ${chip(420, 750, "No invented success", C.coral)}
      ${chip(690, 750, "No false memory delete", C.mint)}
      ${card(105, 825, 1590, 210, "Why this matters", "A confident wrong answer is worse than a visible failure. The guard stops a success claim when no tool did the work. You can trust a done message because something outside the model proved it.", C.coral, "IN ONE SENTENCE")}
    `,
  },
  {
    kicker: "REPLY",
    title: "One answer, two channels",
    lead: "The full answer goes to chat. A short line goes to speech. The turn is saved to its own conversation.",
    color: C.amber,
    body: () => `
      ${node(210, 525, "Results", C.amber, "1")}
      ${node(510, 525, "Write reply", C.amber, "3")}
      ${node(810, 525, "One exit", C.coral, "4")}
      ${node(1110, 450, "Chat", C.cyan, "6")}
      ${node(1110, 630, "Speech", C.mint, "7")}
      ${node(1470, 525, "Save turn", C.cyan, "9")}
      ${edge(276, 525, 444, 525, C.amber)}
      ${edge(576, 525, 744, 525, C.amber)}
      ${edge(876, 507, 1044, 465, C.cyan, "full text")}
      ${edge(876, 543, 1044, 615, C.mint, "short line")}
      ${edge(1176, 450, 1404, 510, C.cyan)}
      ${edge(1176, 630, 1404, 540, C.mint)}
      ${chip(135, 750, "Code stays on screen", C.cyan)}
      ${chip(390, 750, "Speech stays short", C.mint)}
      ${chip(645, 750, "Saved to the right thread", C.cyan)}
      ${card(105, 825, 1590, 210, "Why this matters", "Detail stays readable, speech stays short, and the saved turn becomes memory for the next request. You hear the result and keep the full explanation for later.", C.amber, "USE CASE: hear the result while the explanation stays on screen")}
    `,
  },
  {
    kicker: "THE LOOP",
    title: "Every answer feeds the next request",
    lead: "The system does not end at the reply. The result, evidence and corrections become context for later work.",
    color: C.mint,
    body: () => `
      ${node(270, 525, "Ask", C.cyan, "1")}
      ${node(570, 525, "Plan", C.amber, "3")}
      ${node(870, 525, "Work", C.amber, "4")}
      ${node(1170, 525, "Check", C.mint, "6")}
      ${node(1470, 525, "Reply", C.cyan, "7")}
      ${edge(336, 525, 504, 525, C.cyan)}
      ${edge(636, 525, 804, 525, C.amber)}
      ${edge(936, 525, 1104, 525, C.amber)}
      ${edge(1236, 525, 1404, 525, C.mint)}
      ${edge(1470, 591, 270, 645, C.mint, "memory and corrections return")}
      ${chip(135, 750, "Evidence, not guesses", C.mint)}
      ${chip(405, 750, "Visible failures", C.coral)}
      ${chip(675, 750, "Correctable memory", C.cyan)}
      ${card(105, 825, 1590, 210, "Why this matters", "IRIS improves through outside evidence: your corrections, test results and repeated work. Its own guesses never count as proof. The system stays honest about what it knows.", C.mint, "THE WHOLE POINT")}
    `,
  },
];

const TOTAL = SLIDE_SECONDS * slides.length;

const slideGroups = slides.map((slide, i) => {
  const start = i * SLIDE_SECONDS;
  const end = start + SLIDE_SECONDS;
  const fadeIn = i === 0 ? 0 : FADE_SECONDS;
  const keyTimes = i === 0
    ? `0;${((SLIDE_SECONDS - FADE_SECONDS) / TOTAL).toFixed(4)};${(SLIDE_SECONDS / TOTAL).toFixed(4)};1`
    : `0;${(start / TOTAL).toFixed(4)};${((start + fadeIn) / TOTAL).toFixed(4)};${((end - FADE_SECONDS) / TOTAL).toFixed(4)};${(end / TOTAL).toFixed(4)};1`;
  const values = i === 0 ? "1;1;0;0" : "0;0;1;1;0;0";
  return `<g class="slide slide-${i}">
    ${header(i, slide.kicker, slide.title, slide.lead, slide.color, slides.length)}
    ${slide.body()}
    ${footer(slide.color)}
    <animate attributeName="opacity" values="${values}" keyTimes="${keyTimes}" dur="${TOTAL}s" repeatCount="indefinite" calcMode="linear"/>
  </g>`;
}).join("\n");

const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="title desc">
  <title id="title">IRIS Voice core features - animated plain-language explainer</title>
  <desc id="desc">${slides.length} slides explain how IRIS hears, plans, executes, manages context, computes, browses, remembers, decides, checks, replies and feeds the next request. The first slide is a complete static fallback.</desc>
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
  <path d="M0 138H1800M0 1050H1800" stroke="${C.cyan}" stroke-opacity="0.13"/>
  ${slideGroups}
</svg>
`;

mkdirSync(OUT, { recursive: true });
writeFileSync(TARGET, svg, "utf8");
console.log(`[readme-slideshow] ${path.relative(ROOT, TARGET)}`);
console.log(`[readme-slideshow] ${slides.length} slides, ${SLIDE_SECONDS}s each, ${TOTAL}s loop`);
