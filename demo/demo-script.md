# Stanford Demo Script

**Audience:** Chris Kercher (Quinn Emanuel partner, won Desktop Metal case before McCormick)
**Setup:** Cortex running on port 9091, Claude Desktop with judge-intel MCP server connected

---

## Act 1: Introduction (2 min)

> "We've built an intelligence platform that reads every opinion a judge has written, extracts their doctrinal patterns, and lets you query it in natural language through Claude."

**Prompt 1:** "Tell me about Chancellor McCormick."

*Expected:* Claude calls `judge_profile` → returns summary card with key stats, career background, core profile.

---

## Act 2: Deep Dive (3 min)

**Prompt 2:** "What's her approach to specific performance in M&A disputes?"

*Expected:* Claude calls `judge_profile` with section `doctrinal_commitments` → returns her positions on deal certainty, specific performance, efforts covenants.

**Prompt 3:** "How does she handle buyers who try to escape merger agreements?"

*Expected:* Claude calls `judge_profile` with section `busted_deal_pattern` → returns the full busted deal framework with Snow Phipps, Desktop Metal citations.

---

## Act 3: Adversarial Testing (3 min)

**Prompt 4:** "If you were arguing before McCormick that a CFIUS withdrawal and refiling was done in good faith to respond to agency questions — not to delay closing — how would she likely respond?"

*Expected:* Claude calls `predict_argument` → returns doctrinal commitments on CFIUS + relevant precedents from Desktop Metal + Snow Phipps. Claude synthesizes a prediction grounded in actual case evidence.

**Prompt 5:** "What evidence do we have about McCormick's views on Material Adverse Effect defenses?"

*Expected:* Claude calls `query_judge` → returns opinion analyses where MAE was addressed, with relevance scores and excerpts.

---

## Act 4: The Showstopper (5 min)

**Prompt 6:** "Generate the post-trial opinion that McCormick would most likely write in Desktop Metal v. Nano Dimension. Use her actual writing style, cite the case evidence, and apply her doctrinal framework."

*Expected:* Claude calls `ghost_brief` with focus issues → gets back the full dossier (28K+ chars): intelligence profile + case record + curated evidence + key issues. Claude then uses this grounded context to draft an opinion in McCormick's voice.

**Why this is impressive:** The draft opinion should:
- Sound like a Chancery opinion (formal structure, numbered sections)
- Follow McCormick's style (measured but pointed, documentary evidence over testimony)
- Cite actual case documents (depositions, board minutes, CFIUS filings)
- Apply her established doctrinal framework (specific performance preference, efforts covenant analysis, MAE burden on buyer)
- Reach a conclusion consistent with how she actually ruled

---

## Closing Points

- "Every claim in the profile cites specific opinions — no hallucination."
- "The system analyzed 307 opinions across 7 years to build this profile."
- "The ghost brief is grounded in 765 actual case files — depositions, board minutes, CFIUS documents, merger agreement drafts."
- "This runs locally — no data leaves the machine. Cortex is a local knowledge graph, Claude Desktop talks to it through MCP."
