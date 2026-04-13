# Judge Intelligence Platform — Demo Setup

## Prerequisites

- macOS (Apple Silicon)
- Python 3.11+
- `uv` package manager (`brew install uv` or `pip install uv`)
- Claude Desktop

## Quick Start

### 1. Start Cortex

```bash
~/cortex/target/release/cortex serve \
  --config ~/judge-intel/cortex.toml \
  --data-dir ~/judge-intel/data
```

Verify: `curl http://localhost:9091/health` should return `{"success":true,...}`

### 2. Configure Claude Desktop

Copy the MCP server config to Claude Desktop:

**macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`

Add the `judge-intel` server block from `demo/mcp-config.json`:

```json
{
  "mcpServers": {
    "judge-intel": {
      "command": "uv",
      "args": [
        "--directory", "/Users/michaeldarlington/judge-intel",
        "run", "python", "-m", "judge_intel.server"
      ],
      "env": {
        "CORTEX_URL": "http://localhost:9091"
      }
    }
  }
}
```

### 3. Restart Claude Desktop

Quit and reopen Claude Desktop. You should see 6 tools from `judge-intel` in the tools menu.

## Available Tools

| Tool | Description |
|------|-------------|
| `judge_profile` | Get McCormick's intelligence profile (full or by section) |
| `query_judge` | Search her opinions for evidence on a legal question |
| `predict_argument` | Predict how she'd respond to a specific argument |
| `ghost_brief` | Assemble the complete dossier for a case opinion |
| `find_opinions` | Search opinions by topic, date, and judge |
| `trace_citations` | Analyze citation patterns across opinions |

## Demo Prompts

**Opening:** "Tell me about Chancellor McCormick's approach to specific performance in M&A."

**Deep dive:** "What's McCormick's 'busted deal' pattern? How would she handle a buyer claiming good-faith CFIUS withdrawal?"

**The showstopper:** "Generate the opinion McCormick would most likely write in Desktop Metal v. Nano Dimension."

## Data

- **1,965 nodes** in Cortex (opinions, case documents, analyses, doctrinal positions)
- **8,625 edges** (authored, cited, contains, raises_issue, etc.)
- **307 McCormick opinions** from CourtListener (2019-2025)
- **765 Desktop Metal case files** (depositions, board minutes, CFIUS docs, merger drafts)
- **50 deep opinion analyses** with doctrinal positions and citation patterns
- **1 comprehensive cortex profile** (10 sections, 27K chars)
