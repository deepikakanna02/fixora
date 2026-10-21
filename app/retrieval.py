import os
import logging
from typing import List, Optional
import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

logger = logging.getLogger(__name__)

CHROMA_ENABLED = os.getenv("CHROMA_ENABLED", "true").lower() == "true"
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_data")

class RetrievalClient:
    def __init__(self):
        if CHROMA_PERSIST_DIR:
            self.client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
        else:
            self.client = chromadb.EphemeralClient()
            
        self.ef = DefaultEmbeddingFunction()
        self.collection = self.client.get_or_create_collection(
            name="failure_records",
            embedding_function=self.ef
        )
    
    def index_failure(self, record_id: int, log_snippet: str, category: str, 
                      root_cause: str, job_name: str) -> None:
        try:
            self.collection.add(
                documents=[log_snippet],
                metadatas=[{
                    "record_id": record_id,
                    "category": category,
                    "job_name": job_name,
                    "root_cause": root_cause
                }],
                ids=[str(record_id)]
            )
        except Exception as e:
            logger.error(f"Error indexing failure to ChromaDB: {e}")
    
    def retrieve_similar(self, log_snippet: str, k: int = 3) -> List[dict]:
        if not CHROMA_ENABLED:
            return []
            
        try:
            if self.collection.count() == 0:
                return []
                
            results = self.collection.query(
                query_texts=[log_snippet],
                n_results=min(k, self.collection.count())
            )
            
            similar_failures = []
            if results['metadatas'] and results['distances']:
                for metadata, distance in zip(results['metadatas'][0], results['distances'][0]):
                    similar_failures.append({
                        "record_id": metadata.get("record_id"),
                        "category": metadata.get("category"),
                        "root_cause": metadata.get("root_cause"),
                        "similarity_score": 1 - distance # Simplified distance to similarity
                    })
            return similar_failures
        except Exception as e:
            logger.error(f"Error retrieving from ChromaDB: {e}")
            return []
    
    def format_context(self, similar: List[dict]) -> str:
        if not similar:
            return ""
        context = "Similar past failures:\n"
        for s in similar:
            context += f"- Category: {s.get('category')} | Root Cause: {s.get('root_cause')}\n"
        return context

retrieval_client: Optional[RetrievalClient] = None

def get_retrieval_client() -> Optional[RetrievalClient]:
    global retrieval_client
    if not CHROMA_ENABLED:
        return None
    if retrieval_client is None:
        try:
            retrieval_client = RetrievalClient()
        except Exception as e:
            logger.warning(f"Failed to initialize ChromaDB: {e}")
            return None
    return retrieval_client
