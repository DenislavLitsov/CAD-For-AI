# CAD_For_AI

CAD tools made for AI agents. Exact B-rep and mesh modelling, 2D sketches, measurements, manufacturing
checks, standard parts, slicing, G-code analysis and FE. Every tool returns compact JSON numbers, so an agent works
with numbers instead of pictures. 3D printing is one domain among many.

**Status: in development, not released.** Nothing is on PyPI yet and the interfaces can still change. A live 3D
viewer, for the humans who watch their AI work, is planned.

- Docs for AI readers: [docs/domains](docs/domains) (what each part of the toolkit does) and
  [docs/plugins](docs/plugins) (how to extend it).

## Bring your own AI

CAD_For_AI has no AI inside. It is a toolbox that any AI can use: connect it to the AI app you already have
(Claude Desktop or Claude Code, ChatGPT and Codex, GitHub Copilot in VS Code, Grok Build (formerly Cursor), Gemini
CLI, or a local model in LM Studio) through MCP, or call it from the command line or from Python. Your AI does the
thinking; the tools do the exact geometry and return numbers your AI can check. Your files stay on your computer, and
you need no account or subscription from us.

The tools are built so that an AI uses them right the first time: clear names and units, errors that say what to
change, and results as numbers with their accuracy. How well a design goes still depends on the AI you bring.

## What exists today

- The core: one registry of ops, served to Python, the `cadforai` command line, pipelines and an MCP server.
- Built and tested: file exchange (STL, 3MF, STEP, DXF, SVG and more), 2D sketches, exact B-rep parts and sheet
  metal, meshes, measurements, manufacturing checks (3D printing, CNC, moulding), slicer adapters, G-code analysis,
  strength analysis (FE), print-in-place joints and print preparation, pipelines, plugins and the agent/MCP layer.
- Not built yet: mechanisms and assemblies, standard parts and fits, and the live 3D viewer.

## Try it from a clone

```
uv venv --python 3.14
uv pip install -e ".[dev]"
cadforai ops
```

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
