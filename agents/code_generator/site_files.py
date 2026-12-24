"""Source of the fixed files in a generated site: forms, data, error pages, tests."""
import json

from agents.design_interpreter.figma_parser import texts
from shared.schemas import ArchitecturePlan, DesignSpec

ESLINT_CONFIG = """import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  { rules: { "react/no-unescaped-entities": "off", "@next/next/no-page-custom-font": "off" } },
  globalIgnores([".next/**", "coverage/**", "next-env.d.ts"]),
]);
"""

VITEST_CONFIG = """import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL(".", import.meta.url)) } },
  test: {
    include: ["tests/**/*.test.mjs"],
    coverage: { include: ["app/**/page.tsx", "components/**/*.tsx"], reporter: ["json-summary", "text"] },
  },
});
"""

NOT_FOUND = """import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Link href="/" className="underline">Go to the home page</Link>
    </main>
  );
}
"""

ERROR = """"use client";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-2xl font-semibold">Something went wrong</h1>
      <button type="button" onClick={reset} className="underline">Try again</button>
    </main>
  );
}
"""

LIB_FORMS = """export type FormResult = { ok: boolean; message: string };

export async function submitForm(name: string, data: FormData): Promise<FormResult> {
  try {
    const response = await fetch(`/api/forms/${name}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(data)),
    });
    return (await response.json()) as FormResult;
  } catch {
    return { ok: false, message: "Could not send. Check your connection and try again." };
  }
}
"""

FORMS_ROUTE = """import { NextResponse } from "next/server";

type Field = { name: string; type: string; required: boolean };

// The fields that each form in the design has. Anything else is ignored.
const FORMS: Record<string, Field[]> = %s;

const MAX_LENGTH = 5000;

function answer(status: number, message: string) {
  return NextResponse.json({ ok: status === 200, message }, { status });
}

export async function POST(request: Request, { params }: { params: Promise<{ form: string }> }) {
  const { form } = await params;
  const fields = Object.hasOwn(FORMS, form) ? FORMS[form] : undefined;
  if (!fields) return answer(404, "Unknown form.");

  const body: unknown = await request.json().catch(() => null);
  if (typeof body !== "object" || body === null) return answer(400, "Invalid request.");

  const values: Record<string, string> = {};
  for (const field of fields) {
    const value = String((body as Record<string, unknown>)[field.name] ?? "").trim();
    if (field.required && !value) return answer(400, `Please fill in ${field.name}.`);
    if (field.type === "email" && value && !/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(value)) return answer(400, "Please enter a valid email.");
    if (value.length > MAX_LENGTH) return answer(400, `${field.name} is too long.`);
    values[field.name] = value;
  }

  // Never tell visitors that a message was sent when nobody will receive it.
  const webhook = process.env.FORM_WEBHOOK_URL;
  if (!webhook) return answer(503, "This form is not connected yet.");

  const sent = await fetch(webhook, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ form, values }),
  }).catch(() => null);
  return sent?.ok ? answer(200, "Thank you. Your message was sent.") : answer(502, "Could not send. Please try again later.");
}
"""

LIB_API = """// Content from your API when API_URL is set, and the content of the design until then.
export async function getData<T>(path: string, fallback: T): Promise<T> {
  const base = process.env.API_URL;
  if (!base) return fallback;
  try {
    const response = await fetch(new URL(path, base), { next: { revalidate: 60 } });
    return response.ok ? ((await response.json()) as T) : fallback;
  } catch {
    return fallback;
  }
}
"""

