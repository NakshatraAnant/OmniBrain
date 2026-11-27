# ADR-013: Local embedding model (bge-small-en-v1.5, 384 dimensions)
Status: Accepted · 14.2.2

## Context
No embedding API key is available and the schema needs a fixed vector dimension.

## Decision
fastembed (ONNX, CPU) with BAAI/bge-small-en-v1.5 → `vector(384)`; a deterministic hash embedder is the offline fallback (recorded
per chunk in `embedding_model`). Lexical reranker by default; cross-encoder optional. The blueprint's memory schema example uses
`vector(1024)`; the dimension follows the chosen model (CONFLICTS.md).
