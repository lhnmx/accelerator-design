# Repository Guidelines

## Project Structure & Module Organization

This repository is currently a proposal-stage workspace. Its existing project artifact is `Four Agent Accelerator Design Proposal.pdf` in the repository root. No source, test, or asset directories are present yet.

Keep the proposal easy to locate. As implementation begins, group source code, tests, and supporting documentation into clearly named directories such as `src/`, `tests/`, and `docs/`. These are suggested locations, not existing modules. Document the chosen structure when adding it.

## Build, Test, and Development Commands

No build system, dependency manifest, development server, or automated test commands are configured. Do not assume commands such as `npm test` or `make build` work here.

For the current documentation workflow:

- `ls -la` lists root files, including hidden configuration.
- `open "Four Agent Accelerator Design Proposal.pdf"` opens the proposal on macOS for review.

When introducing executable code, provide reproducible setup, build, and test commands alongside the implementation.

## Coding Style & Naming Conventions

No programming language, formatter, or linter has been established. Choose language-appropriate tooling when code is introduced and record its invocation.

Use descriptive filenames and consistent indentation within each file. Write Markdown with descriptive headings, concise paragraphs, and fenced code blocks for command examples. Avoid renaming the proposal without updating references.

## Testing Guidelines

No testing framework or coverage requirement exists. Review documentation changes for accuracy, valid paths, and working commands. For PDF revisions, inspect the rendered pages for readable text and intact diagrams.

Future code contributions should include tests for meaningful behavior and document how to run them.

## Commit & Pull Request Guidelines

This directory has no Git metadata, so no historical commit convention can be inferred. Once version control is initialized, use concise, imperative subjects such as `docs: clarify accelerator design assumptions`.

Pull requests should explain the change, its purpose, and validation performed. Link relevant issues when available; include page references or screenshots for visual proposal changes.

## Agent-Specific Instructions

Explain changes step by step so the contributor can understand each modification. Distinguish observed repository behavior from proposed conventions. Keep changes focused on the requested task.