SITE_TEST = """// Every page renders, shows the texts of the design, and meets basic accessibility rules.
import { JSDOM } from "jsdom";
import { createElement } from "react";
import { prerenderToNodeStream } from "react-dom/static";
import { describe, expect, test } from "vitest";

const PAGES = %s;
const REQUIRED_TEXT = 0.9;

const squash = (text) => text.replace(/[\\s'"\\u2018\\u2019\\u201c\\u201d]+/g, "").toLowerCase();

async function render(file) {
  const { default: Page } = await import(`../${file}`);
  const { prelude } = await prerenderToNodeStream(createElement(Page));
  let html = "";
  for await (const chunk of prelude) html += chunk;
  return new JSDOM(html).window.document;
}

const named = (el) =>
  el.textContent.trim() || el.getAttribute("aria-label") || el.getAttribute("aria-labelledby") || el.getAttribute("title") || el.querySelector("img[alt]:not([alt=''])");

function accessibilityProblems(document) {
  const problems = [];
  const report = (el, message) => problems.push({ html: el.outerHTML.slice(0, 300), message });
  for (const el of document.querySelectorAll("img:not([alt])")) report(el, "image without alt");
  for (const el of document.querySelectorAll("a, button")) if (!named(el)) report(el, `${el.localName} without a name`);
  for (const el of document.querySelectorAll("input:not([type=hidden]):not([type=submit]), select, textarea")) {
    const labelled = el.closest("label") || el.getAttribute("aria-label") || el.getAttribute("aria-labelledby");
    if (!labelled && !(el.id && document.querySelector(`label[for="${el.id}"]`))) report(el, "field without a label");
  }
  return problems;
}

describe.each(PAGES)("$route", ({ file, texts }) => {
  test("shows the texts of the design", async () => {
    const document = await render(file);
    const attributes = [...document.querySelectorAll("[placeholder], [alt], [aria-label]")].flatMap((el) =>
      ["placeholder", "alt", "aria-label"].map((name) => el.getAttribute(name) ?? ""),
    );
    const shown = squash([document.body.textContent, ...attributes].join(" "));
    const missing = texts.filter((text) => !shown.includes(squash(text)));
    expect(missing.length <= texts.length * (1 - REQUIRED_TEXT), `CHECK ${JSON.stringify({ file, missing })}`).toBe(true);
  });

  test("is accessible", async () => {
    const problems = accessibilityProblems(await render(file));
    expect(problems.length === 0, `CHECK ${JSON.stringify({ file, problems })}`).toBe(true);
  });
});
"""


FORMS_TEST = """// @vitest-environment jsdom
// Every form sends what the visitor typed, and shows the answer.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, test, vi } from "vitest";

const FORMS = %s;

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const SAMPLES = { email: "ada@example.com", tel: "5550100", number: "3" };

function fill(field, type) {
  if (type === "checkbox") return field.click();
  const value = field.localName === "select" ? field.options[field.options.length - 1].value : (SAMPLES[type] ?? "Hello");
  // Through the prototype, so that React notices the change in controlled fields too.
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value").set.call(field, value);
  field.dispatchEvent(new Event(field.localName === "select" ? "change" : "input", { bubbles: true }));
}

afterEach(() => vi.unstubAllGlobals());

describe.each(FORMS)("$name", ({ name, file, fields, props }) => {
  test("sends every field and shows the answer", async () => {
    const send = vi.fn(async () => ({ ok: true, json: async () => ({ ok: true, message: "Received." }) }));
    vi.stubGlobal("fetch", send);
    const { default: Component } = await import(`../${file}`);
    const root = document.body.appendChild(document.createElement("div"));
    await act(async () => createRoot(root).render(createElement(Component, props)));

    for (const field of fields) {
      const element = root.querySelector(`[name="${field.name}"]`);
      expect(element, `${file}: no input with name="${field.name}"`).not.toBeNull();
      await act(async () => fill(element, field.type));
    }
    await act(async () => root.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));

    expect(send, `${file}: submitting the form sends nothing`).toHaveBeenCalledTimes(1);
    const [url, { body }] = send.mock.calls[0];
    expect(url, file).toBe(`/api/forms/${name}`);
    for (const field of fields) expect(JSON.parse(body), `${file}: ${field.name} is not sent`).toHaveProperty(field.name);
    expect(root.textContent, `${file}: the answer to the visitor is not shown`).toContain("Received.");
  });
});
"""


def forms_test(plan: ArchitecturePlan) -> str:
    samples = {"string": "Text", "number": 1, "boolean": True, "string[]": ["Text"]}
    forms = [
        {"name": c.form_name, "file": f"components/{c.name}.tsx", "fields": [f.model_dump() for f in c.form],
         "props": {p.name: samples[p.type] for p in c.props}}
        for c in plan.components if c.form
    ]
    return FORMS_TEST % json.dumps(forms, indent=2)


def forms_route(plan: ArchitecturePlan) -> str:
    forms = {c.form_name: [f.model_dump() for f in c.form] for c in plan.components if c.form}
    return FORMS_ROUTE % json.dumps(forms, indent=2)


def site_test(plan: ArchitecturePlan, spec: DesignSpec, page_file) -> str:
    trees = {p.id: p.tree for p in spec.pages}
    pages = [{"route": r.path, "file": page_file(r.path), "texts": list(dict.fromkeys(texts(trees[r.page_id])))} for r in plan.routes]
    return SITE_TEST % json.dumps(pages, indent=2)


def env_example(plan: ArchitecturePlan) -> str:
    lines = []
    if any(c.form for c in plan.components):
        lines += ["# Receives form messages as JSON (Zapier, Make, Slack, or your own server).", "FORM_WEBHOOK_URL="]
    if paths := sorted({c.data_path for c in plan.components if c.data_path}):
        lines += [f"# Your API. The site requests: {', '.join(paths)}", "API_URL="]
    return "\n".join(lines) + "\n"
