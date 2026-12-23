"""An LLM with prepared answers, including the mistakes that real ones make."""
import json
import re

DESCRIPTION = {
    "pages": [
        {"id": "1:1", "route": "/", "purpose": "Welcome visitors", "sections": [{"name": "Hero"}]},
        {"id": "2:1", "route": "/menu", "purpose": "List the drinks", "sections": [{"name": "Drinks"}]},
    ]
}

PLAN = {
    "title": "Beanhouse", "description": "A \"cozy\" coffee shop",
    "pages": [
        {"id": "1:1", "label": "Home", "components": ["Navbar", "Hero", "ContactForm", "Newsletter"]},
        {"id": "2:1", "label": "Menu", "components": ["Navbar", "Drinks"]},
        {"id": "9:9", "components": []},  # invented page
    ],
    "components": [
        {"name": "Navbar", "description": "Site navigation", "node_ids": ["1:10", "2:10"], "props": []},
        {"name": "Hero", "description": "Headline", "node_ids": ["1:20"], "props": []},
        {"name": "Drinks", "description": "The drinks", "node_ids": ["2:20"], "data_path": "/drinks"},
        {"name": "ContactForm", "description": "Send a message", "node_ids": ["1:40"],
         "form": [{"name": "email", "type": "email", "required": True}, {"name": "message", "type": "textarea", "required": True}]},
        {"name": "Newsletter", "description": "Not in the design", "node_ids": ["7:7"]},  # invented component
    ],
}

NAVBAR = """import Link from "next/link";

export default function Navbar() {
  return (
    <header className="bg-[#ffffff] px-[32px]">
      <nav className="flex h-[72px] items-center gap-[24px]">
        <Link href="/" className="text-[20px] font-bold">Beanhouse</Link>
        <Link href="/menu">Menu</Link>
        <Link href="/">Home</Link>
      </nav>
    </header>
  );
}"""

HERO = """export default function Hero() {
  return (
    <section className="flex flex-col gap-[24px] bg-[#78350f] text-white">
      <h1 className="text-[48px] font-bold">Coffee that&apos;s worth the walk</h1>
      <div role="img" aria-label="Photo" className="h-[320px] max-w-[480px] bg-neutral-300" />
    </section>
  );
}"""

DRINKS = """import { getData } from "@/lib/api";

const fallback = [
  { name: "Espresso", price: "$3" },
  { name: "Cortado", price: "$4" },
];

export default async function Drinks() {
  const drinks = await getData("/drinks", fallback);
  return (
    <main className="flex gap-[24px]">
      {drinks.map((drink) => (
        <article key={drink.name} className="rounded-[12px] bg-[#fef3c7] p-[24px]">
          <h2 className="text-[18px] font-semibold">{drink.name}</h2>
          <p>{drink.price}</p>
        </article>
      ))}
    </main>
  );
}"""

CONTACT = """"use client";

import { useState, type FormEvent } from "react";
import { submitForm } from "@/lib/forms";

export default function ContactForm() {
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    const result = await submitForm("contact-form", new FormData(event.currentTarget));
    setMessage(result.message);
    setSending(false);
  }

  return (
    <section>
      <h2 className="text-[24px] font-bold">Say hello</h2>
      <form onSubmit={send} className="flex flex-col gap-[12px]">
        <label>Email<input name="email" type="email" required /></label>
        <label>Message<textarea name="message" required /></label>
        <button disabled={sending}>Send</button>
        <p role="status">{message}</p>
      </form>
    </section>
  );
}"""

HOME = """import ContactForm from "@/components/ContactForm";
import Hero from "@/components/Hero";
import Navbar from "@/components/Navbar";

export default function Page() {
  return (
    <>
      <Navbar />
      <main><Hero /><ContactForm /></main>
    </>
  );
}"""

MENU = """import Drinks from "@/components/Drinks";
import Navbar from "@/components/Navbar";

export default function Page() {
  return (
    <>
      <Navbar />
      <Drinks />
    </>
  );
}"""

FILES = {
    "components/Navbar.tsx": NAVBAR, "components/Hero.tsx": HERO, "components/Drinks.tsx": DRINKS, "components/ContactForm.tsx": CONTACT,
    "app/page.tsx": HOME, "app/menu/page.tsx": MENU,
}


class FakeLLM:
    """`first` overrides the first version of a file; fix requests get the good one."""

    def __init__(self, first: dict[str, str] | None = None, fixes: dict[str, str] | None = None):
        self.first = first or {}
        self.files = FILES | (fixes or {})
        self.fixed: list[str] = []
        self.prompts: list[str] = []

    async def text(self, prompt: str, *, system: str = "", json_mode: bool = False) -> str:
        self.prompts.append(prompt)
        if json_mode:
            return json.dumps(PLAN if prompt.startswith("Plan the components") else DESCRIPTION)
        if match := re.search(r"^File: (\S+)$", prompt, re.MULTILINE):
            self.fixed.append(match[1])
            code = self.files[match[1]]
        else:
            if match := re.match(r"Write (components/\w+\.tsx)", prompt):
                path = match[1]
            else:
                route = re.match(r"Write the page for route (\S+)\.", prompt)[1]
                path = "app/page.tsx" if route == "/" else f"app{route}/page.tsx"
            code = self.first.get(path, self.files[path])
        return f"Here you go:\n```tsx\n{code}\n```"
