"""Knowledge / RAG (R3, 05-ai/rag-architecture).

Ingestion: document -> extract -> clean -> chunk -> embed -> store.
Runtime:   query -> relevance decision -> retrieve minimum chunks -> bounded
           context -> LLM. RAG is strategy 4 (ADR-0004) and is not run on every
           turn; retrieval is tenant/agent-scoped and cached.

Embeddings sit behind a provider abstraction (mock-first; Sarvam seam). Vectors
are stored portably as JSON and compared with cosine similarity, so retrieval
works on SQLite (tests) and PostgreSQL; a pgvector ANN index is the production
scale optimization.
"""
