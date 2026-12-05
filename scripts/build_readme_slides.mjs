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

function stage(x, y, number, label, color, side = "top") {
  const lines = wrap(label, 18).slice(0, 3);
  const cy = y + 34;
  const labelY = side === "top" ? y - 18 : y + 88;
  return `<g>
    <circle cx="${x}" cy="${cy}" r="34" fill="${INK_2}" stroke="${color}" stroke-opacity="0.55" stroke-width="1.4"/>
    <circle cx="${x}" cy="${cy}" r="27" fill="none" stroke="${color}" stroke-opacity="0.18" stroke-dasharray="3 4"/>
    <text x="${x}" y="${cy + 6}" text-anchor="middle" font-family="${MONO}" font-size="17" fill="${color}">${number}</text>
    ${textLines(lines, x, labelY, 17, `text-anchor="middle" font-family="${MONO}" font-size="13" fill="${PAPER}"`)}
  </g>`;
}

function track(x1, x2, y, color, label) {
  return `<g>
    <path d="M${x1} ${y} H${x2}" stroke="${color}" stroke-opacity="0.42" stroke-width="1.4" marker-end="url(#arrow)"/>
    <text x="${(x1 + x2) / 2}" y="${y - 10}" text-anchor="middle" font-family="${MONO}" font-size="11" fill="${MUTED}">${esc(label)}</text>
  </g>`;
}

function orbit(cx, cy, r, color, dash = "") {
  return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-opacity="0.16" stroke-width="1" ${dash ? `stroke-dasharray="${dash}"` : ""}/>`;
}

function card(x, y, w, h, label, text, color) {
  const lines = wrap(text, 42).slice(0, 4);
  return `<g>
    <path d="M${x} ${y} H${x + w} L${x + w - 12} ${y + h} H${x} Z" fill="${INK_2}" fill-opacity="0.82" stroke="${color}" stroke-opacity="0.3"/>
    <text x="${x + 16}" y="${y + 24}" font-family="${MONO}" font-size="11" letter-spacing="1.6" fill="${color}">${esc(label)}</text>
    ${textLines(lines, x + 16, y + 52, 22, `font-family="${MONO}" font-size="17" fill="${PAPER}"`)}
  </g>`;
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Voice or text", c)}
      ${stage(330, 300, "02", "Turn entry", c)}
      ${stage(500, 300, "03", "Route", c)}
      ${stage(670, 300, "04", "Direct or DER", c)}
      ${stage(850, 300, "05", "Reply", c)}
      ${track(184, 296, 334, c, "input")}
      ${track(364, 466, 334, c, "gate")}
      ${track(534, 636, 334, c, "path")}
      ${track(704, 816, 334, c, "output")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">one turn</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Wake", c)}
      ${stage(330, 300, "02", "VAD + mic", c)}
      ${stage(500, 300, "03", "Phonon-2", c)}
      ${stage(670, 300, "04", "Agent", c)}
      ${stage(850, 300, "05", "Two outputs", c)}
      ${track(184, 296, 334, c, "open")}
      ${track(364, 466, 334, c, "frames")}
      ${track(534, 636, 334, c, "text")}
      ${track(704, 816, 334, c, "reply")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">local audio</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "New turn", c)}
      ${stage(330, 300, "02", "Recall", c)}
      ${stage(500, 300, "03", "Plan + work", c)}
      ${stage(670, 300, "04", "Record", c)}
      ${stage(850, 300, "05", "Correct", c)}
      ${track(184, 296, 334, c, "query")}
      ${track(364, 466, 334, c, "context")}
      ${track(534, 636, 334, c, "outcome")}
      ${track(704, 816, 334, c, "evidence")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">durable store</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Result", c)}
      ${stage(330, 300, "02", "Gauge", c)}
      ${stage(500, 300, "03", "Gate", c)}
      ${stage(670, 300, "04", "Reference", c)}
      ${stage(850, 300, "05", "Restore", c)}
      ${track(184, 296, 334, c, "measure")}
      ${track(364, 466, 334, c, "decide")}
      ${track(534, 636, 334, c, "set aside")}
      ${track(704, 816, 334, c, "by ref")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">exact bytes</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Brief", c)}
      ${stage(330, 300, "02", "Code", c)}
      ${stage(500, 300, "03", "Worker", c)}
      ${stage(670, 300, "04", "Check", c)}
      ${stage(850, 300, "05", "Digest", c)}
      ${track(184, 296, 334, c, "outputs")}
      ${track(364, 466, 334, c, "run")}
      ${track(534, 636, 334, c, "verify")}
      ${track(704, 816, 334, c, "evidence")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">one namespace</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Open", c)}
      ${stage(330, 300, "02", "Observe", c)}
      ${stage(500, 300, "03", "Act + read", c)}
      ${stage(670, 300, "04", "Capture", c)}
      ${stage(850, 300, "05", "Pause / resume", c)}
      ${track(184, 296, 334, c, "page")}
      ${track(364, 466, 334, c, "marks")}
      ${track(534, 636, 334, c, "result")}
      ${track(704, 816, 334, c, "panel")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">live site</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Plan", c)}
      ${stage(330, 300, "02", "Queue", c)}
      ${stage(500, 300, "03", "Node", c)}
      ${stage(670, 300, "04", "Finalize", c)}
      ${stage(850, 300, "05", "Continue", c)}
      ${track(184, 296, 334, c, "goals")}
      ${track(364, 466, 334, c, "ready")}
      ${track(534, 636, 334, c, "result")}
      ${track(704, 816, 334, c, "loop")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">DER cycle</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Frame", c)}
      ${stage(330, 300, "02", "d1", c)}
      ${stage(500, 300, "03", "Narrow", c)}
      ${stage(670, 300, "04", "Gate", c)}
      ${stage(850, 300, "05", "Tool model", c)}
      ${track(184, 296, 334, c, "state")}
      ${track(364, 466, 334, c, "scores")}
      ${track(534, 636, 334, c, "menu")}
      ${track(704, 816, 334, c, "pick")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">shadow first</text>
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
      ${orbit(500, 330, 118, c)} ${orbit(500, 330, 82, c, "4 6")}
      ${stage(150, 300, "01", "Results", c)}
      ${stage(330, 300, "02", "Synthesis", c)}
      ${stage(500, 300, "03", "Guard", c)}
      ${stage(670, 300, "04", "Display", c)}
      ${stage(850, 300, "05", "Speak", c)}
      ${track(184, 296, 334, c, "evidence")}
      ${track(364, 466, 334, c, "reply")}
      ${track(534, 636, 334, c, "full text")}
      ${track(704, 816, 334, c, "short line")}
      <text x="500" y="330" text-anchor="middle" font-family="${MONO}" font-size="12" fill="${MUTED}">one exit</text>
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

  ${card(60, 410, 430, 135, "USE CASE", slide.useCase, color)}
  ${card(510, 410, 430, 135, "WHY IT MATTERS", slide.significance, color)}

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
