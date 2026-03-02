"""
AI-powered summarizer for git-brief.

Uses Google Gemini to analyse fetched repository data and produce
a concise, structured Markdown summary.
"""

import os
from typing import Optional

import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv()

# Maximum number of file-tree entries sent to the LLM to stay within
# token budget for very large repositories.
_MAX_TREE_ENTRIES = 150
_MAX_README_CHARS = 6_000


def _build_prompt(repo_data: dict) -> str:
    """Build the structured LLM prompt from repository data.

    Args:
        repo_data: Dictionary returned by ``github_client.fetch_repo_data``.

    Returns:
        A formatted prompt string ready to be sent to the LLM.
    """
    owner = repo_data.get("owner", "unknown")
    repo = repo_data.get("repo", "unknown")
    description = repo_data.get("description") or "No description provided."
    language = repo_data.get("language") or "Not specified"

    # Trim long file trees so we don't blow the context window.
    raw_tree: list[str] = repo_data.get("file_tree", [])
    if len(raw_tree) > _MAX_TREE_ENTRIES:
        trimmed = raw_tree[:_MAX_TREE_ENTRIES]
        tree_note = (
            f"\n*(Showing first {_MAX_TREE_ENTRIES} of {len(raw_tree)} files)*"
        )
    else:
        trimmed = raw_tree
        tree_note = ""

    file_tree_str = "\n".join(f"  {p}" for p in trimmed) + tree_note

    # Trim README to keep the most informative top portion.
    readme_raw: Optional[str] = repo_data.get("readme")
    if readme_raw:
        readme_text = readme_raw[:_MAX_README_CHARS]
        if len(readme_raw) > _MAX_README_CHARS:
            readme_text += "\n\n*(README truncated for brevity)*"
    else:
        readme_text = "No README found."

    return f"""You are an expert software engineer and technical writer.
Analyse the GitHub repository **{owner}/{repo}** using the information below
and produce a concise, well-structured Markdown summary.

---

## Repository Metadata
- **Description:** {description}
- **Primary Language:** {language}

## File Structure
```
{file_tree_str}
```

## README Content
{readme_text}

---

## Your Task
Write a professional Markdown summary that covers:

1. **Project Purpose** – What problem does this project solve? Who is it for?
2. **Core Features** – The 3-6 most important capabilities.
3. **Tech Stack** – Languages, frameworks, libraries, and tools detected.
4. **Project Structure** – Brief insight into the codebase layout.
5. **Quick Start** – If clear from the README, a short "how to run" snippet.

Keep the summary focused, scannable, and under ~400 words.
Do NOT repeat the full file tree or README verbatim.
"""


def generate_summary(repo_data: dict) -> str:
    """Generate an AI-powered Markdown summary of a GitHub repository.

    Loads the ``GEMINI_API_KEY`` from the environment (or a ``.env`` file),
    sends a structured prompt to Google Gemini, and returns the response.

    Args:
        repo_data: Dictionary returned by ``github_client.fetch_repo_data``,
            containing keys ``owner``, ``repo``, ``description``, ``language``,
            ``file_tree``, and ``readme``.

    Returns:
        A Markdown-formatted string containing the repository summary.

    Raises:
        EnvironmentError: If ``GEMINI_API_KEY`` is not set.
        RuntimeError: If the Gemini API call fails or returns no content.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError(
            "GEMINI_API_KEY is not set. "
            "Add it to your .env file or export it as an environment variable."
        )

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-2.0-flash")

    prompt = _build_prompt(repo_data)

    try:
        response = model.generate_content(prompt)
    except Exception as exc:
        raise RuntimeError(f"Gemini API request failed: {exc}") from exc

    # response.text raises ValueError in the 0.8.x SDK when the response
    # was blocked by a safety filter instead of returning None.
    try:
        text = response.text
    except ValueError as exc:
        raise RuntimeError(
            f"Gemini response was blocked (likely a safety filter): {exc}"
        ) from exc

    if not text:
        raise RuntimeError(
            "Gemini returned an empty response. "
            "The repository content may have triggered a safety filter."
        )

    return text.strip()
