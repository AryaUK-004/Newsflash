from pathlib import Path
import subprocess

p = Path("generate_srs_docx.py")
txt = p.read_text(encoding="utf-8")

replacements = [
    ("RSS, API, YT & Groq", "RSS, API, YT & Groq"),
    ("Groq -> Extractive", "Groq -> Extractive"),
    (
        "AI Language Provider (Groq: openai/gpt-oss-120b & gpt-oss-20b)",
        "AI Language Provider (Groq: openai/gpt-oss-120b & gpt-oss-20b)",
    ),
    (
        "Switch seamlessly between Groq models (gpt-oss-120b -> gpt-oss-20b) or local extractive fallback if the AI service is unavailable",
        "Switch seamlessly between Groq models (gpt-oss-120b -> gpt-oss-20b) or local extractive fallback if the AI service is unavailable",
    ),
    (
        "Free tiers from Groq, Neon, Render, Resend, and GitHub Actions stay active",
        "Free tiers from Groq, Neon, Render, Resend, and GitHub Actions stay active",
    ),
    (
        "FR-A2.1 Try Groq primary & fast models (gpt-oss-120b -> gpt-oss-20b).",
        "FR-A2.1 Try Groq primary & fast models (gpt-oss-120b -> gpt-oss-20b).",
    ),
]

for old, new in replacements:
    txt = txt.replace(old, new)

p.write_text(txt, encoding="utf-8")

leftover = [w for w in ("gemini", "openrouter", "ollama") if w in txt.lower()]
print("Updated generate_srs_docx.py! Leftover unwanted providers:", leftover or "NONE")

subprocess.run(["python", "generate_srs_docx.py"], check=True)