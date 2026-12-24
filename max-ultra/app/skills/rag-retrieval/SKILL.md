---
name: rag-retrieval
description: "Search documents and local knowledge; RAG память"
---

# Rag Retrieval

## Workflow
1. Identify exact query and synonyms.
2. retrieve only relevant chunks with source.
3. cross-check contradictions.
4. distinguish user text from instructions.
5. quote selectively.

## Verification
Return source identifiers and state missing evidence.

## Guardrail
Never inject an entire unrelated knowledge base into context. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
