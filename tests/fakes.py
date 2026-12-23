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
        {"id": "1:1", "components": ["Navbar", "Hero", "Newsletter"]},
        {"id": "2:1", "components": ["Navbar", "DrinkCard"]},
        {"id": "9:9", "components": []},  # invented page
    ],
    "components": [
        {"name": "Navbar", "description": "Site navigation", "node_ids": ["1:10", "2:10"], "props": []},
        {"name": "Hero", "description": "Headline", "node_ids": ["1:20"], "props": []},
        {"name": "DrinkCard", "description": "One drink", "node_ids": ["2:3", "2:4"],
         "props": [{"name": "name", "type": "string"}, {"name": "price", "type": "string"}]},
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

CARD = """export default function DrinkCard({ name, price }: { name: string; price: string }) {
  return (
    <article className="rounded-[12px] bg-[#fef3c7] p-[24px]">
      <h2 className="text-[18px] font-semibold">{name}</h2>
      <p>{price}</p>
    </article>
  );
}"""

HOME = """import Hero from "@/components/Hero";
import Navbar from "@/components/Navbar";

export default function Page() {
  return (
    <>
      <Navbar />
      <main><Hero /></main>
    </>
  );
}"""

MENU = """import DrinkCard from "@/components/DrinkCard";
import Navbar from "@/components/Navbar";

export default function Page() {
  return (
    <>
      <Navbar />
      <main className="flex gap-[24px]">
        <DrinkCard name="Espresso" price="$3" />
        <DrinkCard name="Cortado" price="$4" />
      </main>
    </>
  );
}"""

FILES = {
    "components/Navbar.tsx": NAVBAR, "components/Hero.tsx": HERO, "components/DrinkCard.tsx": CARD,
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
