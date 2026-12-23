"""The files every generated site shares. Written by us, not by the LLM."""
import json
import re
import shutil
from pathlib import Path

from agents.code_generator import site_files
from shared.schemas import ArchitecturePlan, DesignSpec

STATIC_CODE = {"app/layout.tsx", "app/not-found.tsx", "app/error.tsx", "app/api/forms/[form]/route.ts", "lib/forms.ts", "lib/api.ts"}


def page_file(route: str) -> str:
    return "app/page.tsx" if route == "/" else f"app{route}/page.tsx"


NEXT_CONFIG = """/** @type {import('next').NextConfig} */
const nextConfig = {};

export default nextConfig;
"""

POSTCSS_CONFIG = """const config = { plugins: { "@tailwindcss/postcss": {} } };

export default config;
"""

TSCONFIG = {
    "compilerOptions": {
        "target": "ES2022", "lib": ["dom", "dom.iterable", "esnext"], "allowJs": False, "skipLibCheck": True,
        "strict": True, "noEmit": True, "esModuleInterop": True, "module": "esnext", "moduleResolution": "bundler",
        "resolveJsonModule": True, "isolatedModules": True, "jsx": "react-jsx", "incremental": True,
        "plugins": [{"name": "next"}], "paths": {"@/*": ["./*"]},
    },
    "include": ["next-env.d.ts", "**/*.ts", "**/*.tsx", ".next/types/**/*.ts", ".next/dev/types/**/*.ts"],
    "exclude": ["node_modules"],
}


def _fonts(spec: DesignSpec) -> list[str]:
    return [f for f in spec.styles.get("fonts", []) if re.fullmatch(r"[A-Za-z0-9 ]{2,40}", f)]


def globals_css(spec: DesignSpec) -> str:
    fonts = _fonts(spec)
    family = f'"{fonts[0]}", ' if fonts else ""
    return f"""@import "tailwindcss";

@theme {{
  --font-sans: {family}ui-sans-serif, system-ui, sans-serif;
}}
"""


def layout_tsx(plan: ArchitecturePlan, spec: DesignSpec) -> str:
    families = "&".join(f"family={f.replace(' ', '+')}:wght@400;500;600;700" for f in _fonts(spec))
    link = ""
    if families:
        href = json.dumps(f"https://fonts.googleapis.com/css2?{families}&display=swap")
        link = f'\n      <head>\n        <link rel="stylesheet" href={{{href}}} />\n      </head>'
    return f"""import type {{ Metadata }} from "next";
import type {{ ReactNode }} from "react";
import "./globals.css";

export const metadata: Metadata = {{
  title: {json.dumps(plan.title)},
  description: {json.dumps(plan.description)},
}};

export default function RootLayout({{ children }}: {{ children: ReactNode }}) {{
  return (
    <html lang="en">{link}
      <body className="font-sans antialiased">{{children}}</body>
    </html>
  );
}}
"""


def readme(plan: ArchitecturePlan) -> str:
    title = " ".join(plan.title.split())
    text = f"# {title}\n\nGenerated from a Figma design by Figma2Deploy.\n\n```bash\nnpm install\nnpm run dev\nnpm test\n```\n"
    if site_files.env_example(plan).strip():
        text += "\nSome parts need a setting to work fully. See `.env.example`.\n"
    return text


def scaffold(plan: ArchitecturePlan, spec: DesignSpec, toolchain: Path) -> dict[str, str]:
    files = {
        "package.json": (toolchain / "package.json").read_text("utf-8"),
        "package-lock.json": (toolchain / "package-lock.json").read_text("utf-8"),
        "tsconfig.json": json.dumps(TSCONFIG, indent=2) + "\n",
        "next.config.mjs": NEXT_CONFIG,
        "postcss.config.mjs": POSTCSS_CONFIG,
        "app/globals.css": globals_css(spec),
        "app/layout.tsx": layout_tsx(plan, spec),
        "README.md": readme(plan),
        ".gitignore": "node_modules/\n.next/\ncoverage/\nnext-env.d.ts\n*.tsbuildinfo\n.env*.local\n",
        "eslint.config.mjs": site_files.ESLINT_CONFIG,
        "vitest.config.mjs": site_files.VITEST_CONFIG,
        "tests/site.test.mjs": site_files.site_test(plan, spec, page_file),
        "app/not-found.tsx": site_files.NOT_FOUND,
        "app/error.tsx": site_files.ERROR,
    }
    if any(c.form for c in plan.components):
        files["lib/forms.ts"] = site_files.LIB_FORMS
        files["app/api/forms/[form]/route.ts"] = site_files.forms_route(plan)
        files["tests/forms.test.mjs"] = site_files.forms_test(plan)
    if any(c.data_path for c in plan.components):
        files["lib/api.ts"] = site_files.LIB_API
    if (env := site_files.env_example(plan)).strip():
        files[".env.example"] = env
    return files


def copy_assets(source: Path, project: Path) -> None:
    if source.exists():
        shutil.copytree(source, project / "public" / "assets", dirs_exist_ok=True)
