# Phase 0A: Environment and REA setup

## Environment

- Host: Windows 11.
- Repository: https://github.com/hashop-dev/My_krillion-.git, cloned to C:\Users\harsh\Desktop\My_krillion-.
- The remote is empty: no commits or project files were present. origin/main is not available.
- Default machine runtime: Node.js 24.13.1, npm 11.19.0, Git 2.52.0.
- REA 7.2.0 requires Node.js 24.22.1 or newer within its supported 24.x line. To avoid changing the machine-wide Node installation, the official Node.js 24.22.1 archive was unpacked to C:\Users\harsh\Documents\Codex\tools\node-v24.22.1-win-x64; its SHA-256 matched the official checksum. npm 11.19.1 is available alongside it.

## Approved REA setup

The user approved the two setup changes after reviewing the dry run:

1. A backup of the existing Codex configuration was created at C:\Users\harsh\.codex\config.toml.rea.backup.
2. REA was registered in C:\Users\harsh\.codex\config.toml using the isolated Node runtime.
3. The shared reverse-engineer-anything skill was installed under C:\Users\harsh\.agents\skills\reverse-engineer-anything.

After the user restarted Codex, the live REA MCP connection was verified. REA 7.2.0 reported the Codex client and a matching catalog of 288 tools and 6 prompts. Browser inspection, browser scenarios, JavaScript analysis, evidence inspection, and script export are available.

The live MCP connection and the browser/static-analysis tools used here are healthy. The full environment check flags optional native tools as unavailable. Optional native tools such as Ghidra, IDA, and JADX are not installed; they are not required for this browser and JavaScript investigation.

## Research capture

- The public site was opened in an isolated Chromium 159 session. The initial visit was read-only.
- The exported browser bundle contained 57 script sources overall; 16 were first-party, 14 were exported, and 2 first-party scripts exceeded the retained response-body limit. Third-party advertising scripts were excluded from application conclusions.
- One broad multi-file semantic analysis exceeded REA's result-size limit. The work was narrowed to selected first-party sources. JavaScript was parsed as inert text; bundled code was not executed by the static analyzer.
- Controlled UI checks were later run only after the user approved six answer submissions on the public site. The tests used anonymous sessions and did not capture request or response bodies.

## Status

Phase 0 environment setup and research are complete. The repository contains research documents only; no game implementation was started.

