from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen


def _fetch_html(url: str) -> str:
    request = Request(url, headers={"User-Agent": "codex-ads/0.1"})
    with urlopen(request, timeout=10) as response:
        return response.read().decode("utf-8", errors="ignore")


class _BrandHTMLParser(HTMLParser):
    # Static HTML boundaries keep block text separate without splitting inline words.
    _TEXT_BREAK_TAGS = {
        "address", "article", "aside", "blockquote", "body", "br", "dd", "details",
        "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form",
        "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hr", "li", "main",
        "menu", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody",
        "td", "tfoot", "th", "thead", "title", "tr", "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: list[str] | None = None
        self.description: str | None = None
        self.headings: list[list[str]] = []
        self.text: list[str] = []
        self._in_title = False
        self._heading_tag: str | None = None
        self._ignored_tag: str | None = None
        self._template_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "template":
            self._template_depth += 1
        if self._template_depth:
            return
        if self._ignored_tag:
            return
        if tag in {"script", "style"}:
            self._ignored_tag = tag
            return
        if tag in self._TEXT_BREAK_TAGS:
            self.handle_data(" ")
        if tag == "title" and self.title is None:
            self.title = []
            self._in_title = True
        elif tag in {"h1", "h2", "h3"} and self._heading_tag is None and len(self.headings) < 6:
            self.headings.append([])
            self._heading_tag = tag
        elif tag == "meta" and self.description is None:
            attributes = dict(attrs)
            if (attributes.get("name") or "").strip().casefold() == "description":
                self.description = attributes.get("content") or ""

    def handle_endtag(self, tag: str) -> None:
        if self._template_depth:
            if tag == "template":
                self._template_depth -= 1
            return
        if self._ignored_tag:
            if tag == self._ignored_tag:
                self._ignored_tag = None
            return
        if tag in self._TEXT_BREAK_TAGS:
            self.handle_data(" ")
        if tag == "title":
            self._in_title = False
        if tag == self._heading_tag:
            if not _plain_text(self.headings[-1]):
                self.headings.pop()
            self._heading_tag = None

    def handle_data(self, data: str) -> None:
        if self._ignored_tag or self._template_depth:
            return
        self.text.append(data)
        if self._in_title:
            self.title.append(data)
        if self._heading_tag:
            self.headings[-1].append(data)


def _plain_text(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def extract_brand_dna(url: str, html_text: str | None = None) -> dict:
    html = html_text if html_text is not None else _fetch_html(url)
    colors = sorted(set(match.lower() for match in re.findall(r"#[0-9a-fA-F]{6}", html)))[:8]
    parsed = _BrandHTMLParser()
    parsed.feed(html)
    parsed.close()
    text_blob = "".join(parsed.text)
    words = re.findall(r"[A-Za-z]{4,}", text_blob.lower())
    strong_words = sorted(set(word for word in words if word in {"premium", "trusted", "fast", "growth", "clarity", "performance", "simple", "smart"}))
    host = urlparse(url).netloc or url

    return {
        "source_url": url,
        "brand_name": _plain_text(parsed.title or []) or host,
        "description": (parsed.description or "").strip(),
        "color_palette": colors or ["#0b6e4f", "#1f2937", "#f4f6f8"],
        "headline_themes": [text for text in map(_plain_text, parsed.headings) if text],
        "tone_keywords": strong_words or ["clear", "credible", "performance"],
        "visual_direction": [
            "use clean hierarchy and proof-first layouts",
            "prefer product-led close crops or interface-led moments",
            "keep messaging punchy and easy to scan on paid placements",
        ],
    }


def write_brand_profile(output_dir: str | Path, profile: dict) -> Path:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    target = output_path / "brand-profile.json"
    target.write_text(json.dumps(profile, indent=2) + "\n")
    return target


def build_campaign_brief(profile: dict, context: dict | None = None) -> dict:
    context = context or {}
    tone = ", ".join(profile.get("tone_keywords", [])[:3])
    phases = context.get("phases") or ["acquisition", "retargeting", "expansion"]
    concepts = []
    for phase in phases:
        concepts.append(
            {
                "phase": phase,
                "headline": f"{profile['brand_name']} for {phase}",
                "hook": f"{profile['brand_name']} delivers {tone} outcomes without wasting budget.",
                "cta": "Start now",
            }
        )
    return {
        "brand_name": profile["brand_name"],
        "positioning": profile.get("description", ""),
        "tone_keywords": profile.get("tone_keywords", []),
        "angles": profile.get("headline_themes", [])[:4] or ["proof", "clarity", "speed"],
        "concepts": concepts,
        "platform_matrix": {
            "google": "intent capture and direct-response hooks",
            "meta": "visual proof and social resonance",
            "linkedin": "persona-specific pain and ROI proof",
            "tiktok": "native demos and fast hook testing",
        },
    }


def write_campaign_brief(output_dir: str | Path, brief: dict) -> Path:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    target = output_path / "campaign-brief.md"
    lines = [
        f"# Campaign Brief: {brief['brand_name']}",
        "",
        f"- Positioning: {brief['positioning']}",
        f"- Tone: {', '.join(brief['tone_keywords'])}",
        "",
        "## Angles",
        "",
    ]
    lines.extend(f"- {angle}" for angle in brief["angles"])
    lines.extend(["", "## Concepts", ""])
    for concept in brief["concepts"]:
        lines.extend(
            [
                f"### {concept['phase'].title()}",
                f"- Headline: {concept['headline']}",
                f"- Hook: {concept['hook']}",
                f"- CTA: {concept['cta']}",
                "",
            ]
        )
    lines.extend(["## Platform Matrix", ""])
    for platform, note in brief["platform_matrix"].items():
        lines.append(f"- {platform}: {note}")
    target.write_text("\n".join(lines).strip() + "\n")
    return target


SVG_TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<rect width="100%" height="100%" fill="{bg}"/>
<rect x="24" y="24" width="{inner_w}" height="{inner_h}" rx="8" fill="{card}"/>
<text x="48" y="88" fill="{fg}" font-family="Arial" font-size="34">{title}</text>
<text x="48" y="136" fill="{fg}" font-family="Arial" font-size="22">{subtitle}</text>
</svg>
"""


def _placeholder_asset(width: int, height: int, title: str, subtitle: str, palette: list[str]) -> str:
    bg = palette[0]
    card = palette[1] if len(palette) > 1 else "#1f2937"
    fg = palette[2] if len(palette) > 2 else "#f4f6f8"
    return SVG_TEMPLATE.format(
        width=width,
        height=height,
        inner_w=max(width - 48, 20),
        inner_h=max(height - 48, 20),
        bg=bg,
        card=card,
        fg=fg,
        title=title[:32],
        subtitle=subtitle[:48],
    )


def generate_asset_prompts(output_dir: str | Path, profile: dict, brief: dict, placeholder: bool = True) -> dict:
    asset_dir = Path(output_dir) / "ad-assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    specs = {
        "google-square": (1200, 1200),
        "meta-reel": (1080, 1920),
        "linkedin-feed": (1200, 1200),
        "tiktok-video-cover": (1080, 1920),
    }
    manifest = {"brand": profile["brand_name"], "assets": []}
    for name, dims in specs.items():
        prompt = f"Create a paid media asset for {profile['brand_name']} with tone {', '.join(profile['tone_keywords'])} and angle {brief['angles'][0]}."
        record = {"name": name, "width": dims[0], "height": dims[1], "prompt": prompt}
        if placeholder:
            asset_path = asset_dir / f"{name}.svg"
            asset_path.write_text(_placeholder_asset(dims[0], dims[1], profile["brand_name"], name, profile["color_palette"]))
            record["placeholder_path"] = str(asset_path.name)
        manifest["assets"].append(record)

    manifest_path = asset_dir / "asset-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    prompts_path = asset_dir / "asset-prompts.md"
    prompt_lines = [f"# Asset Prompts for {profile['brand_name']}", ""]
    for record in manifest["assets"]:
        prompt_lines.extend([f"## {record['name']}", "", record["prompt"], ""])
    prompts_path.write_text("\n".join(prompt_lines).strip() + "\n")
    return {"manifest": manifest_path, "prompts": prompts_path, "asset_dir": asset_dir}


def generate_photoshoot_set(output_dir: str | Path, profile: dict, product_name: str = "Product") -> dict:
    asset_dir = Path(output_dir) / "ad-assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    styles = ["studio", "floating", "ingredient", "in-use", "lifestyle"]
    prompts = []
    for style in styles:
        prompt = f"Photograph {product_name} in a {style} setup for {profile['brand_name']} using {', '.join(profile['tone_keywords'])} direction."
        file_path = asset_dir / f"photoshoot-{style}.svg"
        file_path.write_text(_placeholder_asset(1200, 1200, product_name, style, profile["color_palette"]))
        prompts.append({"style": style, "prompt": prompt, "placeholder_path": file_path.name})
    prompt_path = asset_dir / "photoshoot-prompts.json"
    prompt_path.write_text(json.dumps({"product_name": product_name, "styles": prompts}, indent=2) + "\n")
    return {"manifest": prompt_path, "asset_dir": asset_dir}
